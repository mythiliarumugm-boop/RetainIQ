"""Score and explain one employee at a time: the engine behind the API.

The model is the Phase 3 recipe (class-weighted logistic regression) fitted on
all employees. For a linear model, SHAP values with an independent background
have a closed form: coefficient x (feature value - background mean), on the
model's standardised/one-hot inputs. Computing that directly is exact, fast
enough to run per request, and a test checks it equals shap.LinearExplainer.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from retainiq.app_logic import fit_scoring_model, percentile_of
from retainiq.explain import LABELS, format_value, source_feature
from retainiq.model import FEATURES, PROXIES

MODEL_VERSION = "logistic_regression_v1"


@dataclass(frozen=True)
class Reason:
    feature: str
    label: str
    value: str
    contribution: float     # log-odds pushed UP by this feature


@dataclass(frozen=True)
class Score:
    risk_score: float
    risk_percentile: float
    reasons: list[Reason]

    @property
    def reason_uses_proxy(self) -> bool:
        return any(r.feature in PROXIES for r in self.reasons)


class Scorer:
    def __init__(self, frame: pd.DataFrame):
        self.pipeline = fit_scoring_model(frame)
        prep = self.pipeline.named_steps["prep"]
        model = self.pipeline.named_steps["model"]
        X = frame[FEATURES]
        self.coef = model.coef_[0]
        self.background_mean = prep.transform(X).mean(axis=0)
        names = prep.get_feature_names_out()
        self.groups = np.array([source_feature(n, FEATURES) for n in names])
        self.reference = self.pipeline.predict_proba(X)[:, 1]

    def contributions(self, X: pd.DataFrame) -> pd.DataFrame:
        """SHAP values (log-odds) per original feature, one row per employee."""
        z = self.pipeline.named_steps["prep"].transform(X[FEATURES])
        encoded = pd.DataFrame((z - self.background_mean) * self.coef, index=X.index)
        return encoded.T.groupby(self.groups).sum().T[FEATURES]

    def score(self, row: dict, k: int = 3) -> Score:
        X = pd.DataFrame([row])[FEATURES]
        proba = float(self.pipeline.predict_proba(X)[:, 1][0])
        contrib = self.contributions(X).iloc[0]
        up = contrib[contrib > 0].sort_values(ascending=False).head(k)
        reasons = [Reason(f, LABELS[f], format_value(f, X.iloc[0][f]), round(float(v), 4))
                   for f, v in up.items()]
        return Score(proba, percentile_of(proba, self.reference), reasons)
