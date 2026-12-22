"""RetainIQ prediction API.

Run:  uvicorn retainiq.api:app --reload        (docs at http://localhost:8000/docs)

Endpoints
* GET  /health                      liveness + data source
* GET  /model                       model card: version, metrics, known limitations
* POST /predict                     score one employee profile, with top 3 reasons
* GET  /employees/{employee_number} the published (out-of-fold) score of an existing employee

Design choices:
* Sensitive attributes cannot be sent: the request schema forbids unknown fields,
  so a request carrying age, gender or marital status is rejected (422), not
  silently ignored. A client that sends them has a bug worth surfacing.
* Inputs are validated against plausible ranges. Values outside the range seen
  in training are accepted but flagged in `warnings`: the model is extrapolating.
* The response gives a percentile against the current workforce, not a
  probability: class weighting makes raw scores overstate the chance of leaving.
"""

from contextlib import asynccontextmanager
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from retainiq.app_logic import load_frames
from retainiq.model import FEATURES, NUMERIC
from retainiq.scoring import MODEL_VERSION, Scorer

Scale4 = Field(ge=1, le=4)
Years = Field(ge=0, le=60)


class EmployeeProfile(BaseModel):
    """The 24 model features. Sensitive attributes are not accepted."""
    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {
        "business_travel": "Travel_Frequently", "department": "Sales", "education_field": "Marketing",
        "job_role": "Sales Representative", "over_time": "Yes", "distance_from_home": 12, "education": 3,
        "environment_satisfaction": 1, "job_involvement": 2, "job_level": 1, "job_satisfaction": 2,
        "monthly_income": 2400, "num_companies_worked": 3, "percent_salary_hike": 12, "performance_rating": 3,
        "relationship_satisfaction": 3, "stock_option_level": 0, "total_working_years": 3,
        "training_times_last_year": 2, "work_life_balance": 2, "years_at_company": 1,
        "years_in_current_role": 0, "years_since_last_promotion": 0, "years_with_curr_manager": 0}})

    business_travel: Literal["Non-Travel", "Travel_Rarely", "Travel_Frequently"]
    department: Literal["Human Resources", "Research & Development", "Sales"]
    education_field: Literal["Human Resources", "Life Sciences", "Marketing", "Medical", "Other", "Technical Degree"]
    job_role: Literal["Healthcare Representative", "Human Resources", "Laboratory Technician", "Manager",
                      "Manufacturing Director", "Research Director", "Research Scientist", "Sales Executive",
                      "Sales Representative"]
    over_time: Literal["Yes", "No"]
    distance_from_home: int = Field(ge=0, le=200)
    education: int = Field(ge=1, le=5)
    environment_satisfaction: int = Scale4
    job_involvement: int = Scale4
    job_level: int = Field(ge=1, le=5)
    job_satisfaction: int = Scale4
    monthly_income: int = Field(ge=0, le=100_000)
    num_companies_worked: int = Field(ge=0, le=30)
    percent_salary_hike: int = Field(ge=0, le=100)
    performance_rating: int = Scale4
    relationship_satisfaction: int = Scale4
    stock_option_level: int = Field(ge=0, le=3)
    total_working_years: int = Years
    training_times_last_year: int = Field(ge=0, le=50)
    work_life_balance: int = Scale4
    years_at_company: int = Years
    years_in_current_role: int = Years
    years_since_last_promotion: int = Years
    years_with_curr_manager: int = Years


class ReasonOut(BaseModel):
    feature: str
    label: str
    value: str
    contribution: float = Field(description="Log-odds this feature adds to the score (SHAP value).")


class Prediction(BaseModel):
    risk_percentile: float = Field(description="0-100: share of current employees with a lower score.")
    in_top_20_pct: bool = Field(description="Would be on the default outreach list (top 20%).")
    risk_score: float = Field(description="Raw model score. A ranking score, NOT a probability.")
    reasons: list[ReasonOut]
    reason_uses_proxy: bool = Field(description="A top reason stands in for a sensitive attribute.")
    warnings: list[str]
    model_version: str


class EmployeeRisk(BaseModel):
    employee_number: int
    department: str
    job_role: str
    risk_percentile: float
    risk_rank: int
    in_top_20_pct: bool
    reasons: list[str]
    reason_uses_proxy: bool


STATE: dict = {}


def load_state(url: str | None = None) -> None:
    risk, frame, source = load_frames(url)
    STATE.update(
        scorer=Scorer(frame),
        risk=risk.set_index("employee_number"),
        ranges={c: (frame[c].min(), frame[c].max()) for c in NUMERIC},
        source=source,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not STATE:
        load_state()
    yield


app = FastAPI(title="RetainIQ API", version=MODEL_VERSION, lifespan=lifespan,
              description="Employee attrition risk scores with SHAP reasons. IBM HR dataset (fictional).")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "data_source": STATE["source"], "model_version": MODEL_VERSION}


@app.get("/model")
def model_card() -> dict:
    return {
        "model_version": MODEL_VERSION,
        "model": "Logistic regression, class-weighted, fitted on all 1,470 employees",
        "features": FEATURES,
        "excluded_sensitive_attributes": ["age", "gender", "marital_status"],
        "holdout_roc_auc": 0.7998,
        "holdout_roc_auc_target": 0.80,
        "known_limitations": [
            "Holdout ROC-AUC 0.7998 misses the 0.80 target by 0.0002 (95% CI 0.721-0.871).",
            "Under-reaches older leavers: the top-20% list reaches 35% of leavers aged 50+ vs 71% of under-30s.",
            "stock_option_level and total_working_years are proxies for marital status and age.",
            "Scores rank risk; they are not probabilities. Associations, not causes.",
            "Trained on IBM's fictional HR dataset.",
        ],
        "use": "Prioritise retention conversations. Never the only route into retention programs.",
    }


@app.post("/predict", response_model=Prediction)
def predict(profile: EmployeeProfile) -> Prediction:
    row = profile.model_dump()
    warnings = [f"{c}={row[c]} is outside the training range {lo}-{hi}; the model is extrapolating."
                for c, (lo, hi) in STATE["ranges"].items() if not lo <= row[c] <= hi]
    s = STATE["scorer"].score(row)
    return Prediction(
        risk_percentile=round(s.risk_percentile, 1),
        in_top_20_pct=s.risk_percentile >= 80,
        risk_score=round(s.risk_score, 4),
        reasons=[ReasonOut(**r.__dict__) for r in s.reasons],
        reason_uses_proxy=s.reason_uses_proxy,
        warnings=warnings,
        model_version=MODEL_VERSION,
    )


@app.get("/employees/{employee_number}", response_model=EmployeeRisk)
def employee(employee_number: int) -> EmployeeRisk:
    risk: pd.DataFrame = STATE["risk"]
    if employee_number not in risk.index:
        raise HTTPException(404, f"employee {employee_number} not found")
    r = risk.loc[employee_number]
    return EmployeeRisk(
        employee_number=employee_number, department=r["department"], job_role=r["job_role"],
        risk_percentile=float(r["risk_percentile"]), risk_rank=int(r["risk_rank"]),
        in_top_20_pct=bool(r["risk_percentile"] >= 80),
        reasons=[x for x in (r["reason_1"], r["reason_2"], r["reason_3"]) if x],
        reason_uses_proxy=bool(r["reason_uses_proxy"]),
    )
