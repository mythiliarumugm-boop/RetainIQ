package com.retainiq.actions;

import com.fasterxml.jackson.annotation.JsonProperty;
import java.util.List;

/** What HR should do about one employee, and why. */
public record ActionPlan(
        @JsonProperty("risk_percentile") double riskPercentile,
        Priority priority,
        @JsonProperty("respond_within_days") Integer respondWithinDays,
        List<Action> actions,
        List<Skipped> skipped,
        List<String> warnings,
        @JsonProperty("fairness_note") String fairnessNote,
        @JsonProperty("model_version") String modelVersion) {

    public enum Priority { URGENT, HIGH, MONITOR }

    /** A concrete step, tied to the reason that triggered it. */
    public record Action(String reason, String action, String owner) {}

    /** A reason deliberately not turned into an action, with the explanation. */
    public record Skipped(String reason, String why) {}
}
