package com.retainiq.actions;

import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.ProblemDetail;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class ActionsController {

    private final RiskApi riskApi;
    private final Playbook playbook;

    public ActionsController(RiskApi riskApi, Playbook playbook) {
        this.riskApi = riskApi;
        this.playbook = playbook;
    }

    /** Scores the profile with the prediction API and returns the retention action plan. */
    @PostMapping("/actions")
    public ActionPlan actions(@RequestBody Map<String, Object> profile) {
        return playbook.plan(riskApi.predict(profile));
    }

    @ExceptionHandler(InvalidProfileException.class)
    ProblemDetail invalid(InvalidProfileException e) {
        ProblemDetail pd = ProblemDetail.forStatusAndDetail(HttpStatus.UNPROCESSABLE_CONTENT, e.getMessage());
        pd.setTitle("Invalid employee profile");
        return pd;
    }

    @ExceptionHandler(RiskApiUnavailableException.class)
    ProblemDetail unavailable(RiskApiUnavailableException e) {
        ProblemDetail pd = ProblemDetail.forStatusAndDetail(HttpStatus.SERVICE_UNAVAILABLE, e.getMessage());
        pd.setTitle("Prediction API unavailable");
        return pd;
    }
}
