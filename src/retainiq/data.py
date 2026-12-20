"""Read and validate the raw IBM HR CSV.

Validation happens before anything touches the database: a wrong file should
fail here with a clear message, not show up weeks later as a wrong KPI.
"""

import re

import pandas as pd

from retainiq.config import RAW_CSV

EXPECTED_ROWS = 1470
EXPECTED_COLUMNS = 35
EXPECTED_LEAVERS = 237

# Columns with a single value for every employee. They carry no information,
# so they are dropped, but only after checking that they are still constant.
CONSTANT_COLUMNS = {"EmployeeCount": 1, "Over18": "Y", "StandardHours": 80}


class DataValidationError(ValueError):
    pass


def to_snake(name: str) -> str:
    """'YearsAtCompany' -> 'years_at_company', 'OverTime' -> 'over_time'."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def read_raw(path=RAW_CSV) -> pd.DataFrame:
    # utf-8-sig strips the byte-order mark the IBM file starts with; without it
    # the first column is read as '﻿Age'.
    return pd.read_csv(path, encoding="utf-8-sig")


def validate(df: pd.DataFrame) -> None:
    problems = []
    if df.shape != (EXPECTED_ROWS, EXPECTED_COLUMNS):
        problems.append(f"expected {EXPECTED_ROWS}x{EXPECTED_COLUMNS}, got {df.shape[0]}x{df.shape[1]}")
    if df.isna().any().any():
        problems.append(f"null values in: {sorted(df.columns[df.isna().any()])}")
    if "EmployeeNumber" in df and df["EmployeeNumber"].duplicated().any():
        problems.append("duplicate EmployeeNumber values")
    if "Attrition" in df and not set(df["Attrition"]).issubset({"Yes", "No"}):
        problems.append(f"unexpected Attrition values: {set(df['Attrition']) - {'Yes', 'No'}}")
    for col, value in CONSTANT_COLUMNS.items():
        if col in df and not (df[col] == value).all():
            problems.append(f"{col} is no longer constant ({value!r}); review before dropping it")
    if problems:
        raise DataValidationError("; ".join(problems))


def load_clean(path=RAW_CSV) -> pd.DataFrame:
    """Validated data with snake_case columns and constant columns removed."""
    df = read_raw(path)
    validate(df)
    df = df.drop(columns=list(CONSTANT_COLUMNS))
    df.columns = [to_snake(c) for c in df.columns]
    return df
