"""Fairness audit: does the model miss leavers in some groups more than others?

Leaving sensitive attributes out of the model ("fairness through unawareness")
is not enough when other features carry the same information. So the audit
checks three things:

1. Outcomes by group: recall (share of real leavers flagged), false positive
   rate and selection rate by age band, gender and marital status. The main
   criterion is equal opportunity: similar recall across groups. A group with
   low recall gets fewer retention conversations for the same real risk.
2. Uncertainty: a group may hold only 20-40 leavers, so a recall gap of 0.10
   can be noise. Every group recall and every gap comes with a bootstrap 95% CI.
   A gap is flagged only if its CI excludes zero AND it exceeds 0.10.
3. Proxies: how well the model's features predict each sensitive attribute,
   and what happens to accuracy and gaps when the known proxies are removed.

Higher selection rates for higher-attrition groups (e.g. under-30s) are not by
themselves unfair: if a group really leaves more, a calibrated model flags it
more. That is why recall, not selection rate, is the main criterion.
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_predict
from sklearn.metrics import roc_auc_score
from sklearn.pipeline import Pipeline

from retainiq.model import cv_splitter, preprocessor

GAP_THRESHOLD = 0.10
N_BOOT = 2000
AGE_BINS = [17, 29, 39, 49, 100]
AGE_LABELS = ["18-29", "30-39", "40-49", "50+"]


def sensitive_groups(df: pd.DataFrame) -> dict[str, pd.Series]:
    return {
        "age_band": pd.cut(df["age"], AGE_BINS, labels=AGE_LABELS).astype(str),
        "gender": df["gender"].astype(str),
        "marital_status": df["marital_status"].astype(str),
    }


def _rates(y: np.ndarray, pred: np.ndarray) -> tuple[float, float, float]:
    pos, neg = y == 1, y == 0
    recall = pred[pos].mean() if pos.any() else np.nan
    fpr = pred[neg].mean() if neg.any() else np.nan
    return recall, fpr, pred.mean()


def group_table(y, pred, groups: pd.Series, attribute: str, rng: np.random.Generator) -> pd.DataFrame:
    """Per-group rates with bootstrap CIs (resampling within each group)."""
    y, pred, g = np.asarray(y), np.asarray(pred, bool), np.asarray(groups)
    rows = []
    for name in sorted(pd.unique(g)):
        m = g == name
        yg, pg = y[m], pred[m]
        recall, fpr, sel = _rates(yg, pg)
        boot = np.array([_rates(yg[i], pg[i])[0]
                         for i in (rng.integers(0, m.sum(), m.sum()) for _ in range(N_BOOT))])
        flagged_leavers = pg & (yg == 1)
        rows.append({
            "attribute": attribute, "group": name, "n": int(m.sum()), "leavers": int(yg.sum()),
            "attrition_rate": yg.mean(), "selection_rate": sel, "recall": recall,
            "recall_ci_low": np.nanpercentile(boot, 2.5), "recall_ci_high": np.nanpercentile(boot, 97.5),
            "fpr": fpr,
            "precision": flagged_leavers.sum() / pg.sum() if pg.any() else np.nan,
        })
    return pd.DataFrame(rows)


def recall_gap(y, pred, groups: pd.Series, rng: np.random.Generator) -> dict:
    """Largest minus smallest group recall, with a bootstrap CI on that gap.
    The gap is between the two groups that are extreme in the point estimate,
    so the CI answers "is this specific gap real?"."""
    y, pred, g = np.asarray(y), np.asarray(pred, bool), np.asarray(groups)
    recalls = {name: _rates(y[g == name], pred[g == name])[0] for name in pd.unique(g)}
    hi, lo = max(recalls, key=recalls.get), min(recalls, key=recalls.get)
    idx = {name: np.flatnonzero(g == name) for name in (hi, lo)}
    boot = []
    for _ in range(N_BOOT):
        r = {}
        for name, ix in idx.items():
            s = rng.choice(ix, len(ix))
            r[name] = _rates(y[s], pred[s])[0]
        boot.append(r[hi] - r[lo])
    low, high = np.nanpercentile(boot, [2.5, 97.5])
    gap = recalls[hi] - recalls[lo]
    return {"highest_group": hi, "lowest_group": lo, "recall_gap": gap,
            "gap_ci_low": low, "gap_ci_high": high,
            "flagged": bool(gap > GAP_THRESHOLD and low > 0)}


def audit(df: pd.DataFrame, y, proba, threshold: float, seed: int = 42):
    """Group table and gap summary for all three sensitive attributes."""
    rng = np.random.default_rng(seed)
    pred = np.asarray(proba) >= threshold
    tables, gaps = [], []
    for attribute, groups in sensitive_groups(df).items():
        tables.append(group_table(y, pred, groups, attribute, rng))
        gaps.append({"attribute": attribute, **recall_gap(y, pred, groups, rng)})
    return pd.concat(tables, ignore_index=True), pd.DataFrame(gaps)


def proxy_leakage(df: pd.DataFrame, features) -> pd.DataFrame:
    """Cross-validated ROC-AUC for predicting each sensitive attribute from the
    model's features. 0.5 = the features carry no information about it;
    well above 0.5 = the model could treat groups differently without seeing
    the attribute."""
    targets = {
        "marital_status = Single": (df["marital_status"] == "Single").astype(int),
        "age < 30": (df["age"] < 30).astype(int),
        "gender = Female": (df["gender"] == "Female").astype(int),
    }
    X = df[list(features)]
    rows = []
    for name, t in targets.items():
        clf = Pipeline([("prep", preprocessor(features)),
                        ("model", LogisticRegression(max_iter=5000))])
        p = cross_val_predict(clf, X, t, cv=cv_splitter(), method="predict_proba")[:, 1]
        rows.append({"sensitive_target": name, "auc_from_features": roc_auc_score(t, p)})
    return pd.DataFrame(rows)
