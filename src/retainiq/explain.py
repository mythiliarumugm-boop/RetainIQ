"""SHAP explanations: why the model rates one employee as high risk.

SHAP splits each prediction into one contribution per feature that adds up to
the model's output (log-odds here). One-hot columns are summed back to their
source feature, so "Job role" is one reason, not nine.

A SHAP value explains the *model*, not the employee: "overtime raises this
person's score" is not "overtime will make this person leave". Reasons are
conversation starters for a manager, not diagnoses.
"""

import numpy as np
import pandas as pd

from retainiq.model import CATEGORICAL, PROXIES

LABELS = {
    "business_travel": "Business travel",
    "department": "Department",
    "education_field": "Education field",
    "job_role": "Job role",
    "over_time": "Works overtime",
    "distance_from_home": "Distance from home (miles)",
    "education": "Education level (1-5)",
    "environment_satisfaction": "Environment satisfaction (1-4)",
    "job_involvement": "Job involvement (1-4)",
    "job_level": "Job level (1-5)",
    "job_satisfaction": "Job satisfaction (1-4)",
    "monthly_income": "Monthly income",
    "num_companies_worked": "Previous employers",
    "percent_salary_hike": "Last salary increase (%)",
    "performance_rating": "Performance rating",
    "relationship_satisfaction": "Relationship satisfaction (1-4)",
    "stock_option_level": "Stock option level (0-3)",
    "total_working_years": "Total working years",
    "training_times_last_year": "Trainings last year",
    "work_life_balance": "Work-life balance (1-4)",
    "years_at_company": "Years at company",
    "years_in_current_role": "Years in current role",
    "years_since_last_promotion": "Years since last promotion",
    "years_with_curr_manager": "Years with current manager",
}


def source_feature(encoded_name: str, features) -> str:
    """'job_role_Sales Representative' -> 'job_role'; numeric names map to themselves."""
    if encoded_name in features:
        return encoded_name
    for c in CATEGORICAL:
        if encoded_name.startswith(c + "_"):
            return c
    raise KeyError(encoded_name)


def shap_by_feature(pipeline, X_background: pd.DataFrame, X_explain: pd.DataFrame) -> pd.DataFrame:
    """Per-employee SHAP values (log-odds) per original feature.
    Rows match X_explain; columns are the pipeline's input features."""
    import shap  # heavy; imported only where needed (the API uses retainiq.scoring instead)

    prep, model = pipeline.named_steps["prep"], pipeline.named_steps["model"]
    bg = prep.transform(X_background)
    ex = prep.transform(X_explain)
    if hasattr(model, "coef_"):
        # Use the full training fold as background, not SHAP's default 100-row sample.
        explainer = shap.LinearExplainer(model, shap.maskers.Independent(bg, max_samples=len(bg)))
    else:
        explainer = shap.TreeExplainer(model, bg, model_output="raw")
    values = np.asarray(explainer.shap_values(ex))
    if values.ndim == 3:   # some explainers return one slice per class
        values = values[..., 1]
    encoded = pd.DataFrame(values, columns=prep.get_feature_names_out(), index=X_explain.index)
    features = list(X_explain.columns)
    groups = [source_feature(c, features) for c in encoded.columns]
    return encoded.T.groupby(groups).sum().T[features]


def format_value(feature: str, value) -> str:
    if feature == "monthly_income":
        return f"${value:,.0f}"
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    return str(value)


def top_reasons(contrib: pd.DataFrame, X: pd.DataFrame, k: int = 3) -> pd.DataFrame:
    """The k features pushing each employee's risk UP the most.
    Only positive contributions count: a reason to worry, not a reason to relax.
    An employee with fewer than k positive contributions gets fewer reasons."""
    rows = []
    for idx, row in contrib.iterrows():
        pushing_up = row[row > 0].sort_values(ascending=False).head(k)
        out = {}
        for i, (feat, val) in enumerate(pushing_up.items(), start=1):
            out[f"reason_{i}"] = f"{LABELS[feat]}: {format_value(feat, X.at[idx, feat])}"
            out[f"reason_{i}_feature"] = feat
            out[f"reason_{i}_shap"] = round(float(val), 4)
        out["reason_uses_proxy"] = any(f in PROXIES for f in pushing_up.index)
        rows.append(out)
    return pd.DataFrame(rows, index=contrib.index)


def global_importance(contrib: pd.DataFrame) -> pd.Series:
    """Mean |SHAP| per feature: how much each feature moves predictions on average."""
    return contrib.abs().mean().sort_values(ascending=False)
