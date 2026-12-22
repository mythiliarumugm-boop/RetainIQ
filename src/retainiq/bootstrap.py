"""Prepare an empty database for the services: warehouse + published risk scores.

Run:  python -m retainiq.bootstrap      (containers run it before starting)

* Idempotent: does nothing if the scores are already loaded.
* Safe to run from several services at once: a PostgreSQL advisory lock makes
  the others wait instead of rebuilding the schema under each other.
* Does not retrain. It loads the scores committed in reports/risk_scores.csv,
  so a deploy is fast, small (free-tier memory) and serves the audited model.
"""

import sys
import time

import pandas as pd
import psycopg

from retainiq.config import database_url, psycopg_dsn
from retainiq.load import build_warehouse
from retainiq.publish import RISK_CSV, load_scores

LOCK_ID = 7_241_001   # arbitrary app-wide advisory lock key


def scores_loaded(cur: psycopg.Cursor) -> bool:
    cur.execute("SELECT to_regclass('retainiq.fact_risk_score') IS NOT NULL")
    if not cur.fetchone()[0]:
        return False
    cur.execute("SELECT COUNT(*) FROM retainiq.fact_risk_score")
    return cur.fetchone()[0] > 0


def wait_for_db(url: str, timeout_s: int = 60) -> None:
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            psycopg.connect(psycopg_dsn(url), connect_timeout=5).close()
            return
        except psycopg.OperationalError:
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def bootstrap(url: str | None = None) -> str:
    url = url or database_url()
    if not url:
        return "no DATABASE_URL: services will use the CSV files"
    wait_for_db(url)
    with psycopg.connect(psycopg_dsn(url), autocommit=True) as lock_conn:
        lock_conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_ID,))
        try:
            with psycopg.connect(psycopg_dsn(url)) as conn, conn.cursor() as cur:
                if scores_loaded(cur):
                    return "warehouse already loaded"
            build_warehouse(url)
            with psycopg.connect(psycopg_dsn(url)) as conn, conn.cursor() as cur:
                n = load_scores(cur, pd.read_csv(RISK_CSV))
            return f"warehouse built, {n} risk scores loaded"
        finally:
            lock_conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_ID,))


def main() -> int:
    print(f"bootstrap: {bootstrap()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
