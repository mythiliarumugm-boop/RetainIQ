package com.retainiq.actions;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

class ActionsControllerTest {

    private static MockMvc mvc(RiskApi api) {
        return MockMvcBuilders.standaloneSetup(new ActionsController(api, new Playbook())).build();
    }

    private static final String BODY = "{\"over_time\": \"Yes\"}";

    @Test
    void returnsAnActionPlan() throws Exception {
        RiskApi api = profile -> new Prediction(93, true,
                List.of(new Prediction.Reason("over_time", "Works overtime", "Yes", 0.9)), false, List.of(), "v1");
        mvc(api).perform(post("/actions").contentType(MediaType.APPLICATION_JSON).content(BODY))
                .andExpect(status().isOk())
                .andExpect(jsonPath("$.priority").value("URGENT"))
                .andExpect(jsonPath("$.respond_within_days").value(7))
                .andExpect(jsonPath("$.actions[0].owner").value("Manager"))
                .andExpect(jsonPath("$.fairness_note").exists());
    }

    @Test
    void invalidProfileIs422() throws Exception {
        RiskApi api = profile -> {
            throw new InvalidProfileException("age: Extra inputs are not permitted");
        };
        mvc(api).perform(post("/actions").contentType(MediaType.APPLICATION_JSON).content(BODY))
                .andExpect(status().isUnprocessableContent())
                .andExpect(jsonPath("$.title").value("Invalid employee profile"));
    }

    @Test
    void apiDownIs503() throws Exception {
        RiskApi api = profile -> {
            throw new RiskApiUnavailableException("prediction API unreachable");
        };
        mvc(api).perform(post("/actions").contentType(MediaType.APPLICATION_JSON).content(BODY))
                .andExpect(status().isServiceUnavailable());
    }
}
