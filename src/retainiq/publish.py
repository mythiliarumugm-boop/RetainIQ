"""Publish model output: load risk scores into the warehouse, export Tableau extracts.

Run:  python -m retainiq.publish      (after retainiq.load and retainiq.train)

Tableau Public cannot connect to PostgreSQL, only to files. So the dashboard
reads CSV extracts, and they are written FROM the warehouse views: Tableau, the
Streamlit app and the SQL all show the same numbers.
"""

import sys

import pandas as pd
import psycopg

from retainiq.config import ROOT, SQL_DIR, database_url, psycopg_dsn

RISK_CSV = ROOT / "reports" / "risk_scores.csv"
TABLEAU_DIR = ROOT / "dashboards" / "tableau"
MODEL_NAME = "logistic_regression_v1"

# view -> extract file. Executive KPIs, the employee list, and the breakdowns
# the dashboard filters on.
EXTRACTS = {
    "vw_executive_kpis": "kpis.csv",
    "vw_employee_risk": "employee_risk.csv",
    "vw_risk_by_department": "risk_by_department.csv",
    "vw_attrition_by_department": "attrition_by_department.csv",
    "vw_attrition_by_job_role": "attrition_by_job_role.csv",
    "vw_attrition_by_tenure_band": "attrition_by_tenure_band.csv",
    "vw_attrition_by_overtime": "attrition_by_overtime.csv",
}


def load_scores(cur: psycopg.Cursor, scores: pd.DataFrame) -> int:
    cur.execute((SQL_DIR / "04_risk.sql").read_text(encoding="utf-8"))
    cur.execute("SELECT employee_number, employee_key FROM retainiq.dim_employee")
    keys = dict(cur.fetchall())
    missing = set(scores["employee_number"]) - set(keys)
    if missing:
        raise ValueError(f"{len(missing)} scored employees are not in dim_employee; rerun retainiq.load")
    cols = ["employee_key", "risk_score", "flagged_f2", "reason_1", "reason_2", "reason_3",
            "reason_uses_proxy", "model_name"]
    with cur.copy(f"COPY retainiq.fact_risk_score ({', '.join(cols)}) FROM STDIN") as copy:
        for r in scores.itertuples(index=False):
            copy.write_row((
                keys[r.employee_number], float(r.risk_score), bool(r.flagged),
                *(None if pd.isna(v) else v for v in (r.reason_1, r.reason_2, r.reason_3)),
                bool(r.reason_uses_proxy), MODEL_NAME,
            ))
    cur.execute("SELECT COUNT(*) FROM retainiq.fact_risk_score")
    return cur.fetchone()[0]


def export_extracts(cur: psycopg.Cursor) -> dict[str, int]:
    TABLEAU_DIR.mkdir(parents=True, exist_ok=True)
    counts = {}
    for view, filename in EXTRACTS.items():
        cur.execute(f"SELECT * FROM retainiq.{view}")
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
        df.to_csv(TABLEAU_DIR / filename, index=False)
        counts[filename] = len(df)
    return counts


def publish(url: str | None = None) -> tuple[int, dict]:
    url = url or database_url()
    if not url:
        raise RuntimeError("DATABASE_URL is not set (see .env.example)")
    if not RISK_CSV.exists():
        raise FileNotFoundError(f"{RISK_CSV} not found; run python -m retainiq.train first")
    scores = pd.read_csv(RISK_CSV)
    with psycopg.connect(psycopg_dsn(url)) as conn, conn.cursor() as cur:
        n = load_scores(cur, scores)
        conn.commit()
        counts = export_extracts(cur)
    return n, counts


def main() -> int:
    n, counts = publish()
    print(f"fact_risk_score  {n:>5} rows")
    for name, rows in counts.items():
        print(f"{name:<28} {rows:>5} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
