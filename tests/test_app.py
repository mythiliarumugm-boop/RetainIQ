"""Phase 4: app logic, warehouse publishing and a smoke test of every page."""

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

from retainiq.analysis_data import frame_from_csv
from retainiq.app_logic import (
    LEVERS,
    CostInputs,
    attrition_cost,
    employee_risk_from_csv,
    employee_risk_from_warehouse,
    fit_scoring_model,
    flag_top,
    percentile_of,
    program_estimate,
    recall_by_group,
    what_if,
)
from retainiq.config import database_url
from retainiq.model import FEATURES, PROXIES
from retainiq.publish import EXTRACTS, TABLEAU_DIR, export_extracts, load_scores

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"


@pytest.fixture(scope="module")
def risk():
    return employee_risk_from_csv()


@pytest.fixture(scope="module")
def frame():
    return frame_from_csv()


@pytest.fixture(scope="module")
def scorer(frame):
    model = fit_scoring_model(frame)
    return model, model.predict_proba(frame[FEATURES])[:, 1]


# ---------- the list ----------

def test_list_has_no_sensitive_attributes(risk):
    assert not {"age", "gender", "marital_status"} & set(risk.columns)


def test_percentile_and_rank_agree(risk):
    assert risk["risk_rank"].min() == 1 and risk["risk_percentile"].max() == 100
    assert risk.sort_values("risk_rank")["risk_percentile"].is_monotonic_decreasing


@pytest.mark.parametrize("share", [0.1, 0.2, 0.3])
def test_flag_top_selects_the_requested_share(risk, share):
    assert flag_top(risk, share).mean() == pytest.approx(share, abs=0.005)


def test_older_leavers_are_under_reached_at_top_20(risk, frame):
    # The Risk Explorer warning; README reports 35% vs 71%.
    age = recall_by_group(risk, frame, 0.2, "age_band")
    assert age["50+"] < age["18-29"] - 0.25


# ---------- what-if ----------

def test_levers_exclude_proxies():
    assert not {lv.column for lv in LEVERS} & set(PROXIES)


def test_percentile_of_bounds():
    ref = np.arange(100) / 100
    assert percentile_of(-1, ref) == 0 and percentile_of(2, ref) == 100


def test_what_if_without_changes_is_unchanged(scorer, frame):
    model, ref = scorer
    row = frame.iloc[0]
    r = what_if(model, ref, row, {"over_time": row["over_time"]})
    assert r["new_score"] == pytest.approx(r["baseline_score"])
    assert r["single_change_effect"] == {}


def test_removing_overtime_lowers_risk(scorer, frame):
    model, ref = scorer
    row = frame[frame["over_time"] == "Yes"].iloc[0]
    r = what_if(model, ref, row, {"over_time": "No"})
    assert r["new_score"] < r["baseline_score"]
    assert r["single_change_effect"]["over_time"] <= 0


# ---------- cost ----------

def test_attrition_cost_matches_hand_calculation(risk):
    expected = (risk.loc[risk["attrition_flag"] == 1, "monthly_income"] * 12 * 0.5).sum()
    c = attrition_cost(risk, 0.5)
    assert c["leavers"] == 237 and c["total_cost"] == pytest.approx(expected)
    assert c["by_department"]["cost"].sum() == pytest.approx(expected)


def test_program_breaks_even_exactly_at_break_even_rate(risk):
    base = program_estimate(risk, CostInputs())
    at_be = program_estimate(risk, replace(CostInputs(), success_rate=base["break_even_success_rate"]))
    assert at_be["net"] == pytest.approx(0, abs=1e-6)


def test_zero_success_loses_the_program_cost(risk):
    est = program_estimate(risk, replace(CostInputs(), success_rate=0))
    assert est["net"] == -est["program_cost"]


def test_wider_outreach_reaches_more_leavers(risk):
    reached = [program_estimate(risk, replace(CostInputs(), outreach_share=s))["leavers_reached"]
               for s in (0.1, 0.2, 0.3)]
    assert reached == sorted(reached) and reached[0] < reached[-1]


# ---------- warehouse ----------

@pytest.mark.db
def test_warehouse_list_matches_csv_list(db, risk):
    with db.cursor() as cur:
        load_scores(cur, pd.read_csv("reports/risk_scores.csv"))
    pd.testing.assert_frame_equal(employee_risk_from_warehouse(database_url()), risk, check_dtype=False)


@pytest.mark.db
def test_tableau_extracts_are_written(db):
    with db.cursor() as cur:
        load_scores(cur, pd.read_csv("reports/risk_scores.csv"))
        counts = export_extracts(cur)
    assert counts["employee_risk.csv"] == 1470 and counts["kpis.csv"] == 1
    assert all((TABLEAU_DIR / f).exists() for f in EXTRACTS.values())


# ---------- every page renders ----------

@pytest.mark.parametrize("page", [None, "views/what_if.py", "views/cost.py"])
def test_page_runs_without_errors(page):
    at = AppTest.from_file(str(APP), default_timeout=120).run()
    if page:
        at.switch_page(page).run()
    assert not at.exception
    assert len(at.metric) >= 3
