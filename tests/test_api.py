"""Phase 5: prediction API and the closed-form SHAP scorer behind it."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from retainiq import api, explain
from retainiq.analysis_data import frame_from_csv
from retainiq.model import FEATURES
from retainiq.scoring import Scorer

EXAMPLE = api.EmployeeProfile.model_config["json_schema_extra"]["example"]


@pytest.fixture(scope="module")
def client():
    api.STATE.clear()
    api.load_state(url="")          # CSV source: deterministic, no database needed
    with TestClient(api.app) as c:
        yield c


@pytest.fixture(scope="module")
def frame():
    return frame_from_csv()


def with_changes(**changes):
    return {**EXAMPLE, **changes}


# ---------- scorer ----------

def test_closed_form_shap_equals_linear_explainer(frame):
    scorer = Scorer(frame)
    X = frame[FEATURES].head(20)
    ours = scorer.contributions(X)
    reference = explain.shap_by_feature(scorer.pipeline, frame[FEATURES], X)
    np.testing.assert_allclose(ours.values, reference.values, atol=1e-6)


def test_contributions_add_up_to_the_log_odds(frame):
    scorer = Scorer(frame)
    X = frame[FEATURES].head(10)
    logit = scorer.pipeline.decision_function(X)
    base = scorer.pipeline.named_steps["model"].intercept_[0] + scorer.coef @ scorer.background_mean
    np.testing.assert_allclose(base + scorer.contributions(X).sum(axis=1), logit, atol=1e-6)


# ---------- endpoints ----------

def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["model_version"]


def test_model_card_states_the_known_limitations(client):
    card = client.get("/model").json()
    assert card["holdout_roc_auc"] < card["holdout_roc_auc_target"]
    assert set(card["excluded_sensitive_attributes"]) == {"age", "gender", "marital_status"}
    assert not set(card["excluded_sensitive_attributes"]) & set(card["features"])


def test_predict_returns_ranked_positive_reasons(client):
    r = client.post("/predict", json=EXAMPLE)
    assert r.status_code == 200
    body = r.json()
    assert 0 <= body["risk_percentile"] <= 100
    contribs = [x["contribution"] for x in body["reasons"]]
    assert 1 <= len(contribs) <= 3 and all(c > 0 for c in contribs) and contribs == sorted(contribs, reverse=True)
    assert body["warnings"] == []


def test_high_risk_profile_is_in_top_20(client):
    # Overtime, frequent travel, low satisfaction, junior, new: the classic high-risk profile.
    body = client.post("/predict", json=EXAMPLE).json()
    assert body["in_top_20_pct"] and body["risk_percentile"] >= 80


def test_removing_overtime_lowers_the_score(client):
    yes = client.post("/predict", json=with_changes(over_time="Yes")).json()["risk_score"]
    no = client.post("/predict", json=with_changes(over_time="No")).json()["risk_score"]
    assert no < yes


@pytest.mark.parametrize("field, value", [("age", 30), ("gender", "Female"), ("marital_status", "Single")])
def test_sensitive_attributes_are_rejected(client, field, value):
    r = client.post("/predict", json=with_changes(**{field: value}))
    assert r.status_code == 422


@pytest.mark.parametrize("field, value", [("job_satisfaction", 5), ("over_time", "Sometimes"),
                                          ("job_role", "Astronaut"), ("monthly_income", -1)])
def test_invalid_values_are_rejected(client, field, value):
    assert client.post("/predict", json=with_changes(**{field: value})).status_code == 422


def test_missing_feature_is_rejected(client):
    body = dict(EXAMPLE)
    body.pop("over_time")
    assert client.post("/predict", json=body).status_code == 422


def test_extrapolation_is_flagged(client):
    body = client.post("/predict", json=with_changes(monthly_income=50_000)).json()
    assert any("monthly_income" in w for w in body["warnings"])


def test_existing_employee_returns_published_score(client):
    body = client.get("/employees/478").json()
    assert body["risk_rank"] == 1 and body["in_top_20_pct"]
    assert body["reasons"][0] == "Works overtime: Yes"


def test_unknown_employee_is_404(client):
    assert client.get("/employees/999999").status_code == 404
