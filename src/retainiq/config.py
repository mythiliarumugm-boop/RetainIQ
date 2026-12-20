"""Paths and settings, read once from the environment (.env locally, secrets in CI)."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

RAW_CSV = ROOT / "data" / "raw" / "WA_Fn-UseC_-HR-Employee-Attrition.csv"
SQL_DIR = ROOT / "sql"
SCHEMA = "retainiq"


def database_url() -> str | None:
    """SQLAlchemy-style URL, e.g. postgresql+psycopg://user:pw@host:5432/retainiq."""
    return os.getenv("DATABASE_URL")


def psycopg_dsn(url: str) -> str:
    """psycopg wants a plain postgresql:// URL without the SQLAlchemy driver suffix."""
    return url.replace("postgresql+psycopg://", "postgresql://", 1)
