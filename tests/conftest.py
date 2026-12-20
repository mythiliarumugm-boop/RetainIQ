import os

import psycopg
import pytest

from retainiq.config import database_url, psycopg_dsn
from retainiq.data import load_clean, read_raw
from retainiq.load import build_warehouse


@pytest.fixture(scope="session")
def raw_df():
    return read_raw()


@pytest.fixture(scope="session")
def clean_df():
    return load_clean()


@pytest.fixture(scope="session")
def db():
    """Build the warehouse once per test session and yield a connection.

    Locally, DB tests are skipped if no DATABASE_URL is set. In CI we set
    RETAINIQ_REQUIRE_DB=1 so a missing database FAILS instead of skipping:
    a skipped test must never be counted as a passing one.
    """
    url = database_url()
    if not url:
        if os.getenv("RETAINIQ_REQUIRE_DB") == "1":
            pytest.fail("RETAINIQ_REQUIRE_DB=1 but DATABASE_URL is not set")
        pytest.skip("DATABASE_URL not set")
    build_warehouse(url)
    with psycopg.connect(psycopg_dsn(url), autocommit=True) as conn:
        yield conn


@pytest.fixture
def query(db):
    def run(sql: str):
        with db.cursor() as cur:
            cur.execute(sql)
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]
    return run
