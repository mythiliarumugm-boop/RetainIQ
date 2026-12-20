"""Statistical tests of attrition drivers.

Design choices, and why:

* Categorical and ordinal drivers (overtime, job role, 1-4 survey scores) use a
  chi-squared test of independence. Survey scores are ordinal: the gap between
  "1" and "2" is not known to equal the gap between "3" and "4", so a t-test on
  their means would assume something the data doesn't support.
* Numeric drivers use Welch's t-test, which does not assume equal variances in
  the two groups. Income and tenure are right-skewed, so every t-test is paired
  with a Mann-Whitney U test as a robustness check that doesn't assume normality.
* Every p-value comes with an effect size. With 1,470 people a trivial effect can
  still reach p < 0.05; the effect size says whether it is big enough to matter.
* All candidate drivers are corrected together with Holm-Bonferroni. Testing 13
  hypotheses at 0.05 gives a ~49% chance of at least one false positive; Holm
  holds that family-wise error rate at 5%.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

ALPHA = 0.05
TARGET = "attrition_flag"

# Attributes HR must not act on. They are never candidate drivers; they are
# summarised separately as context for the Phase 3 fairness audit.
SENSITIVE = ("age", "gender", "marital_status")


@dataclass(frozen=True)
class Driver:
    column: str
    kind: str          # "categorical" or "numeric"
    label: str         # plain-English name for reports
    actionable_by: str # what HR lever it maps to


DRIVERS = [
    Driver("over_time", "categorical", "Works overtime", "Workload / staffing"),
    Driver("job_role", "categorical", "Job role", "Role-specific programs"),
    Driver("business_travel", "categorical", "Business travel frequency", "Travel policy"),
    Driver("stock_option_level", "categorical", "Stock option level", "Equity grants"),
    Driver("job_satisfaction", "categorical", "Job satisfaction (1-4)", "Manager 1:1s, survey follow-up"),
    Driver("environment_satisfaction", "categorical", "Environment satisfaction (1-4)", "Workplace improvements"),
    Driver("work_life_balance", "categorical", "Work-life balance (1-4)", "Flexible work"),
    Driver("below_peer_median_pay", "categorical", "Paid below role+level peer median", "Pay-equity adjustment"),
    Driver("monthly_income", "numeric", "Monthly income", "Compensation"),
    Driver("years_at_company", "numeric", "Years at company", "Onboarding / early tenure"),
    Driver("distance_from_home", "numeric", "Distance from home", "Remote / hybrid work"),
    Driver("years_since_last_promotion", "numeric", "Years since last promotion", "Promotion cadence"),
    Driver("percent_salary_hike", "numeric", "Last salary increase (%)", "Merit increase budget"),
]


# ---------- effect sizes ----------

def cramers_v(table: pd.DataFrame | np.ndarray) -> float:
    """Strength of association for a contingency table, 0 (none) to 1 (perfect)."""
    table = np.asarray(table)
    chi2 = stats.chi2_contingency(table, correction=False)[0]
    n = table.sum()
    k = min(table.shape) - 1
    return float(np.sqrt(chi2 / (n * k))) if k > 0 else 0.0


def cohens_d(a: np.ndarray, b: np.ndarray) -> float:
    """Standardised mean difference (a - b) using the pooled standard deviation."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    na, nb = len(a), len(b)
    pooled = np.sqrt(((na - 1) * a.var(ddof=1) + (nb - 1) * b.var(ddof=1)) / (na + nb - 2))
    return float((a.mean() - b.mean()) / pooled)


def effect_magnitude(value: float, measure: str) -> str:
    """Cohen's conventional labels. With a binary outcome every table is 2 x k,
    so the df-adjusted Cramer's V thresholds equal the 2 x 2 ones."""
    cut = {"cramers_v": (0.1, 0.3, 0.5), "cohens_d": (0.2, 0.5, 0.8)}[measure]
    v = abs(value)
    if v < cut[0]:
        return "negligible"
    if v < cut[1]:
        return "small"
    if v < cut[2]:
        return "medium"
    return "large"


# ---------- multiple testing ----------

def holm_adjust(pvalues) -> np.ndarray:
    """Holm-Bonferroni adjusted p-values (step-down, monotone, capped at 1)."""
    p = np.asarray(pvalues, float)
    m = len(p)
    order = np.argsort(p)
    adjusted = np.empty(m)
    running_max = 0.0
    for rank, idx in enumerate(order):
        running_max = max(running_max, min(1.0, (m - rank) * p[idx]))
        adjusted[idx] = running_max
    return adjusted


