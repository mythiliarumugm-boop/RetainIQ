"""Phase 3: models, explanations and fairness audit."""

import numpy as np
import pandas as pd
import pytest
from imblearn.pipeline import Pipeline as ImbPipeline

from retainiq import explain, fairness
from retainiq.analysis_data import frame_from_csv
from retainiq.model import (
    CANDIDATES,
    FEATURES,
    PROXIES,
    SMOTE_COMPARISON,
    bootstrap_auc_ci,
    build,
    candidate,
    capacity_threshold,
    compare_candidates,
    f2_threshold,
    metrics,
    select,
    split,
)
from retainiq.stats import SENSITIVE, TARGET


@pytest.fixture(scope="module")
def frame():
    return frame_from_csv()


@pytest.fixture(scope="module")
def parts(frame):
    return split(frame)


@pytest.fixture(scope="module")
def comparison(parts):
    return compare_candidates(parts[0]).set_index("model")


@pytest.fixture(scope="module")
def fitted_logistic(parts):
    train, _ = parts
    return build(candidate("logistic"), train[TARGET]).fit(train[FEATURES], train[TARGET])


# ---------- inputs and split ----------

def test_no_sensitive_or_id_features():
    assert not set(FEATURES) & set(SENSITIVE)
    assert "employee_number" not in FEATURES and TARGET not in FEATURES


def test_features_exist_in_frame(frame):
    assert set(FEATURES) <= set(frame.columns)


def test_proxies_are_model_features():
    assert set(PROXIES) <= set(FEATURES)
    assert set(PROXIES.values()) <= set(SENSITIVE)


def test_split_is_stratified_and_disjoint(parts):
    train, test = parts
    assert (len(train), len(test)) == (1176, 294)
    assert not set(train["employee_number"]) & set(test["employee_number"])
    assert abs(train[TARGET].mean() - test[TARGET].mean()) < 0.01


def test_smote_runs_inside_the_pipeline(parts):
    # imblearn's Pipeline applies SMOTE in fit only, so CV test folds are never resampled.
    model = build(SMOTE_COMPARISON, parts[0][TARGET])
    assert isinstance(model, ImbPipeline) and "smote" in model.named_steps


# ---------- methods against known answers ----------

def test_f2_threshold_finds_the_perfect_cut():
    y = np.array([0, 0, 0, 1, 1])
    proba = np.array([0.1, 0.2, 0.3, 0.6, 0.9])
    t = f2_threshold(y, proba)
    assert 0.3 < t <= 0.6
    assert metrics(y, proba, t)["recall"] == 1.0


def test_metrics_perfect_predictor():
    y = np.array([0, 0, 1, 1])
    m = metrics(y, np.array([0.1, 0.2, 0.8, 0.9]), 0.5)
    assert m["roc_auc"] == 1.0 and m["recall"] == 1.0 and m["precision"] == 1.0
    assert m["flagged_pct"] == 50.0


def test_bootstrap_ci_contains_point_estimate():
    rng = np.random.default_rng(0)
    y = rng.integers(0, 2, 300)
    proba = y * 0.3 + rng.random(300)
    from sklearn.metrics import roc_auc_score
    low, high = bootstrap_auc_ci(y, proba)
    assert low < roc_auc_score(y, proba) < high


def test_capacity_threshold_flags_requested_share():
    proba = np.linspace(0, 1, 1000)
    assert (proba >= capacity_threshold(proba, 0.2)).mean() == pytest.approx(0.2, abs=0.002)


def test_select_ignores_smote_comparison():
    comp = pd.DataFrame({"model": ["logistic", "xgboost", "logistic_smote"],
                         "cv_roc_auc": [0.80, 0.79, 0.99]})
    assert select(comp) == "logistic"


# ---------- model findings (regression checks on the reported results) ----------

def test_all_three_models_compared(comparison):
    assert {c.name for c in CANDIDATES} <= set(comparison.index)


def test_logistic_regression_wins_cross_validation(comparison):
    assert select(comparison.reset_index()) == "logistic"
    assert comparison.loc["logistic", "cv_roc_auc"] > 0.80


def test_smote_does_not_beat_class_weights(comparison):
    assert comparison.loc["logistic_smote", "cv_roc_auc"] <= comparison.loc["logistic", "cv_roc_auc"] + 0.005


def test_every_model_beats_chance_by_a_margin(comparison):
    assert (comparison["cv_roc_auc"] > 0.75).all()


# ---------- explanations ----------

