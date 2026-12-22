package com.retainiq.actions;

import com.retainiq.actions.ActionPlan.Action;
import com.retainiq.actions.ActionPlan.Priority;
import com.retainiq.actions.ActionPlan.Skipped;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import org.springframework.stereotype.Component;

/**
 * Maps model reasons to retention actions.
 *
 * <p>Rules, and why:
 * <ul>
 *   <li>Priority follows the outreach capacity used in the app: the top 10% get a conversation within a
 *       week, the rest of the top 20% within two weeks, everyone else is monitored, not contacted.</li>
 *   <li>Proxy reasons (stock options for marital status, total working years for age) never trigger an
 *       individual action: acting on them would treat people differently by a sensitive attribute.</li>
 *   <li>Reasons HR cannot change for one person (education, department) are skipped, not padded with
 *       generic advice.</li>
 *   <li>A flagged employee always gets at least a stay interview, even if no reason is actionable.</li>
 * </ul>
 */
@Component
public class Playbook {

    static final double URGENT_PERCENTILE = 90;
    static final double OUTREACH_PERCENTILE = 80;

    static final Set<String> PROXIES = Set.of("stock_option_level", "total_working_years");

    static final String FAIRNESS_NOTE =
            "The model reaches fewer leavers aged 50+ than under 30. Use this plan to prioritise outreach, "
                    + "never as the only route into retention programs.";

    private static final Map<String, Action> ACTIONS = new LinkedHashMap<>();

    static {
        put("over_time", "Review workload and overtime with the manager; rebalance tasks or staffing.", "Manager");
        put("work_life_balance", "Discuss flexible hours or hybrid working.", "Manager");
        put("environment_satisfaction", "Ask about team and workplace environment in a stay interview.", "HR business partner");
        put("job_satisfaction", "Stay interview on role content, growth and what would make them stay.", "Manager");
        put("job_involvement", "Give ownership of a project or decision they care about.", "Manager");
        put("relationship_satisfaction", "Check team relationships; offer a mentor or buddy.", "HR business partner");
        put("business_travel", "Review travel load; rotate or reduce travel where possible.", "Manager");
        put("distance_from_home", "Offer remote or hybrid days to cut commuting.", "Manager");
        put("years_since_last_promotion", "Career conversation: promotion path and development plan.", "Manager");
        put("years_in_current_role", "Career conversation: next role, stretch assignment or rotation.", "Manager");
        put("job_level", "Career conversation: progression criteria and timeline.", "Manager");
        put("years_at_company", "Early-tenure check-in; confirm onboarding and expectations are on track.", "HR business partner");
        put("years_with_curr_manager", "Check the new manager relationship; schedule a skip-level 1:1.", "HR business partner");
        put("num_companies_worked", "Discuss career goals early; history suggests job moves are a familiar option.", "Manager");
        put("training_times_last_year", "Agree a training or development plan.", "Manager");
        put("monthly_income", "Benchmark pay against role-and-level peers before acting: peer pay gaps were not a "
                + "significant driver after correction.", "Compensation team");
        put("percent_salary_hike", "Review the last merit increase against peers in the same role and level.", "Compensation team");
        put("job_role", "Include in the role-level retention program for this job role.", "HR leadership");
    }

    private static void put(String feature, String action, String owner) {
        ACTIONS.put(feature, new Action(feature, action, owner));
    }

    public ActionPlan plan(Prediction p) {
        Priority priority = priority(p.riskPercentile());
        List<Action> actions = new ArrayList<>();
        List<Skipped> skipped = new ArrayList<>();
        boolean outreach = priority != Priority.MONITOR;

        for (Prediction.Reason r : p.reasons()) {
            if (PROXIES.contains(r.feature())) {
                skipped.add(new Skipped(r.label() + ": " + r.value(),
                        "Proxy for a sensitive attribute; not used for individual action."));
            } else if (!ACTIONS.containsKey(r.feature())) {
                skipped.add(new Skipped(r.label() + ": " + r.value(),
                        "Not something HR can change for one person."));
            } else if (outreach) {
                Action a = ACTIONS.get(r.feature());
                actions.add(new Action(r.label() + ": " + r.value(), a.action(), a.owner()));
            }
        }
        if (outreach && actions.isEmpty()) {
            actions.add(new Action("High overall risk", "Stay interview: ask what would make them stay.", "Manager"));
        }
        return new ActionPlan(p.riskPercentile(), priority, respondWithinDays(priority), List.copyOf(actions),
                List.copyOf(skipped), p.warnings() == null ? List.of() : p.warnings(), FAIRNESS_NOTE, p.modelVersion());
    }

    static Priority priority(double percentile) {
        if (percentile >= URGENT_PERCENTILE) {
            return Priority.URGENT;
        }
        return percentile >= OUTREACH_PERCENTILE ? Priority.HIGH : Priority.MONITOR;
    }

    static Integer respondWithinDays(Priority priority) {
        return switch (priority) {
            case URGENT -> 7;
            case HIGH -> 14;
            case MONITOR -> null;
        };
    }
}
