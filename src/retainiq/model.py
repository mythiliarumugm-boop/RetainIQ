"""Attrition risk models: features, candidate models, evaluation, threshold.

Design choices, and why:

* Sensitive attributes (age, gender, marital status) are never model inputs.
  That alone does not make the model fair: other features can stand in for
  them (see fairness.py), so the audit checks outcomes, not just inputs.
* One stratified 80/20 split. The 20% holdout is scored once, at the end;
  model choice and the decision threshold come only from 5-fold cross-validation
  on the 80%. Picking either on the holdout would make its score optimistic.
* 16% of employees left. A model that predicts "stays" for everyone is 84%
  accurate and useless, so accuracy is never reported. ROC-AUC measures ranking,
  PR-AUC measures how clean the flagged list is, recall measures how many
  leavers HR would reach.
* Imbalance is handled with class weights. SMOTE (synthetic leavers) is run as
  a comparison, inside the CV folds so synthetic rows never leak into scoring.
* The threshold maximises F2, which weighs recall twice as much as precision:
  a missed leaver costs a replacement hire, a false alarm costs one
  conversation with a manager.
"""

from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd
from imblearn.over_sampling import SMOTE
from imblearn.pipeline import Pipeline as ImbPipeline
from sklearn.base import clone
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    fbeta_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import StratifiedKFold, cross_val_predict, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier

from retainiq.stats import SENSITIVE, TARGET

SEED = 42
TEST_SIZE = 0.2
CV_FOLDS = 5
AUC_TARGET = 0.80

CATEGORICAL = ["business_travel", "department", "education_field", "job_role", "over_time"]
NUMERIC = [
    "distance_from_home", "education", "environment_satisfaction", "job_involvement",
    "job_level", "job_satisfaction", "monthly_income", "num_companies_worked",
    "percent_salary_hike", "performance_rating", "relationship_satisfaction",
    "stock_option_level", "total_working_years", "training_times_last_year",
    "work_life_balance", "years_at_company", "years_in_current_role",
    "years_since_last_promotion", "years_with_curr_manager",
]
FEATURES = CATEGORICAL + NUMERIC

# Features found in Phase 2 to stand in for a sensitive attribute.
PROXIES = {"stock_option_level": "marital_status", "total_working_years": "age"}

assert not set(FEATURES) & set(SENSITIVE), "sensitive attributes must not be model features"


def split(df: pd.DataFrame):
    """Stratified so the holdout keeps the 16% leaver rate."""
    return train_test_split(df, test_size=TEST_SIZE, stratify=df[TARGET], random_state=SEED)


def cv_splitter() -> StratifiedKFold:
    return StratifiedKFold(CV_FOLDS, shuffle=True, random_state=SEED)


def preprocessor(features=FEATURES) -> ColumnTransformer:
    cat = [c for c in CATEGORICAL if c in features]
    num = [c for c in NUMERIC if c in features]
    return ColumnTransformer(
        [("cat", OneHotEncoder(handle_unknown="ignore", sparse_output=False), cat),
         ("num", StandardScaler(), num)],
        verbose_feature_names_out=False,
    )


@dataclass(frozen=True)
class Candidate:
    name: str
    label: str
    build: Callable[[float, list], object]   # (neg/pos ratio, features) -> unfitted pipeline
    imbalance: str


def _logistic(_ratio, features):
    # C < 1 regularises: 29 one-hot + numeric columns against 190 leavers per fold.
    return Pipeline([("prep", preprocessor(features)),
                     ("model", LogisticRegression(C=0.3, class_weight="balanced", max_iter=5000))])


def _logistic_smote(_ratio, features):
    return ImbPipeline([("prep", preprocessor(features)),
                        ("smote", SMOTE(random_state=SEED)),
                        ("model", LogisticRegression(C=0.3, max_iter=5000))])


def _forest(_ratio, features):
    return Pipeline([("prep", preprocessor(features)),
                     ("model", RandomForestClassifier(
                         n_estimators=500, min_samples_leaf=5, class_weight="balanced_subsample",
                         random_state=SEED, n_jobs=-1))])


