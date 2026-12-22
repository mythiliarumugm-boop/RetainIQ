"""Logic behind the Streamlit app, kept out of the UI so it can be tested.

Three questions, one per page:
* Risk Explorer: who should HR talk to first, and why?
* What-If Simulator: which levers move one employee's risk, and how far?
* Cost of Attrition: what does attrition cost, and does an outreach program pay?

Scores are a RANKING, not probabilities (class weighting inflates them), so the
app speaks in percentiles ("top 20%") and the cost model uses the real salaries
of real leavers instead of multiplying salaries by scores.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd
import psycopg

from retainiq.analysis_data import frame_from_csv, frame_from_warehouse
from retainiq.fairness import sensitive_groups
from retainiq.config import ROOT, database_url, psycopg_dsn
from retainiq.model import FEATURES, build, candidate
from retainiq.stats import TARGET

REPORTS = ROOT / "reports"

EMPLOYEE_RISK_COLUMNS = [
    "employee_number", "department", "job_role", "job_level", "over_time", "business_travel",
    "monthly_income", "years_at_company", "years_since_last_promotion", "job_satisfaction",
    "environment_satisfaction", "work_life_balance", "attrition_flag", "risk_score",
    "risk_percentile", "risk_rank", "flagged_f2", "reason_1", "reason_2", "reason_3",
    "reason_uses_proxy",
]
NUMERIC = ["risk_score", "risk_percentile", "monthly_income"]

CAPACITY_RULES = {"Top 10%": 0.10, "Top 20%": 0.20, "Top 30%": 0.30}


# ---------- data ----------

def _tidy(df: pd.DataFrame) -> pd.DataFrame:
    df = df[EMPLOYEE_RISK_COLUMNS].copy()
    for c in NUMERIC:
        df[c] = df[c].astype(float)
    for c in ["flagged_f2", "reason_uses_proxy"]:
        df[c] = df[c].astype(bool)
    for c in ["reason_1", "reason_2", "reason_3"]:
        df[c] = df[c].astype(object).where(df[c].notna(), None)
    return df.sort_values(["risk_rank", "employee_number"]).reset_index(drop=True)


def employee_risk_from_warehouse(url: str) -> pd.DataFrame:
    with psycopg.connect(psycopg_dsn(url)) as conn, conn.cursor() as cur:
        cur.execute("SELECT * FROM retainiq.vw_employee_risk")
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    return _tidy(df)


def employee_risk_from_csv(scores_path=REPORTS / "risk_scores.csv") -> pd.DataFrame:
    """Same frame as vw_employee_risk, built from the CSVs. Used when no database
    is available (e.g. a hosted demo); a test checks the two are identical."""
    scores = pd.read_csv(scores_path).rename(columns={"flagged": "flagged_f2"})
    scores = scores.drop(columns=["attrition_flag"])
    df = frame_from_csv().merge(scores, on="employee_number", validate="one_to_one")
    n = len(df)
    # SQL RANK() / PERCENT_RANK(): ties share the lowest rank.
    df["risk_rank"] = df["risk_score"].rank(method="min", ascending=False).astype(int)
    df["risk_percentile"] = (100 * (df["risk_score"].rank(method="min") - 1) / (n - 1)).round(1)
    return _tidy(df)


def load_frames(url: str | None = None) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """(employee risk list, analysis frame, source label). The warehouse when it
    is configured and reachable, otherwise the CSVs (identical frames)."""
    url = url if url is not None else database_url()
    if url:
        try:
            return employee_risk_from_warehouse(url), frame_from_warehouse(url), "PostgreSQL warehouse"
        except Exception:  # noqa: BLE001 - any connection problem falls back to the CSVs
            pass
    return employee_risk_from_csv(), frame_from_csv(), "CSV files (no database connection)"


def flag_top(df: pd.DataFrame, share: float) -> pd.Series:
    """Employees in the top `share` of risk scores."""
    return df["risk_percentile"] >= 100 * (1 - share)


def recall_by_group(risk: pd.DataFrame, frame: pd.DataFrame, share: float, attribute: str) -> pd.Series:
    """Share of real leavers in each group that the top-`share` list reaches.
    Aggregate only: the list itself never carries sensitive attributes."""
    merged = risk[["employee_number", "risk_percentile", "attrition_flag"]].merge(
        frame, on=["employee_number", "attrition_flag"], validate="one_to_one")
    groups = sensitive_groups(merged)[attribute]
    leavers = merged["attrition_flag"] == 1
    return flag_top(merged, share)[leavers].groupby(groups[leavers]).mean()


def fairness_table() -> pd.DataFrame:
    return pd.read_csv(REPORTS / "fairness_audit.csv")


def capacity_table() -> pd.DataFrame:
    return pd.read_csv(REPORTS / "capacity.csv")


# ---------- what-if ----------

@dataclass(frozen=True)
class Lever:
    column: str
    label: str
    kind: str              # "choice", "scale" (1-4), "money", "years"
    options: tuple = ()


LEVERS = [
    Lever("over_time", "Works overtime", "choice", ("No", "Yes")),
    Lever("business_travel", "Business travel", "choice",
          ("Non-Travel", "Travel_Rarely", "Travel_Frequently")),
    Lever("job_satisfaction", "Job satisfaction (1-4)", "scale", (1, 2, 3, 4)),
    Lever("environment_satisfaction", "Environment satisfaction (1-4)", "scale", (1, 2, 3, 4)),
    Lever("work_life_balance", "Work-life balance (1-4)", "scale", (1, 2, 3, 4)),
    Lever("monthly_income", "Monthly income ($)", "money"),
    Lever("years_since_last_promotion", "Years since last promotion", "years"),
]
# Stock option level is a real HR lever but also a near-perfect proxy for
# marital status (Phase 3), so the simulator does not offer it.
assert all(lv.column in FEATURES for lv in LEVERS)


def fit_scoring_model(df: pd.DataFrame):
    """The Phase 3 recipe (class-weighted logistic regression) fitted on all
    employees: the model a live system would use for new what-if questions."""
    return build(candidate("logistic"), df[TARGET]).fit(df[FEATURES], df[TARGET])


def percentile_of(score: float, reference: np.ndarray) -> float:
    """Where a score sits in the company distribution, 0-100."""
    return float(100 * (np.asarray(reference) < score).mean())


def what_if(model, reference: np.ndarray, row: pd.Series, changes: dict) -> dict:
    """Score one employee as-is and with `changes` applied, plus the effect of
    each change on its own. Effects are not additive in percentile terms."""
    base = row[FEATURES].to_frame().T.infer_objects()
    new = base.copy()
    for col, value in changes.items():
        new[col] = value
    s0 = float(model.predict_proba(base)[:, 1][0])
    s1 = float(model.predict_proba(new)[:, 1][0])
    single = {}
    for col, value in changes.items():
        if base.iloc[0][col] == value:
            continue
        one = base.copy()
        one[col] = value
        s = float(model.predict_proba(one)[:, 1][0])
        single[col] = percentile_of(s, reference) - percentile_of(s0, reference)
    return {"baseline_score": s0, "new_score": s1,
            "baseline_percentile": percentile_of(s0, reference),
            "new_percentile": percentile_of(s1, reference),
            "single_change_effect": single}


# ---------- cost of attrition ----------

@dataclass(frozen=True)
class CostInputs:
    replacement_pct: float = 0.50       # cost to replace a leaver, as a share of annual salary
    outreach_share: float = 0.20        # share of employees HR talks to (top by risk)
    success_rate: float = 0.20          # share of reached leavers who stay because of it
    cost_per_conversation: float = 500  # manager time + follow-up, $ per flagged employee


def attrition_cost(df: pd.DataFrame, replacement_pct: float) -> dict:
    """Cost of the leavers in the data, valued at replacement_pct of annual salary.
    The dataset has no dates; this treats its 237 leavers as one year."""
    leavers = df[df["attrition_flag"] == 1]
    annual = leavers["monthly_income"] * 12 * replacement_pct
    by_dept = (leavers.assign(cost=annual).groupby("department")
               .agg(leavers=("cost", "size"), cost=("cost", "sum"))
               .sort_values("cost", ascending=False))
    return {"leavers": len(leavers), "total_cost": float(annual.sum()),
            "cost_per_leaver": float(annual.mean()), "by_department": by_dept}


def program_estimate(df: pd.DataFrame, inputs: CostInputs) -> dict:
    """Expected savings of talking to the top `outreach_share` by risk score.
    Uses out-of-fold scores, so 'leavers reached' is what the model would really
    have caught. success_rate is an assumption: this data cannot measure it."""
    flagged = flag_top(df, inputs.outreach_share)
    reached = df[flagged & (df["attrition_flag"] == 1)]
    reached_cost = float((reached["monthly_income"] * 12 * inputs.replacement_pct).sum())
    savings = reached_cost * inputs.success_rate
    program_cost = float(flagged.sum() * inputs.cost_per_conversation)
    return {
        "flagged": int(flagged.sum()),
        "leavers_reached": len(reached),
        "leavers_total": int(df["attrition_flag"].sum()),
        "expected_retained": len(reached) * inputs.success_rate,
        "savings": savings,
        "program_cost": program_cost,
        "net": savings - program_cost,
        "roi": (savings - program_cost) / program_cost if program_cost else np.nan,
        # The success rate at which the program exactly pays for itself.
        "break_even_success_rate": program_cost / reached_cost if reached_cost else np.nan,
    }
