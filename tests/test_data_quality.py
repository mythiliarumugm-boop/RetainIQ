"""Checks on the raw CSV. These run without a database."""

import pandas as pd
import pytest

from retainiq.data import (
    CONSTANT_COLUMNS,
    EXPECTED_LEAVERS,
    DataValidationError,
    to_snake,
    validate,
)


def test_shape(raw_df):
    assert raw_df.shape == (1470, 35)


def test_bom_stripped_from_first_column(raw_df):
    assert raw_df.columns[0] == "Age"


def test_no_nulls(raw_df):
    assert not raw_df.isna().any().any()


def test_employee_number_is_unique(raw_df):
    assert raw_df["EmployeeNumber"].is_unique


def test_baseline_attrition_is_237_of_1470(raw_df):
    leavers = (raw_df["Attrition"] == "Yes").sum()
    assert leavers == EXPECTED_LEAVERS
    assert round(leavers / len(raw_df) * 100, 1) == 16.1


@pytest.mark.parametrize(
    "col",
    ["EnvironmentSatisfaction", "JobInvolvement", "JobSatisfaction",
     "RelationshipSatisfaction", "WorkLifeBalance"],
)
def test_survey_scales_are_1_to_4(raw_df, col):
    assert raw_df[col].between(1, 4).all()


def test_tenure_is_internally_consistent(raw_df):
    assert (raw_df["YearsInCurrentRole"] <= raw_df["YearsAtCompany"]).all()
    assert (raw_df["YearsSinceLastPromotion"] <= raw_df["YearsAtCompany"]).all()
    assert (raw_df["YearsAtCompany"] <= raw_df["TotalWorkingYears"]).all()


def test_monthly_income_positive(raw_df):
    assert (raw_df["MonthlyIncome"] > 0).all()


def test_rate_columns_are_not_a_pay_measure(raw_df):
    """Documents a known quirk: the *Rate columns don't track income, so the
    salary analysis must use MonthlyIncome. If this ever fails, the data changed."""
    corr = raw_df[["MonthlyIncome", "DailyRate", "HourlyRate", "MonthlyRate"]].corr()["MonthlyIncome"]
    assert corr.drop("MonthlyIncome").abs().max() < 0.1


def test_clean_drops_constant_columns_and_snake_cases(clean_df):
    assert clean_df.shape == (1470, 32)
    assert "years_at_company" in clean_df.columns
    assert "over_time" in clean_df.columns
    assert not set(map(to_snake, CONSTANT_COLUMNS)) & set(clean_df.columns)


def test_validate_rejects_duplicates(raw_df):
    bad = pd.concat([raw_df, raw_df.head(1)], ignore_index=True)
    with pytest.raises(DataValidationError):
        validate(bad)


def test_validate_rejects_nulls(raw_df):
    bad = raw_df.copy()
    bad.loc[0, "MonthlyIncome"] = None
    with pytest.raises(DataValidationError, match="null"):
        validate(bad)


def test_validate_rejects_non_constant_constant(raw_df):
    bad = raw_df.copy()
    bad.loc[0, "StandardHours"] = 40
    with pytest.raises(DataValidationError, match="StandardHours"):
        validate(bad)