def test_source_feature_maps_one_hot_columns():
    assert explain.source_feature("job_role_Sales Representative", FEATURES) == "job_role"
    assert explain.source_feature("over_time_Yes", FEATURES) == "over_time"
    assert explain.source_feature("monthly_income", FEATURES) == "monthly_income"


def test_every_feature_has_a_label():
    assert set(FEATURES) <= set(explain.LABELS)


def test_shap_values_add_up_to_the_prediction(parts, fitted_logistic):
    # SHAP's defining property: base value + contributions = model output (log-odds).
    train, test = parts
    X_tr, X_te = train[FEATURES], test[FEATURES].head(25)
    contrib = explain.shap_by_feature(fitted_logistic, X_tr, X_te)
    model = fitted_logistic.named_steps["model"]
    logit = fitted_logistic.decision_function(X_te)
    base = model.intercept_[0] + model.coef_[0] @ fitted_logistic.named_steps["prep"].transform(X_tr).mean(axis=0)
    np.testing.assert_allclose(base + contrib.sum(axis=1), logit, atol=1e-6)
    assert list(contrib.columns) == FEATURES


def test_top_reasons_are_positive_and_at_most_three():
    X = pd.DataFrame({"over_time": ["Yes", "No"], "monthly_income": [2100.0, 9000.0],
                      "stock_option_level": [0, 1], "job_level": [1, 3]})
    contrib = pd.DataFrame({"over_time": [0.9, -0.5], "monthly_income": [0.4, -0.2],
                            "stock_option_level": [0.6, -0.1], "job_level": [0.1, 0.05]})
    r = explain.top_reasons(contrib, X)
    assert r.loc[0, "reason_1"] == "Works overtime: Yes"
    assert r.loc[0, "reason_2"] == "Stock option level (0-3): 0"
    assert r.loc[0, "reason_3"] == "Monthly income: $2,100"
    assert bool(r.loc[0, "reason_uses_proxy"]) is True
    # Employee 1 has a single positive contribution: one reason, no padding.
    assert r.loc[1, "reason_1"] == "Job level (1-5): 3"
    assert pd.isna(r.loc[1, "reason_2"])


# ---------- fairness ----------

def test_group_rates_known_values():
    y = np.array([1, 1, 1, 1, 0, 0, 0, 0])
    pred = np.array([1, 1, 1, 0, 1, 0, 0, 0], bool)
    recall, fpr, sel = fairness._rates(y, pred)
    assert (recall, fpr, sel) == (0.75, 0.25, 0.5)


def test_identical_groups_have_no_flagged_gap():
    y = np.tile([1, 1, 0, 0], 100)
    pred = np.tile([1, 0, 1, 0], 100).astype(bool)
    groups = pd.Series(np.repeat(["a", "b"], 200))
    gap = fairness.recall_gap(y, pred, groups, np.random.default_rng(0))
    assert gap["recall_gap"] == pytest.approx(0.0) and not gap["flagged"]


def test_large_real_gap_is_flagged():
    y = np.ones(400, int)
    pred = np.r_[np.ones(200), np.zeros(200)].astype(bool)
    groups = pd.Series(np.repeat(["a", "b"], 200))
    gap = fairness.recall_gap(y, pred, groups, np.random.default_rng(0))
    assert gap["recall_gap"] == pytest.approx(1.0) and gap["flagged"]


def test_group_table_covers_every_group(frame):
    proba = np.full(len(frame), 0.5)
    table, gaps = fairness.audit(frame, frame[TARGET], proba, 0.4)
    assert set(table["attribute"]) == {"age_band", "gender", "marital_status"}
    assert table.groupby("attribute")["n"].sum().eq(len(frame)).all()
    assert (table["recall"] == 1.0).all()   # everyone flagged
    assert not gaps["flagged"].any()


def test_stock_options_leak_marital_status(frame):
    # Phase 2 finding: the features reveal "Single" almost perfectly, through stock options.
    with_proxies = fairness.proxy_leakage(frame, FEATURES).set_index("sensitive_target")
    without = fairness.proxy_leakage(frame, [f for f in FEATURES if f not in PROXIES]).set_index("sensitive_target")
    assert with_proxies.loc["marital_status = Single", "auc_from_features"] > 0.90
    assert without.loc["marital_status = Single", "auc_from_features"] < 0.60
    # Age information is spread across tenure features: removing one proxy barely helps.
    assert without.loc["age < 30", "auc_from_features"] > 0.80
    # Gender is not recoverable from the features.
    assert abs(with_proxies.loc["gender = Female", "auc_from_features"] - 0.5) < 0.05