# ---------- tests ----------

def chi2_test(df: pd.DataFrame, column: str) -> dict:
    table = pd.crosstab(df[column], df[TARGET])
    chi2, p, dof, expected = stats.chi2_contingency(table, correction=False)
    rates = df.groupby(column)[TARGET].mean() * 100
    return {
        "test": "chi-squared",
        "statistic": chi2,
        "dof": dof,
        "p_value": p,
        "effect_measure": "cramers_v",
        "effect_size": cramers_v(table),
        # Chi-squared is unreliable when expected cell counts are small (< 5).
        "assumption_ok": bool(expected.min() >= 5),
        "detail": f"rate range {rates.min():.1f}%-{rates.max():.1f}% "
                  f"(highest: {rates.idxmax()})",
    }


def welch_test(df: pd.DataFrame, column: str) -> dict:
    left = df.loc[df[TARGET] == 1, column]
    stayed = df.loc[df[TARGET] == 0, column]
    t, p = stats.ttest_ind(left, stayed, equal_var=False)
    _, p_mw = stats.mannwhitneyu(left, stayed, alternative="two-sided")
    return {
        "test": "Welch t-test",
        "statistic": t,
        "dof": np.nan,
        "p_value": p,
        "p_mannwhitney": p_mw,
        "effect_measure": "cohens_d",
        "effect_size": cohens_d(left, stayed),
        # Welch is robust to unequal variances; with n=237 vs 1,233 the means are
        # close to normal (CLT). Mann-Whitney agreeing is the robustness check.
        "assumption_ok": bool((p_mw < ALPHA) == (p < ALPHA)),
        "detail": f"mean leavers {left.mean():,.1f} vs stayers {stayed.mean():,.1f} "
                  f"(median {left.median():,.0f} vs {stayed.median():,.0f})",
    }


def association_strength(row: pd.Series) -> float:
    """Put both effect sizes on one 0-1 scale for ranking and charting.
    Cohen's d converts to a point-biserial correlation r = d / sqrt(d^2 + a),
    with a = (n1 + n2)^2 / (n1 * n2) to account for unequal group sizes. For a
    binary outcome, Cramer's V is itself a correlation-type measure (|phi|)."""
    if row["effect_measure"] == "cramers_v":
        return abs(row["effect_size"])
    n1, n0 = row["n_left"], row["n_stayed"]
    a = (n1 + n0) ** 2 / (n1 * n0)
    d = row["effect_size"]
    return abs(d) / np.sqrt(d ** 2 + a)


def run_driver_tests(df: pd.DataFrame, drivers=DRIVERS) -> pd.DataFrame:
    if any(d.column in SENSITIVE for d in drivers):
        raise ValueError("sensitive attributes cannot be tested as attrition drivers")
    rows = []
    for d in drivers:
        res = chi2_test(df, d.column) if d.kind == "categorical" else welch_test(df, d.column)
        rows.append({"driver": d.column, "label": d.label, "kind": d.kind,
                     "actionable_by": d.actionable_by, **res})
    out = pd.DataFrame(rows)
    out["n_left"] = int(df[TARGET].sum())
    out["n_stayed"] = int((df[TARGET] == 0).sum())
    out["p_holm"] = holm_adjust(out["p_value"])
    out["significant"] = out["p_holm"] < ALPHA
    out["magnitude"] = [effect_magnitude(v, m) for v, m in zip(out["effect_size"], out["effect_measure"])]
    out["association"] = out.apply(association_strength, axis=1)
    return out.sort_values("association", ascending=False).reset_index(drop=True)


def sensitive_attribute_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Attrition by sensitive attribute: descriptive context for the fairness
    audit only. Not drivers, not model features, not grounds for HR action."""
    frames = []
    age_band = pd.cut(df["age"], [17, 29, 39, 49, 100], labels=["18-29", "30-39", "40-49", "50+"])
    for name, series in [("age_band", age_band), ("gender", df["gender"]), ("marital_status", df["marital_status"])]:
        g = df.groupby(series, observed=True)[TARGET].agg(headcount="size", leavers="sum")
        g["attrition_rate_pct"] = (100 * g["leavers"] / g["headcount"]).round(1)
        frames.append(g.reset_index(names="group").assign(attribute=name))
    return pd.concat(frames, ignore_index=True)[["attribute", "group", "headcount", "leavers", "attrition_rate_pct"]]
