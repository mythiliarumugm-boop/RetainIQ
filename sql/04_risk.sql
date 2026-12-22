-- RetainIQ risk scores (Phase 4).
-- Loaded by `python -m retainiq.publish` after `python -m retainiq.train`.
-- Rebuilt in full on each publish (scores come from one model run, so they
-- are replaced together, never mixed across runs).
SET search_path TO retainiq;

DROP VIEW IF EXISTS vw_risk_by_department;
DROP VIEW IF EXISTS vw_employee_risk;
DROP TABLE IF EXISTS fact_risk_score;

-- One row per employee: the out-of-fold risk score (scored by a model that
-- never saw that employee) and the 3 SHAP reasons that push it up the most.
-- risk_score is a RANKING score, not a probability: class weighting inflates it.
CREATE TABLE fact_risk_score (
    employee_key        INTEGER PRIMARY KEY REFERENCES dim_employee (employee_key),
    risk_score          NUMERIC(6, 4) NOT NULL CHECK (risk_score BETWEEN 0 AND 1),
    flagged_f2          BOOLEAN       NOT NULL,
    reason_1            TEXT,
    reason_2            TEXT,
    reason_3            TEXT,
    reason_uses_proxy   BOOLEAN       NOT NULL,
    model_name          TEXT          NOT NULL,
    scored_at           TIMESTAMPTZ   NOT NULL DEFAULT now()
);

-- The HR-facing list. Sensitive attributes (age, gender, marital status) are
-- deliberately absent: the list must not invite decisions based on them.
-- risk_percentile: 100 = highest score in the company. Capacity rules such as
-- "talk to the top 20%" are filters on this column.
CREATE VIEW vw_employee_risk AS
SELECT e.employee_number,
       d.department_name                                    AS department,
       r.job_role_name                                      AS job_role,
       f.job_level,
       CASE WHEN f.over_time THEN 'Yes' ELSE 'No' END       AS over_time,
       f.business_travel,
       f.monthly_income,
       f.years_at_company,
       f.years_since_last_promotion,
       f.job_satisfaction,
       f.environment_satisfaction,
       f.work_life_balance,
       f.attrition_flag,
       s.risk_score,
       ROUND(100 * PERCENT_RANK() OVER (ORDER BY s.risk_score)::numeric, 1) AS risk_percentile,
       RANK() OVER (ORDER BY s.risk_score DESC)             AS risk_rank,
       s.flagged_f2,
       s.reason_1, s.reason_2, s.reason_3,
       s.reason_uses_proxy
FROM fact_risk_score s
JOIN dim_employee   e USING (employee_key)
JOIN fact_attrition f USING (employee_key)
JOIN dim_department d USING (department_key)
JOIN dim_job_role   r USING (job_role_key);

-- Where is the high-risk group concentrated? "High risk" = top 20% of scores,
-- the capacity most HR teams can cover with 1:1 conversations.
CREATE VIEW vw_risk_by_department AS
SELECT department,
       COUNT(*)                                             AS headcount,
       COUNT(*) FILTER (WHERE risk_percentile >= 80)        AS high_risk,
       ROUND(100.0 * COUNT(*) FILTER (WHERE risk_percentile >= 80) / COUNT(*), 1) AS high_risk_pct,
       ROUND(AVG(risk_score), 3)                            AS avg_risk_score,
       SUM(monthly_income * 12) FILTER (WHERE risk_percentile >= 80) AS high_risk_annual_payroll
FROM vw_employee_risk
GROUP BY department;