def _xgboost(ratio, features):
    # Shallow trees and a low learning rate: 1,176 training rows overfit fast.
    return Pipeline([("prep", preprocessor(features)),
                     ("model", XGBClassifier(
                         n_estimators=400, learning_rate=0.03, max_depth=3, subsample=0.8,
                         colsample_bytree=0.7, scale_pos_weight=ratio,
                         random_state=SEED, n_jobs=4))])


CANDIDATES = [
    Candidate("logistic", "Logistic regression", _logistic, "class weights"),
    Candidate("random_forest", "Random forest", _forest, "class weights"),
    Candidate("xgboost", "XGBoost", _xgboost, "scale_pos_weight"),
]
SMOTE_COMPARISON = Candidate("logistic_smote", "Logistic regression + SMOTE", _logistic_smote, "SMOTE")


def neg_pos_ratio(y) -> float:
    y = np.asarray(y)
    return float((y == 0).sum() / (y == 1).sum())


def build(candidate: Candidate, y, features=FEATURES):
    return candidate.build(neg_pos_ratio(y), list(features))


def oof_proba(estimator, X, y) -> np.ndarray:
    """Out-of-fold probabilities: each row is scored by a model that never saw it."""
    return cross_val_predict(clone(estimator), X, y, cv=cv_splitter(), method="predict_proba")[:, 1]


def f2_threshold(y, proba) -> float:
    """Threshold that maximises F2 on out-of-fold predictions."""
    grid = np.round(np.arange(0.05, 0.951, 0.01), 2)
    scores = [fbeta_score(y, proba >= t, beta=2, zero_division=0) for t in grid]
    return float(grid[int(np.argmax(scores))])


def metrics(y, proba, threshold: float) -> dict:
    y = np.asarray(y)
    pred = proba >= threshold
    return {
        "roc_auc": roc_auc_score(y, proba),
        "pr_auc": average_precision_score(y, proba),
        "recall": recall_score(y, pred, zero_division=0),
        "precision": precision_score(y, pred, zero_division=0),
        "f2": fbeta_score(y, pred, beta=2, zero_division=0),
        "flagged_pct": 100 * pred.mean(),
    }


def bootstrap_auc_ci(y, proba, n_boot: int = 2000, seed: int = SEED) -> tuple[float, float]:
    """95% bootstrap CI for ROC-AUC. A 294-row holdout with 47 leavers gives a
    wide interval; the CI says how much a single holdout number can be trusted."""
    y, proba = np.asarray(y), np.asarray(proba)
    rng = np.random.default_rng(seed)
    aucs = []
    for _ in range(n_boot):
        i = rng.integers(0, len(y), len(y))
        if y[i].min() != y[i].max():
            aucs.append(roc_auc_score(y[i], proba[i]))
    low, high = np.percentile(aucs, [2.5, 97.5])
    return float(low), float(high)


def capacity_threshold(proba, share: float) -> float:
    """Score cut-off that flags the top `share` of employees: for when HR can
    only hold so many retention conversations."""
    return float(np.quantile(np.asarray(proba), 1 - share))


def compare_candidates(train: pd.DataFrame, candidates=None, features=FEATURES) -> pd.DataFrame:
    """Cross-validated comparison on the training split only."""
    candidates = candidates or [*CANDIDATES, SMOTE_COMPARISON]
    X, y = train[list(features)], train[TARGET]
    rows = []
    for c in candidates:
        proba = oof_proba(build(c, y, features), X, y)
        t = f2_threshold(y, proba)
        rows.append({"model": c.name, "label": c.label, "imbalance": c.imbalance,
                     "threshold": t, **{f"cv_{k}": v for k, v in metrics(y, proba, t).items()}})
    return pd.DataFrame(rows)


def select(comparison: pd.DataFrame) -> str:
    """Pick by CV ROC-AUC among the three main models. SMOTE is a comparison of
    imbalance methods, not a fourth contender."""
    main = comparison[comparison["model"].isin([c.name for c in CANDIDATES])]
    return str(main.loc[main["cv_roc_auc"].idxmax(), "model"])


def candidate(name: str) -> Candidate:
    return next(c for c in [*CANDIDATES, SMOTE_COMPARISON] if c.name == name)
