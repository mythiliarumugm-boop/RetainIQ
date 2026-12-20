"""Phase 3 report: compare models, score every employee, explain and audit.

Run:  python -m retainiq.train          (reads the warehouse)
      python -m retainiq.train --csv    (reads the raw CSV; same frame)

Writes to reports/: model_comparison.csv, risk_scores.csv, shap_importance.csv,
fairness_audit.csv, fairness_gaps.csv, proxy_check.csv and three figures.
Saves the final model (fitted on all employees) to models/attrition_model.joblib.
"""

import argparse
import sys

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.metrics import roc_curve

from retainiq import explain, fairness
from retainiq.analysis_data import frame_from_csv, frame_from_warehouse
from retainiq.config import ROOT
from retainiq.model import (
    AUC_TARGET,
    CANDIDATES,
    FEATURES,
    PROXIES,
    bootstrap_auc_ci,
    build,
    candidate,
    capacity_threshold,
    compare_candidates,
    cv_splitter,
    metrics,
    select,
    split,
)
from retainiq.stats import TARGET

REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"
MODELS = ROOT / "models"

SERIES = ["#257de0", "#f47230", "#00b894"]   # categorical slots 1-3, in order
MUTED_MARK = "#c4c4c4"
TEXT, TEXT_MUTED, GRID = "#191919", "#666666", "#e6e6e6"
FOOTNOTE = "IBM HR Analytics dataset (fictional), n = 1,470."


def out_of_fold(df: pd.DataFrame, cand, features=FEATURES, explain_rows=True):
    """Score every employee with a model that did not see them (5-fold CV over
    all 1,470), and explain each score with that same fold's model. These are
    the scores HR would see; the fairness audit uses them too, because the 294
    holdout rows hold too few leavers per group to audit."""
    X, y = df[list(features)], df[TARGET]
    proba = pd.Series(np.nan, index=df.index)
    contrib = []
    for train_idx, test_idx in cv_splitter().split(X, y):
        tr, te = X.index[train_idx], X.index[test_idx]
        pipe = build(cand, y.loc[tr], features).fit(X.loc[tr], y.loc[tr])
        proba.loc[te] = pipe.predict_proba(X.loc[te])[:, 1]
        if explain_rows:
            contrib.append(explain.shap_by_feature(pipe, X.loc[tr], X.loc[te]))
    return proba, (pd.concat(contrib).loc[df.index] if explain_rows else None)


# ---------- figures ----------

