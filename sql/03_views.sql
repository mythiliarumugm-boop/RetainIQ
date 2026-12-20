-- RetainIQ analytical views.
-- Each view answers one question HR would act on. All rates are percentages
-- rounded to 1 decimal. Headcount is always shown next to a rate so small
-- groups are visible: a 30% rate on 20 people is far less certain than on 300.
-- These views are DESCRIPTIVE. Whether a gap is statistically real is tested
-- in Phase 2; whether it is causal is not something this data can prove.
SET search_path TO retainiq;

-- 1. Which departments lose the most people, and how much of total attrition
--    does each department account for?
--    Decision: where to focus retention budget first.
CREATE VIEW vw_attrition_by_department AS
WITH dept AS (
    SELECT d.department_name,
           COUNT(*)              AS headcount,
           SUM(f.attrition_flag) AS leavers
    FROM fact_attrition f
    JOIN dim_department d USING (department_key)
    GROUP BY d.department_name
)
SELECT department_name,
       headcount,
       leavers,
       ROUND(100.0 * leavers / headcount, 1)                                   AS attrition_rate_pct,
       ROUND(100.0 * leavers / SUM(leavers) OVER (), 1)                        AS share_of_all_leavers_pct,
       ROUND(100.0 * leavers / headcount
             - 100.0 * SUM(leavers) OVER () / SUM(headcount) OVER (), 1)       AS pp_vs_company
FROM dept;

-- 2. Which job roles are highest risk? Ranked, with pay context.
--    Decision: role-specific retention programs (e.g. sales comp review).
CREATE VIEW vw_attrition_by_job_role AS
WITH role AS (
    SELECT r.job_role_name,
           COUNT(*)                        AS headcount,
           SUM(f.attrition_flag)           AS leavers,
           ROUND(AVG(f.monthly_income))    AS avg_monthly_income
    FROM fact_attrition f
    JOIN dim_job_role r USING (job_role_key)
    GROUP BY r.job_role_name
)
SELECT job_role_name,
       headcount,
       leavers,
       ROUND(100.0 * leavers / headcount, 1)                       AS attrition_rate_pct,
       RANK() OVER (ORDER BY 1.0 * leavers / headcount DESC)       AS risk_rank,
       avg_monthly_income
FROM role;

-- 3. When in the employee lifecycle do people leave?
--    cumulative_share_of_leavers_pct answers "what % of all leavers had
--    at most this much tenure?"
--    Decision: onboarding / first-year programs vs. mid-career development.
CREATE VIEW vw_attrition_by_tenure_band AS
WITH banded AS (
    SELECT CASE
             WHEN years_at_company <= 1  THEN 1
             WHEN years_at_company <= 3  THEN 2
             WHEN years_at_company <= 5  THEN 3
             WHEN years_at_company <= 10 THEN 4
             ELSE 5
           END AS band_order,
           attrition_flag
    FROM fact_attrition
),
agg AS (
    SELECT band_order,
           COUNT(*)            AS headcount,
           SUM(attrition_flag) AS leavers
    FROM banded
    GROUP BY band_order
)
SELECT band_order,
       CASE band_order
         WHEN 1 THEN '0-1 yrs' WHEN 2 THEN '2-3 yrs' WHEN 3 THEN '4-5 yrs'
         WHEN 4 THEN '6-10 yrs' ELSE '11+ yrs'
       END                                                                    AS tenure_band,
       headcount,
       leavers,
       ROUND(100.0 * leavers / headcount, 1)                                  AS attrition_rate_pct,
       ROUND(100.0 * SUM(leavers) OVER (ORDER BY band_order)
                   / SUM(leavers) OVER (), 1)                                 AS cumulative_share_of_leavers_pct
FROM agg;

-- 4. Does pay level relate to attrition? Company-wide income quartiles.
--    Uses MonthlyIncome only: Daily/Hourly/MonthlyRate are uncorrelated with
--    income in this dataset (|r| < 0.04) and are not a real pay measure.
--    Note: NTILE splits ties arbitrarily at quartile edges; with 1,470 people
--    this moves at most a handful of rows.
--    Decision: whether a pay floor / bottom-quartile adjustment is warranted.
CREATE VIEW vw_attrition_by_salary_band AS
WITH q AS (
    SELECT NTILE(4) OVER (ORDER BY monthly_income) AS income_quartile,
           monthly_income,
           attrition_flag
    FROM fact_attrition
)
SELECT income_quartile,
       CASE income_quartile
         WHEN 1 THEN 'Q1 (lowest)' WHEN 2 THEN 'Q2' WHEN 3 THEN 'Q3' ELSE 'Q4 (highest)'
       END                                       AS salary_band,
       MIN(monthly_income)                       AS min_monthly_income,
       MAX(monthly_income)                       AS max_monthly_income,
       COUNT(*)                                  AS headcount,
       SUM(attrition_flag)                       AS leavers,
       ROUND(100.0 * SUM(attrition_flag) / COUNT(*), 1) AS attrition_rate_pct
FROM q
GROUP BY income_quartile;

