package com.retainiq.actions;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** The subset of the prediction API's /predict response this service needs. */
@JsonIgnoreProperties(ignoreUnknown = true)
public record Prediction(
        @JsonProperty("risk_percentile") double riskPercentile,
        @JsonProperty("in_top_20_pct") boolean inTop20Pct,
        List<Reason> reasons,
        @JsonProperty("reason_uses_proxy") boolean reasonUsesProxy,
        List<String> warnings,
        @JsonProperty("model_version") String modelVersion) {

    /** One SHAP reason: a feature that pushes the risk score up. */
    @JsonIgnoreProperties(ignoreUnknown = true)
    public record Reason(String feature, String label, String value, double contribution) {}
}
