"""Phase 2 report: test candidate attrition drivers and write the results.

Run:  python -m retainiq.drivers

Writes reports/driver_tests.csv, reports/sensitive_attributes.csv and
reports/figures/driver_strength.png.
"""

import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from retainiq.analysis_data import frame_from_warehouse
from retainiq.config import ROOT
from retainiq.stats import run_driver_tests, sensitive_attribute_summary

REPORTS = ROOT / "reports"
FIGURES = REPORTS / "figures"

SIGNIFICANT = "#257de0"    # categorical slot 1 (blue)
NOT_SIGNIFICANT = "#c4c4c4"
TEXT = "#191919"
TEXT_MUTED = "#666666"
GRID = "#e6e6e6"


def plot_driver_strength(results, path):
    r = results.iloc[::-1]  # strongest at the top
    fig, ax = plt.subplots(figsize=(8, 5.6), dpi=150)
    colors = [SIGNIFICANT if s else NOT_SIGNIFICANT for s in r["significant"]]
    ax.barh(r["label"], r["association"], color=colors, height=0.55)

    for y, (val, sig) in enumerate(zip(r["association"], r["significant"])):
        note = f"{val:.2f}" if sig else f"{val:.2f}  not significant"
        ax.text(val + 0.004, y, note, va="center", fontsize=8.5,
                color=TEXT if sig else TEXT_MUTED)

    ax.set_xlim(0, max(r["association"]) * 1.35)
    ax.set_xlabel("Association with attrition (Cramér's V, or |r| converted from Cohen's d)",
                  color=TEXT_MUTED, fontsize=9)
    ax.tick_params(axis="y", colors=TEXT, labelsize=9, length=0)
    ax.tick_params(axis="x", colors=TEXT_MUTED, labelsize=8)
    ax.xaxis.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)

    n_sig = int(results["significant"].sum())
    fig.suptitle(f"{n_sig} of {len(results)} candidate drivers survive Holm-Bonferroni correction",
                 x=0.02, ha="left", fontsize=12, color=TEXT, fontweight="bold")
    fig.text(0.02, 0.905, "Blue = significant (adjusted p < 0.05). All effects are small: no single cause explains attrition.",
             fontsize=9, color=TEXT_MUTED)
    fig.text(0.02, 0.01, "IBM HR Analytics dataset (fictional), n = 1,470. Association does not establish causation.",
             fontsize=7.5, color=TEXT_MUTED)
    fig.tight_layout(rect=(0, 0.03, 1, 0.9))
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def main() -> int:
    FIGURES.mkdir(parents=True, exist_ok=True)
    df = frame_from_warehouse()
    results = run_driver_tests(df)
    results.to_csv(REPORTS / "driver_tests.csv", index=False, float_format="%.6g")
    sensitive_attribute_summary(df).to_csv(REPORTS / "sensitive_attributes.csv", index=False)
    plot_driver_strength(results, FIGURES / "driver_strength.png")

    cols = ["label", "test", "p_value", "p_holm", "effect_measure", "effect_size", "magnitude", "significant"]
    print(results[cols].to_string(index=False, float_format=lambda v: f"{v:.4g}"))
    print(f"\n{int(results['significant'].sum())} of {len(results)} drivers significant after Holm correction")
    return 0


if __name__ == "__main__":
    sys.exit(main())
