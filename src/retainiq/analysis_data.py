"""One analysis table (one row per employee), from the warehouse or from the CSV.

Phase 2 onwards reads from PostgreSQL so the database stays the single source of
truth. The CSV path gives an identical frame for tests and for running without
a database; a test checks that the two really are identical.
"""

import pandas as pd
import psycopg

from retainiq.config import database_url, psycopg_dsn
from retainiq.data import load_clean

WAREHOUSE_SQL = """
SELECT e.employee_number,
       f.attrition_flag,
       e.age, e.gender, e.marital_status, e.education_level AS education,
       e.education_field, e.distance_from_home, e.num_companies_worked,
       e.total_working_years,
       d.department_name AS department,
       r.job_role_name   AS job_role,
       f.job_level, f.monthly_income, f.percent_salary_hike, f.stock_option_level,
       CASE WHEN f.over_time THEN 'Yes' ELSE 'No' END AS over_time,
       f.business_travel,
       f.environment_satisfaction, f.job_involvement, f.job_satisfaction,
       f.relationship_satisfaction, f.work_life_balance, f.performance_rating,
       f.training_times_last_year, f.years_at_company, f.years_in_current_role,
       f.years_since_last_promotion, f.years_with_curr_manager
FROM retainiq.fact_attrition f
JOIN retainiq.dim_employee   e USING (employee_key)
JOIN retainiq.dim_department d USING (department_key)
JOIN retainiq.dim_job_role   r USING (job_role_key)
ORDER BY e.employee_number
"""

MIN_PEER_GROUP = 5


def add_derived(df: pd.DataFrame) -> pd.DataFrame:
    """Add below_peer_median_pay: paid below the median of people with the same
    job role AND job level. Comparing within role+level separates "underpaid for
    the job" from "in a junior job". Peer groups under 5 people get NA; a median
    of 2-4 people is not a meaningful benchmark. Mirrors vw_attrition_by_pay_vs_peers."""
    df = df.copy()
    grp = df.groupby(["job_role", "job_level"])["monthly_income"]
    below = df["monthly_income"] < grp.transform("median")
    df["below_peer_median_pay"] = below.map({True: "Yes", False: "No"})
    df.loc[grp.transform("size") < MIN_PEER_GROUP, "below_peer_median_pay"] = pd.NA
    return df


def frame_from_csv() -> pd.DataFrame:
    df = load_clean()
    df["attrition_flag"] = (df.pop("attrition") == "Yes").astype(int)
    df = df.drop(columns=["daily_rate", "hourly_rate", "monthly_rate"])  # not pay measures
    return add_derived(df.sort_values("employee_number").reset_index(drop=True))


def frame_from_warehouse(url: str | None = None) -> pd.DataFrame:
    url = url or database_url()
    with psycopg.connect(psycopg_dsn(url)) as conn, conn.cursor() as cur:
        cur.execute(WAREHOUSE_SQL)
        cols = [c.name for c in cur.description]
        df = pd.DataFrame(cur.fetchall(), columns=cols)
    return add_derived(df)
