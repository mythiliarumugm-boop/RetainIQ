"""Build the warehouse: schema -> staging (COPY) -> star schema -> views.

Run:  python -m retainiq.load

The load is idempotent: it drops and rebuilds the retainiq schema each time,
so running it twice gives the same result as running it once.
"""

import sys

import psycopg

from retainiq.config import SQL_DIR, database_url, psycopg_dsn
from retainiq.data import load_clean

SQL_FILES = ["01_schema.sql", "02_transform.sql", "03_views.sql"]


def _run_sql_file(cur: psycopg.Cursor, name: str) -> None:
    cur.execute((SQL_DIR / name).read_text(encoding="utf-8"))


def build_warehouse(url: str | None = None) -> dict:
    url = url or database_url()
    if not url:
        raise RuntimeError("DATABASE_URL is not set (see .env.example)")

    df = load_clean()
    columns = list(df.columns)

    # One transaction: if any step fails, the database is left as it was.
    with psycopg.connect(psycopg_dsn(url)) as conn, conn.cursor() as cur:
        _run_sql_file(cur, "01_schema.sql")
        with cur.copy(f"COPY retainiq.stg_hr_raw ({', '.join(columns)}) FROM STDIN") as copy:
            for row in df.itertuples(index=False):
                copy.write_row(tuple(v.item() if hasattr(v, "item") else v for v in row))
        _run_sql_file(cur, "02_transform.sql")
        _run_sql_file(cur, "03_views.sql")

        counts = {}
        for table in ["stg_hr_raw", "dim_department", "dim_job_role", "dim_employee", "fact_attrition"]:
            cur.execute(f"SELECT COUNT(*) FROM retainiq.{table}")
            counts[table] = cur.fetchone()[0]
    return counts


def main() -> int:
    counts = build_warehouse()
    for table, n in counts.items():
        print(f"{table:<16} {n:>5} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