def _style(ax):
    ax.tick_params(colors=TEXT_MUTED, labelsize=8, length=0)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(GRID)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def plot_roc(curves: dict, winner: str, path):
    fig, ax = plt.subplots(figsize=(6.4, 5.6), dpi=150)
    ax.plot([0, 1], [0, 1], color=MUTED_MARK, linewidth=1, linestyle="--")
    ax.text(0.62, 0.55, "random guess", color=TEXT_MUTED, fontsize=8, rotation=38)
    for (name, (fpr, tpr, auc, label)), color in zip(curves.items(), SERIES):
        lw = 2.4 if name == winner else 1.6
        ax.plot(fpr, tpr, color=color, linewidth=lw, label=f"{label}  AUC {auc:.4f}")
    ax.set_xlabel("False positive rate (stayers flagged)", color=TEXT_MUTED, fontsize=9)
    ax.set_ylabel("Recall (leavers flagged)", color=TEXT_MUTED, fontsize=9)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1.01)
    _style(ax)
    leg = ax.legend(loc="lower right", frameon=False, fontsize=8.5)
    for t in leg.get_texts():
        t.set_color(TEXT)
    fig.suptitle("Holdout ROC curves (294 employees, scored once)", x=0.02, ha="left",
                 fontsize=12, color=TEXT, fontweight="bold")
    fig.text(0.02, 0.01, f"{FOOTNOTE} Model chosen by cross-validation, not by this chart.",
             fontsize=7, color=TEXT_MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 0.95))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def plot_shap_importance(importance: pd.Series, path, top=12):
    imp = importance.head(top).iloc[::-1]
    fig, ax = plt.subplots(figsize=(8, 5.4), dpi=150)
    colors = [SERIES[1] if f in PROXIES else SERIES[0] for f in imp.index]
    labels = [explain.LABELS[f] for f in imp.index]
    ax.barh(labels, imp.values, color=colors, height=0.55)
    for y, (f, v) in enumerate(imp.items()):
        note = f"{v:.2f}" + (f"  proxy for {PROXIES[f].replace('_', ' ')}" if f in PROXIES else "")
        ax.text(v + 0.005, y, note, va="center", fontsize=8.5, color=TEXT)
    ax.set_xlim(0, imp.max() * 1.45)
    ax.set_xlabel("Mean |SHAP value| (log-odds): how far the feature moves a risk score on average",
                  color=TEXT_MUTED, fontsize=9)
    _style(ax)
    ax.yaxis.grid(False)
    ax.tick_params(axis="y", colors=TEXT, labelsize=9)
    fig.suptitle(f"What moves the risk score: top {top} features", x=0.02, ha="left",
                 fontsize=12, color=TEXT, fontweight="bold")
    fig.text(0.02, 0.905, "Orange = a proxy for a sensitive attribute the model never sees.",
             fontsize=9, color=TEXT_MUTED)
    fig.text(0.02, 0.01, f"{FOOTNOTE} SHAP explains the model, not the cause of leaving.",
             fontsize=7, color=TEXT_MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 0.9))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def plot_fairness(table: pd.DataFrame, overall_recall: float, path):
    attrs = ["age_band", "gender", "marital_status"]
    titles = {"age_band": "Age band", "gender": "Gender", "marital_status": "Marital status"}
    fig, axes = plt.subplots(1, 3, figsize=(10, 3.9), dpi=150, sharey=True)
    for ax, attr in zip(axes, attrs):
        t = table[table["attribute"] == attr].reset_index(drop=True)
        x = np.arange(len(t))
        ax.axhline(overall_recall, color=TEXT_MUTED, linewidth=1, linestyle="--")
        ax.vlines(x, t["recall_ci_low"], t["recall_ci_high"], color=SERIES[0], linewidth=2)
        ax.scatter(x, t["recall"], s=60, color=SERIES[0], edgecolor="white", linewidth=2, zorder=3)
        for xi, r, n in zip(x, t["recall"], t["leavers"]):
            ax.text(xi + 0.12, r, f"{r:.2f}", va="center", fontsize=8, color=TEXT,
                    bbox=dict(facecolor="white", edgecolor="none", pad=1))
        ax.set_xticks(x, [f"{g}\n{n} leavers" for g, n in zip(t["group"], t["leavers"])])
        ax.set_xlim(-0.5, len(t) - 0.5)
        ax.set_ylim(0, 1.05)
        ax.set_title(titles[attr], fontsize=10, color=TEXT, loc="left")
        _style(ax)
        ax.xaxis.grid(False)
    axes[0].set_ylabel("Recall: share of real leavers flagged", color=TEXT_MUTED, fontsize=9)
    axes[1].text(0.5, overall_recall - 0.06, f"overall {overall_recall:.2f}",
                 ha="center", fontsize=8, color=TEXT_MUTED)
    fig.suptitle("Does the model reach leavers equally in every group?", x=0.01, ha="left",
                 fontsize=12, color=TEXT, fontweight="bold")
    fig.text(0.01, 0.885, "Dots = recall; bars = bootstrap 95% CI. Out-of-fold scores for all 1,470 employees.",
             fontsize=9, color=TEXT_MUTED)
    fig.text(0.01, 0.01, f"{FOOTNOTE} Sensitive attributes are not model inputs.", fontsize=7, color=TEXT_MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 0.87))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


