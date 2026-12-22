"""Phase 6: recommendation savings and the site's data payload."""

import pytest

from retainiq.app_logic import CostInputs, employee_risk_from_csv, program_estimate
from retainiq.recommendations import RETAINED, REPLACEMENT_PCT, build, site_payload


@pytest.fixture(scope="module")
def risk():
    return employee_risk_from_csv()


@pytest.fixture(scope="module")
def result(risk):
    return build(risk)


def test_three_recommendations(result):
    table, _ = result
    assert list(table["key"]) == ["overtime", "outreach", "early_tenure"]


def test_savings_follow_the_stated_formula(result, risk):
    table, _ = result
    ot = table.set_index("key").loc["overtime"]
    leavers = risk[(risk["over_time"] == "Yes") & (risk["attrition_flag"] == 1)]
    expected = (leavers["monthly_income"] * 12 * REPLACEMENT_PCT).sum() * RETAINED["mid"]
    assert ot["savings_mid"] == pytest.approx(expected)
    assert ot["savings_low"] < ot["savings_mid"] < ot["savings_high"]


def test_outreach_matches_the_app_cost_model(result, risk):
    table, _ = result
    out = table.set_index("key").loc["outreach"]
    est = program_estimate(risk, CostInputs(REPLACEMENT_PCT, 0.20, RETAINED["mid"], 500))
    assert out["savings_mid"] == pytest.approx(est["savings"])
    assert out["net_mid"] == pytest.approx(est["net"])
    assert out["break_even_retained"] == pytest.approx(est["break_even_success_rate"])


def test_combined_counts_each_leaver_once(result):
    table, combined = result
    # Overlap means the combined figure is below the sum but at least the largest single one.
    assert table["savings_mid"].max() <= combined["savings_mid"] < table["savings_mid"].sum()
    assert combined["leavers"] <= 237


def test_site_payload_is_complete_and_consistent(result, risk):
    table, combined = result
    payload = site_payload(table, combined, risk)
    assert payload["kpis"]["leavers"] == 237
    reached = [c["leavers_reached"] for c in payload["capacity"]]
    assert reached == sorted(reached)
    top20 = next(c for c in payload["capacity"] if c["pct"] == 20)
    assert top20["leavers_reached"] == 144
    assert payload["kpis"]["holdout_roc_auc"] < payload["kpis"]["auc_target"]