-- 5. Overtime vs. attrition, with relative risk (lift) against the company rate.
--    Decision: overtime caps / workload rebalancing.
CREATE VIEW vw_attrition_by_overtime AS
WITH grp AS (
    SELECT over_time,
           COUNT(*)            AS headcount,
           SUM(attrition_flag) AS leavers
    FROM fact_attrition
    GROUP BY over_time
)
SELECT CASE WHEN over_time THEN 'Yes' ELSE 'No' END                     AS over_time,
       headcount,
       leavers,
       ROUND(100.0 * leavers / headcount, 1)                             AS attrition_rate_pct,
       ROUND((1.0 * leavers / headcount)
             / (1.0 * SUM(leavers) OVER () / SUM(headcount) OVER ()), 2) AS lift_vs_company
FROM grp;

-- 6. Engagement: attrition by score on each of the four 1-4 survey scales,
--    with the change from the previous score (LAG) to show whether the
--    relationship is steady or concentrated at the bottom of the scale.
--    Decision: which survey signal to use as an early-warning trigger.
CREATE VIEW vw_attrition_by_satisfaction AS
WITH long AS (
    SELECT 'job_satisfaction'          AS measure, job_satisfaction          AS score, attrition_flag FROM fact_attrition
    UNION ALL
    SELECT 'environment_satisfaction',              environment_satisfaction,          attrition_flag FROM fact_attrition
    UNION ALL
    SELECT 'relationship_satisfaction',             relationship_satisfaction,         attrition_flag FROM fact_attrition
    UNION ALL
    SELECT 'work_life_balance',                     work_life_balance,                 attrition_flag FROM fact_attrition
),
agg AS (
    SELECT measure, score,
           COUNT(*)            AS headcount,
           SUM(attrition_flag) AS leavers,
           100.0 * SUM(attrition_flag) / COUNT(*) AS rate
    FROM long
    GROUP BY measure, score
)
SELECT measure,
       score,
       headcount,
       leavers,
       ROUND(rate, 1)                                                        AS attrition_rate_pct,
       ROUND(rate - LAG(rate) OVER (PARTITION BY measure ORDER BY score), 1) AS pp_change_from_prev_score
FROM agg;

-- 7. Pay vs. peers: are people paid below others in the SAME role and level
--    more likely to leave? Comparing within role+level removes the obvious
--    effect that juniors earn less and also leave more.
--    Decision: targeted pay-equity adjustments rather than across-the-board raises.
CREATE VIEW vw_attrition_by_pay_vs_peers AS
WITH peer AS (
    SELECT f.attrition_flag,
           f.monthly_income,
           AVG(f.monthly_income) OVER w                         AS peer_avg_income,
           COUNT(*)              OVER w                         AS peer_group_size,
           PERCENT_RANK()        OVER (w ORDER BY f.monthly_income) AS peer_pct_rank
    FROM fact_attrition f
    WINDOW w AS (PARTITION BY f.job_role_key, f.job_level)
),
positioned AS (
    SELECT attrition_flag,
           (monthly_income - peer_avg_income) / peer_avg_income AS gap_vs_peer_avg,
           CASE
             WHEN peer_pct_rank < 0.25 THEN 1
             WHEN peer_pct_rank < 0.50 THEN 2
             WHEN peer_pct_rank < 0.75 THEN 3
             ELSE 4
           END AS position_order
    FROM peer
    WHERE peer_group_size >= 5          -- a "peer quartile" of 1-4 people is meaningless
)
SELECT position_order,
       CASE position_order
         WHEN 1 THEN 'Bottom 25% of peers' WHEN 2 THEN '25-50%'
         WHEN 3 THEN '50-75%'              ELSE 'Top 25% of peers'
       END                                                  AS pay_position,
       COUNT(*)                                             AS headcount,
       SUM(attrition_flag)                                  AS leavers,
       ROUND(100.0 * SUM(attrition_flag) / COUNT(*), 1)     AS attrition_rate_pct,
       ROUND(100.0 * AVG(gap_vs_peer_avg), 1)               AS avg_pay_gap_vs_peers_pct
FROM positioned
GROUP BY position_order;

-- 8. Executive KPI row (one row) for the Tableau dashboard tiles.
--    annual_payroll_of_leavers is the base for the cost-of-attrition estimate:
--    replacement cost is commonly quoted as a % of annual salary.
--    Decision: sizing the retention budget against what attrition costs.
CREATE VIEW vw_executive_kpis AS
WITH base AS (
    SELECT COUNT(*)                                               AS headcount,
           SUM(attrition_flag)                                    AS leavers,
           AVG(over_time::int)                                    AS overtime_share,
           AVG(years_at_company)                                  AS avg_tenure_years,
           AVG(monthly_income)                                    AS avg_monthly_income,
           SUM(CASE WHEN attrition_flag = 1 THEN monthly_income * 12 ELSE 0 END) AS annual_payroll_of_leavers,
           SUM(attrition_flag) FILTER (WHERE years_at_company <= 2) AS early_leavers,
           COUNT(*)            FILTER (WHERE years_at_company <= 2) AS early_headcount
    FROM fact_attrition
)
SELECT headcount,
       leavers,
       ROUND(100.0 * leavers / headcount, 1)               AS attrition_rate_pct,
       ROUND(100.0 * overtime_share, 1)                    AS overtime_share_pct,
       ROUND(avg_tenure_years, 1)                          AS avg_tenure_years,
       ROUND(avg_monthly_income)                           AS avg_monthly_income,
       annual_payroll_of_leavers,
       ROUND(100.0 * early_leavers / early_headcount, 1)   AS early_tenure_attrition_rate_pct
FROM base;
