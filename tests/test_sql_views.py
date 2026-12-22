"""Star schema and analytical view checks. Need PostgreSQL (DATABASE_URL)."""

import pytest

pytestmark = pytest.mark.db

VIEWS = [
    "vw_attrition_by_department",
    "vw_attrition_by_job_role",
    "vw_attrition_by_tenure_band",
    "vw_attrition_by_salary_band",
    "vw_attrition_by_overtime",
    "vw_attrition_by_satisfaction",
    "vw_attrition_by_pay_vs_peers",
    "vw_executive_kpis",
]

# Views where each employee falls in exactly one row, so totals must reconcile.
PARTITION_VIEWS = [
    "vw_attrition_by_department",
    "vw_attrition_by_job_role",
    "vw_attrition_by_tenure_band",
    "vw_attrition_by_salary_band",
    "vw_attrition_by_overtime",
]


# ---------- star schema ----------

@pytest.mark.parametrize(
    "table, rows",
    [("fact_attrition", 1470), ("dim_employee", 1470), ("dim_department", 3), ("dim_job_role", 9)],
)
def test_table_row_counts(query, table, rows):
    assert query(f"SELECT COUNT(*) AS n FROM retainiq.{table}")[0]["n"] == rows


def test_fact_leavers_match_source(query):
    assert query("SELECT SUM(attrition_flag) AS n FROM retainiq.fact_attrition")[0]["n"] == 237


def test_every_fact_row_joins_to_all_dimensions(query):
    n = query("""
        SELECT COUNT(*) AS n
        FROM retainiq.fact_attrition f
        JOIN retainiq.dim_employee   e USING (employee_key)
        JOIN retainiq.dim_department d USING (department_key)
        JOIN retainiq.dim_job_role   r USING (job_role_key)
    """)[0]["n"]
    assert n == 1470


# Created by `retainiq.publish` (sql/04_risk.sql) once risk scores exist.
RISK_VIEWS = {"vw_employee_risk", "vw_risk_by_department"}


def test_exactly_eight_analytical_views(query):
    rows = query("""SELECT table_name FROM information_schema.views
                    WHERE table_schema = 'retainiq'""")
    assert {r["table_name"] for r in rows} - RISK_VIEWS == set(VIEWS)


def test_load_is_idempotent(db, query):
    from retainiq.load import build_warehouse
    from retainiq.config import database_url
    build_warehouse(database_url())
    assert query("SELECT COUNT(*) AS n FROM retainiq.fact_attrition")[0]["n"] == 1470


# ---------- views ----------

@pytest.mark.parametrize("view", VIEWS)
def test_view_returns_rows(query, view):
    assert len(query(f"SELECT * FROM retainiq.{view}")) > 0


@pytest.mark.parametrize("view", PARTITION_VIEWS)
def test_partition_views_reconcile_to_totals(query, view):
    r = query(f"SELECT SUM(headcount) AS h, SUM(leavers) AS l FROM retainiq.{view}")[0]
    assert (r["h"], r["l"]) == (1470, 237)


@pytest.mark.parametrize("view", VIEWS[:-1])
def test_rates_are_valid_percentages(query, view):
    for row in query(f"SELECT attrition_rate_pct FROM retainiq.{view}"):
        assert 0 <= row["attrition_rate_pct"] <= 100


def test_department_share_of_leavers_sums_to_100(query):
    total = query("SELECT SUM(share_of_all_leavers_pct) AS s FROM retainiq.vw_attrition_by_department")[0]["s"]
    assert abs(float(total) - 100) < 0.2  # rounding


def test_job_role_rank_one_is_highest_rate(query):
    rows = query("SELECT * FROM retainiq.vw_attrition_by_job_role ORDER BY risk_rank")
    assert rows[0]["attrition_rate_pct"] == max(r["attrition_rate_pct"] for r in rows)


def test_tenure_cumulative_share_ends_at_100(query):
    rows = query("SELECT * FROM retainiq.vw_attrition_by_tenure_band ORDER BY band_order")
    assert [r["band_order"] for r in rows] == [1, 2, 3, 4, 5]
    assert float(rows[-1]["cumulative_share_of_leavers_pct"]) == 100.0
    shares = [r["cumulative_share_of_leavers_pct"] for r in rows]
    assert shares == sorted(shares)


def test_salary_quartiles_are_balanced_and_ordered(query):
    rows = query("SELECT * FROM retainiq.vw_attrition_by_salary_band ORDER BY income_quartile")
    assert len(rows) == 4
    assert max(r["headcount"] for r in rows) - min(r["headcount"] for r in rows) <= 1
    for lower, upper in zip(rows, rows[1:]):
        assert lower["max_monthly_income"] <= upper["min_monthly_income"]


def test_overtime_lift_is_weighted_correctly(query):
    rows = {r["over_time"]: r for r in query("SELECT * FROM retainiq.vw_attrition_by_overtime")}
    assert rows["Yes"]["lift_vs_company"] > 1 > rows["No"]["lift_vs_company"]


def test_satisfaction_covers_four_measures_by_four_scores(query):
    rows = query("SELECT measure, COUNT(*) AS n, SUM(headcount) AS h FROM retainiq.vw_attrition_by_satisfaction GROUP BY measure")
    assert len(rows) == 4
    assert all(r["n"] == 4 and r["h"] == 1470 for r in rows)


def test_pay_vs_peers_excludes_only_tiny_peer_groups(query):
    h = query("SELECT SUM(headcount) AS h FROM retainiq.vw_attrition_by_pay_vs_peers")[0]["h"]
    assert 1400 <= h <= 1470


def test_executive_kpis_single_row_matches_baseline(query):
    rows = query("SELECT * FROM retainiq.vw_executive_kpis")
    assert len(rows) == 1
    k = rows[0]
    assert (k["headcount"], k["leavers"], float(k["attrition_rate_pct"])) == (1470, 237, 16.1)
    assert k["annual_payroll_of_leavers"] > 0
