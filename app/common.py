"""Cached data access shared by the app's pages.

Reads the warehouse when DATABASE_URL is set and reachable, otherwise the CSVs
(identical frames; a test checks this). The page says which source it used.
"""

import streamlit as st

from retainiq.analysis_data import frame_from_csv, frame_from_warehouse
from retainiq.app_logic import employee_risk_from_csv, employee_risk_from_warehouse, fit_scoring_model
from retainiq.config import database_url
from retainiq.model import FEATURES

BLUE = "#257de0"        # categorical slot 1
MUTED = "#c4c4c4"
FOOTNOTE = ("IBM HR Analytics dataset (fictional), n = 1,470. Scores rank risk; they are not "
            "probabilities, and they show association, not cause.")


@st.cache_data(show_spinner=False)
def load_data():
    """(employee risk list, full analysis frame, source label)."""
    url = database_url()
    if url:
        try:
            return employee_risk_from_warehouse(url), frame_from_warehouse(url), "PostgreSQL warehouse"
        except Exception:  # noqa: BLE001 - any connection problem falls back to the CSVs
            pass
    return employee_risk_from_csv(), frame_from_csv(), "CSV files (no database connection)"


@st.cache_resource(show_spinner=False)
def scoring_model():
    _, frame, _ = load_data()
    model = fit_scoring_model(frame)
    reference = model.predict_proba(frame[FEATURES])[:, 1]
    return model, reference


def footer(source: str):
    st.divider()
    st.caption(f"{FOOTNOTE} Data source: {source}.")