# ---------- pipeline ----------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", action="store_true", help="read the raw CSV instead of the warehouse")
    opts = parser.parse_args(argv)

    FIGURES.mkdir(parents=True, exist_ok=True)
    MODELS.mkdir(exist_ok=True)
    df = frame_from_csv() if opts.csv else frame_from_warehouse()
    train, test = split(df)

    # 1. Model choice and threshold: cross-validation on the training split only.
    comparison = compare_candidates(train)
    winner = select(comparison)
    thresholds = comparison.set_index("model")["threshold"]

    # 2. Holdout: every model scored once, at its own CV threshold.
    curves, holdout = {}, []
    for c in CANDIDATES:
        pipe = build(c, train[TARGET]).fit(train[FEATURES], train[TARGET])
        p = pipe.predict_proba(test[FEATURES])[:, 1]
        m = metrics(test[TARGET], p, thresholds[c.name])
        m["roc_auc_ci_low"], m["roc_auc_ci_high"] = bootstrap_auc_ci(test[TARGET], p)
        holdout.append({"model": c.name, **{f"holdout_{k}": v for k, v in m.items()}})
        fpr, tpr, _ = roc_curve(test[TARGET], p)
        curves[c.name] = (fpr, tpr, m["roc_auc"], c.label)
    comparison = comparison.merge(pd.DataFrame(holdout), on="model", how="left")
    comparison["selected"] = comparison["model"] == winner
    comparison.to_csv(REPORTS / "model_comparison.csv", index=False, float_format="%.4f")
    plot_roc(curves, winner, FIGURES / "roc_holdout.png")

    # 3. Out-of-fold scores and SHAP reasons for all employees.
    cand = candidate(winner)
    threshold = float(thresholds[winner])
    proba, contrib = out_of_fold(df, cand)
    reasons = explain.top_reasons(contrib, df[FEATURES])
    scores = pd.DataFrame({
        "employee_number": df["employee_number"],
        "risk_score": proba.round(4),
        "flagged": proba >= threshold,
        "attrition_flag": df[TARGET],
    }).join(reasons).sort_values("risk_score", ascending=False)
    scores.to_csv(REPORTS / "risk_scores.csv", index=False)
    importance = explain.global_importance(contrib)
    importance.rename("mean_abs_shap").rename_axis("feature").to_csv(
        REPORTS / "shap_importance.csv", float_format="%.4f")
    plot_shap_importance(importance, FIGURES / "shap_importance.png")

    # 4. Fairness audit on the same out-of-fold scores.
    oof_metrics = metrics(df[TARGET], proba.values, threshold)
    table, gaps = fairness.audit(df, df[TARGET], proba.values, threshold)
    table.to_csv(REPORTS / "fairness_audit.csv", index=False, float_format="%.4f")
    gaps.to_csv(REPORTS / "fairness_gaps.csv", index=False, float_format="%.4f")
    plot_fairness(table, oof_metrics["recall"], FIGURES / "fairness_recall.png")

    # 4b. Capacity: if HR can only talk to the top 10/20/30%, what is reached and is it fair?
    capacity = []
    for label, t in [("F2 threshold", threshold),
                     *((f"top {int(s * 100)}%", capacity_threshold(proba, s)) for s in (0.1, 0.2, 0.3))]:
        m = metrics(df[TARGET], proba.values, t)
        _, g = fairness.audit(df, df[TARGET], proba.values, t)
        capacity.append({"rule": label, "threshold": t, "flagged_pct": m["flagged_pct"],
                         "recall": m["recall"], "precision": m["precision"],
                         **{f"recall_gap_{a}": v for a, v in zip(g["attribute"], g["recall_gap"])}})
    capacity = pd.DataFrame(capacity)
    capacity.to_csv(REPORTS / "capacity.csv", index=False, float_format="%.4f")

    # 5. Proxies: what the features reveal, and the cost of removing known proxies.
    leakage = fairness.proxy_leakage(df, FEATURES)
    no_proxy_features = [f for f in FEATURES if f not in PROXIES]
    leakage_np = fairness.proxy_leakage(df, no_proxy_features)
    proba_np, _ = out_of_fold(df, cand, no_proxy_features, explain_rows=False)
    m_np = metrics(df[TARGET], proba_np.values, threshold)
    _, gaps_np = fairness.audit(df, df[TARGET], proba_np.values, threshold)
    proxy = leakage.merge(leakage_np, on="sensitive_target", suffixes=("", "_without_proxies"))
    variants = pd.DataFrame([
        {"variant": "all features", "roc_auc": oof_metrics["roc_auc"], "recall": oof_metrics["recall"],
         **{f"recall_gap_{a}": g for a, g in zip(gaps["attribute"], gaps["recall_gap"])}},
        {"variant": "proxies removed", "roc_auc": m_np["roc_auc"], "recall": m_np["recall"],
         **{f"recall_gap_{a}": g for a, g in zip(gaps_np["attribute"], gaps_np["recall_gap"])}},
    ])
    proxy.to_csv(REPORTS / "proxy_check.csv", index=False, float_format="%.4f")
    variants.to_csv(REPORTS / "proxy_variants.csv", index=False, float_format="%.4f")

    # 6. Final model for later phases: same recipe, fitted on everyone.
    final = build(cand, df[TARGET]).fit(df[FEATURES], df[TARGET])
    joblib.dump({"pipeline": final, "threshold": threshold, "features": FEATURES},
                MODELS / "attrition_model.joblib")

    # ---------- console summary ----------
    pd.set_option("display.width", 200)
    fmt = lambda v: f"{v:.3f}"  # noqa: E731
    print(comparison[["label", "imbalance", "threshold", "cv_roc_auc", "cv_pr_auc", "cv_recall",
                      "holdout_roc_auc", "holdout_pr_auc", "holdout_recall", "holdout_precision"]]
          .to_string(index=False, float_format=fmt))
    sel = comparison.set_index("model").loc[winner]
    verdict = "MET" if sel["holdout_roc_auc"] >= AUC_TARGET else "MISSED"
    print(f"\nSelected: {sel['label']} (threshold {threshold:.2f}); holdout ROC-AUC "
          f"{sel['holdout_roc_auc']:.4f} (95% CI {sel['holdout_roc_auc_ci_low']:.3f}-"
          f"{sel['holdout_roc_auc_ci_high']:.3f}) vs target {AUC_TARGET:.2f}: {verdict}")
    print(f"Out-of-fold, all employees: {oof_metrics}")
    print("\nTop features:\n" + importance.head(8).to_string(float_format=fmt))
    print("\nFairness gaps:\n" + gaps.to_string(index=False, float_format=fmt))
    print("\nProxy leakage:\n" + proxy.to_string(index=False, float_format=fmt))
    print("\nCapacity:\n" + capacity.to_string(index=False, float_format=fmt))
    print("\nVariants:\n" + variants.to_string(index=False, float_format=fmt))
    print(f"\nFlagged employees whose top reasons use a proxy: "
          f"{scores.loc[scores['flagged'], 'reason_uses_proxy'].mean():.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
