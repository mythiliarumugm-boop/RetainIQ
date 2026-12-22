package com.retainiq.actions;

import static org.assertj.core.api.Assertions.assertThat;

import com.retainiq.actions.ActionPlan.Priority;
import java.util.List;
import org.junit.jupiter.api.Test;

class PlaybookTest {

    private final Playbook playbook = new Playbook();

    private static Prediction prediction(double percentile, Prediction.Reason... reasons) {
        return new Prediction(percentile, percentile >= 80, List.of(reasons), false, List.of(), "v1");
    }

    private static Prediction.Reason reason(String feature, String label, String value) {
        return new Prediction.Reason(feature, label, value, 0.5);
    }

    @Test
    void priorityFollowsOutreachCapacity() {
        assertThat(Playbook.priority(95)).isEqualTo(Priority.URGENT);
        assertThat(Playbook.priority(90)).isEqualTo(Priority.URGENT);
        assertThat(Playbook.priority(85)).isEqualTo(Priority.HIGH);
        assertThat(Playbook.priority(80)).isEqualTo(Priority.HIGH);
        assertThat(Playbook.priority(79.9)).isEqualTo(Priority.MONITOR);
        assertThat(Playbook.respondWithinDays(Priority.URGENT)).isEqualTo(7);
        assertThat(Playbook.respondWithinDays(Priority.MONITOR)).isNull();
    }

    @Test
    void actionableReasonsBecomeActions() {
        ActionPlan plan = playbook.plan(prediction(97, reason("over_time", "Works overtime", "Yes"),
                reason("environment_satisfaction", "Environment satisfaction (1-4)", "1")));
        assertThat(plan.priority()).isEqualTo(Priority.URGENT);
        assertThat(plan.actions()).hasSize(2);
        assertThat(plan.actions().get(0).reason()).isEqualTo("Works overtime: Yes");
        assertThat(plan.actions().get(0).owner()).isEqualTo("Manager");
        assertThat(plan.skipped()).isEmpty();
    }

    @Test
    void proxyReasonsNeverTriggerAnAction() {
        ActionPlan plan = playbook.plan(prediction(92, reason("stock_option_level", "Stock option level (0-3)", "0"),
                reason("total_working_years", "Total working years", "2")));
        assertThat(plan.actions()).extracting(ActionPlan.Action::reason).containsExactly("High overall risk");
        assertThat(plan.skipped()).hasSize(2)
                .allSatisfy(s -> assertThat(s.why()).contains("Proxy for a sensitive attribute"));
    }

    @Test
    void reasonsHrCannotChangeAreSkippedNotPadded() {
        ActionPlan plan = playbook.plan(prediction(85, reason("education_field", "Education field", "Marketing")));
        assertThat(plan.skipped()).singleElement()
                .satisfies(s -> assertThat(s.why()).contains("Not something HR can change"));
        assertThat(plan.actions()).extracting(ActionPlan.Action::action)
                .containsExactly("Stay interview: ask what would make them stay.");
    }

    @Test
    void employeesBelowOutreachLineAreMonitoredNotContacted() {
        ActionPlan plan = playbook.plan(prediction(40, reason("over_time", "Works overtime", "Yes")));
        assertThat(plan.priority()).isEqualTo(Priority.MONITOR);
        assertThat(plan.actions()).isEmpty();
        assertThat(plan.respondWithinDays()).isNull();
    }

    @Test
    void everyPlanCarriesTheFairnessNoteAndWarnings() {
        Prediction p = new Prediction(88, true, List.of(), false, List.of("monthly_income extrapolated"), "v1");
        ActionPlan plan = playbook.plan(p);
        assertThat(plan.fairnessNote()).contains("never as the only route");
        assertThat(plan.warnings()).containsExactly("monthly_income extrapolated");
    }
}
