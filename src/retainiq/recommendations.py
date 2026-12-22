"""Phase 6: three retention recommendations with estimated savings.

Run:  python -m retainiq.recommendations

Writes reports/recommendations.csv and site/data/summary.json (the data behind
the executive summary and the project site's calculator).

Method, applied the same way to every recommendation so they can be compared:
  savings = replacement cost of the group's leavers x share of them retained
* Replacement cost: 50% of annual salary (adjustable in the app and the site).
* Share retained: 20% in the headline, 10-30% as the range. This is an
  ASSUMPTION: the data cannot measure what a program achieves; a pilot can.
* The groups overlap (many overtime workers are also new), so savings are not
  additive. `combined` counts each leaver once.
* The 237 leavers are treated as one year of attrition (the data has no dates).
"""

import json
import sys
from dataclasses import dataclass

import pandas as pd

from retainiq.analysis_data import frame_from_csv
from retainiq.app_logic import CostInputs, capacity_table, employee_risk_from_csv, flag_top, program_estimate
from retainiq.config import ROOT
from retainiq.model import AUC_TARGET

REPLACEMENT_PCT = 0.50
RETAINED = {"low": 0.10, "mid": 0.20, "high": 0.30}
SITE_DATA = ROOT / "site" / "data"


@dataclass(frozen=True)
class Recommendation:
    key: str
    title: str
    action: str
    evidence: str
    caveat: str


RECOMMENDATIONS = [
    Recommendation(
        "overtime", "Rebalance overtime",
        "Cap sustained overtime and rebalance workload or staffing in the teams that rely on it most.",
        "Strongest driver (Cramér's V 0.25, adjusted p < 0.001); 30.5% attrition vs 10.4% without overtime, "
        "and the gap holds for new and long-tenured staff alike. Top SHAP feature.",
        "Observational data: run it as a pilot in a few teams with comparison teams.",
    ),
    Recommendation(
        "outreach", "Stay interviews for the top 20% by risk",
        "Each month, managers hold a stay interview with the 20% of employees the model ranks highest, "
        "using the top 3 reasons as conversation starters.",
        "Out-of-fold, this list reaches 61% of leavers and half of the people on it really left (precision 49%).",
        "The model under-reaches leavers aged 50+ (35% vs 71% for under-30s): the list must not be the "
        "only route into retention programs.",
    ),
    Recommendation(
        "early_tenure", "Strengthen the first two years",
        "Structured onboarding, a 90-day and 12-month check-in, and a buddy for every new hire.",
        "Employees with 0-2 years leave at 29.8% vs 12.0% after; years at company is a significant driver "
        "(Cohen's d -0.37, adjusted p < 0.001), and 0-1 year staff are 31.6% of all leavers.",
        "Early tenure overlaps with age; check the program reaches older new hires too.",
    ),
]


def leaver_cost(df: pd.DataFrame, mask: pd.Series) -> tuple[int, float]:
    leavers = df[mask & (df["attrition_flag"] == 1)]
    return len(leavers), float((leavers["monthly_income"] * 12 * REPLACEMENT_PCT).sum())


def build(risk: pd.DataFrame | None = None) -> tuple[pd.DataFrame, dict]:
    risk = risk if risk is not None else employee_risk_from_csv()
    df = risk[["employee_number", "attrition_flag", "monthly_income", "over_time", "years_at_company",
               "risk_percentile"]]
    groups = {
        "overtime": df["over_time"] == "Yes",
        "outreach": flag_top(df, 0.20),
        "early_tenure": df["years_at_company"] <= 2,
    }
    outreach = program_estimate(risk, CostInputs(REPLACEMENT_PCT, 0.20, RETAINED["mid"], 500))
    rows = []
    for rec in RECOMMENDATIONS:
        mask = groups[rec.key]
        n_leavers, cost = leaver_cost(df, mask)
        row = {
            "key": rec.key, "title": rec.title, "employees": int(mask.sum()), "leavers": n_leavers,
            "attrition_rate": float(df.loc[mask, "attrition_flag"].mean()),
            "leaver_replacement_cost": cost,
            **{f"savings_{k}": cost * v for k, v in RETAINED.items()},
            "leavers_retained_mid": n_leavers * RETAINED["mid"],
            "program_cost": outreach["program_cost"] if rec.key == "outreach" else None,
            "break_even_retained": outreach["break_even_success_rate"] if rec.key == "outreach" else None,
            "action": rec.action, "evidence": rec.evidence, "caveat": rec.caveat,
        }
        if row["program_cost"] is not None:
            row["net_mid"] = row["savings_mid"] - row["program_cost"]
        rows.append(row)
    table = pd.DataFrame(rows)

    union = groups["overtime"] | groups["outreach"] | groups["early_tenure"]
    n_union, cost_union = leaver_cost(df, union)
    combined = {"leavers": n_union, "leaver_replacement_cost": cost_union,
                **{f"savings_{k}": cost_union * v for k, v in RETAINED.items()}}
    return table, combined


def site_payload(table: pd.DataFrame, combined: dict, risk: pd.DataFrame) -> dict:
    """Everything the static site needs, so its JavaScript does no modelling."""
    leavers = risk[risk["attrition_flag"] == 1]
    # Annual salary of leavers reached when HR contacts the top X%, for the calculator.
    capacity = []
    for pct in range(5, 55, 5):
        flagged = flag_top(risk, pct / 100)
        reached = risk[flagged & (risk["attrition_flag"] == 1)]
        capacity.append({"pct": pct, "flagged": int(flagged.sum()), "leavers_reached": len(reached),
                         "reached_annual_salary": float((reached["monthly_income"] * 12).sum())})
    groups = {r["key"]: float(r["leaver_replacement_cost"] / REPLACEMENT_PCT) for r in table.to_dict("records")}
    return {
        "kpis": {"headcount": len(risk), "leavers": len(leavers),
                 "attrition_rate": len(leavers) / len(risk),
                 "leaver_annual_salary": float((leavers["monthly_income"] * 12).sum()),
                 "holdout_roc_auc": 0.7998, "auc_target": AUC_TARGET},
        "recommendations": json.loads(table.to_json(orient="records")),
        "combined": combined,
        "group_leaver_annual_salary": groups,
        "capacity": capacity,
        "capacity_audit": json.loads(capacity_table().to_json(orient="records")),
        "assumptions": {"replacement_pct": REPLACEMENT_PCT, "retained": RETAINED, "cost_per_conversation": 500},
    }


def main() -> int:
    risk = employee_risk_from_csv()
    table, combined = build(risk)
    table.to_csv(ROOT / "reports" / "recommendations.csv", index=False, float_format="%.2f")
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    (SITE_DATA / "summary.json").write_text(json.dumps(site_payload(table, combined, risk), indent=1),
                                            encoding="utf-8")
    cols = ["title", "employees", "leavers", "leaver_replacement_cost", "savings_low", "savings_mid", "savings_high"]
    print(table[cols].to_string(index=False, float_format=lambda v: f"{v:,.0f}"))
    print(f"\nCombined (each leaver once): {combined['leavers']} leavers, "
          f"savings ${combined['savings_low']:,.0f} - ${combined['savings_high']:,.0f} "
          f"(mid ${combined['savings_mid']:,.0f})")
    out = table.set_index("key").loc["outreach"]
    print(f"Outreach: program cost ${out['program_cost']:,.0f}, net ${out['net_mid']:,.0f} at 20%, "
          f"break-even {out['break_even_retained']:.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
