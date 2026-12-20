"""Phase 2: statistical methods (checked against known answers) and driver findings."""

import numpy as np
import pandas as pd
import pytest

from retainiq.analysis_data import frame_from_csv
from retainiq.stats import (
    DRIVERS,
    SENSITIVE,
    Driver,
    cohens_d,
    cramers_v,
    effect_magnitude,
    holm_adjust,
    run_driver_tests,
    sensitive_attribute_summary,
)


@pytest.fixture(scope="module")
def frame():
    return frame_from_csv()


@pytest.fixture(scope="module")
def results(frame):
    return run_driver_tests(frame).set_index("driver")


# ---------- methods against known answers ----------

def test_holm_matches_hand_calculation():
    # sorted: 0.005*4=0.02, 0.01*3=0.03, 0.03*2=0.06, 0.04*1=0.04 -> max(0.06, 0.04)=0.06
    adjusted = holm_adjust([0.01, 0.04, 0.03, 0.005])
    np.testing.assert_allclose(adjusted, [0.03, 0.06, 0.06, 0.02])


def test_holm_is_capped_at_one_and_never_below_raw():
    raw = np.array([0.2, 0.5, 0.9, 0.04])
    adjusted = holm_adjust(raw)
    assert (adjusted <= 1).all() and (adjusted >= raw).all()


def test_cramers_v_perfect_association_is_one():
    assert cramers_v(np.array([[50, 0], [0, 50]])) == pytest.approx(1.0)


def test_cramers_v_independence_is_zero():
    assert cramers_v(np.array([[25, 25], [25, 25]])) == pytest.approx(0.0)


def test_cohens_d_known_value():
    a, b = np.array([1, 2, 3, 4, 5]), np.array([2, 3, 4, 5, 6])
    assert cohens_d(a, b) == pytest.approx(-1 / np.std([1, 2, 3, 4, 5], ddof=1))


@pytest.mark.parametrize(
    "value, measure, label",
    [(0.05, "cramers_v", "negligible"), (0.25, "cramers_v", "small"),
     (0.35, "cramers_v", "medium"), (-0.9, "cohens_d", "large"), (0.1, "cohens_d", "negligible")],
)
def test_effect_magnitude_labels(value, measure, label):
    assert effect_magnitude(value, measure) == label


# ---------- guard rails ----------

def test_sensitive_attributes_are_never_drivers():
    assert not {d.column for d in DRIVERS} & set(SENSITIVE)


def test_run_driver_tests_refuses_sensitive_attribute(frame):
    with pytest.raises(ValueError, match="sensitive"):
        run_driver_tests(frame, [Driver("gender", "categorical", "Gender", "n/a")])


def test_rate_columns_excluded_from_analysis_frame(frame):
    assert not {"daily_rate", "hourly_rate", "monthly_rate"} & set(frame.columns)


def test_chi_squared_expected_counts_at_least_five(results):
    cat = results[results["test"] == "chi-squared"]
    assert cat["assumption_ok"].all()


def test_peer_pay_flag_missing_only_for_tiny_peer_groups(frame):
    sizes = frame.groupby(["job_role", "job_level"])["monthly_income"].transform("size")
    assert frame["below_peer_median_pay"].isna().equals(sizes < 5)


# ---------- findings ----------

def test_holm_never_lowers_a_p_value(results):
    assert (results["p_holm"] >= results["p_value"]).all()


def test_target_at_least_six_significant_drivers(results):
    assert results["significant"].sum() >= 6


def test_overtime_is_strongest_driver(results):
    assert results["association"].idxmax() == "over_time"
    assert results.loc["over_time", "significant"]


def test_peer_pay_gap_does_not_survive_correction(results):
    """The multiple-testing lesson: raw p < 0.05, adjusted p > 0.05."""
    row = results.loc["below_peer_median_pay"]
    assert row["p_value"] < 0.05 and not row["significant"]


def test_salary_hike_is_not_a_driver(results):
    assert not results.loc["percent_salary_hike", "significant"]


def test_every_effect_is_below_medium(results):
    assert (results["magnitude"].isin(["negligible", "small"])).all()


def test_sensitive_summary_covers_everyone(frame):
    s = sensitive_attribute_summary(frame)
    assert set(s["attribute"]) == {"age_band", "gender", "marital_status"}
    assert (s.groupby("attribute")["headcount"].sum() == 1470).all()


def test_driver_chart_is_written(results, tmp_path):
    from retainiq.drivers import plot_driver_strength
    out = tmp_path / "chart.png"
    plot_driver_strength(results.reset_index(), out)
    assert out.stat().st_size > 10_000


@pytest.mark.db
def test_warehouse_frame_matches_csv_frame(db):
    from retainiq.analysis_data import frame_from_warehouse
    wh, csv = frame_from_warehouse(), frame_from_csv()
    pd.testing.assert_frame_equal(wh[csv.columns], csv, check_dtype=False)
