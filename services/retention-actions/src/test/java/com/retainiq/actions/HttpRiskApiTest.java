package com.retainiq.actions;

import static org.assertj.core.api.Assertions.assertThat;
import static org.assertj.core.api.Assertions.assertThatThrownBy;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.method;
import static org.springframework.test.web.client.match.MockRestRequestMatchers.requestTo;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withServerError;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withStatus;
import static org.springframework.test.web.client.response.MockRestResponseCreators.withSuccess;

import java.util.Map;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.test.web.client.MockRestServiceServer;
import org.springframework.web.client.RestClient;

class HttpRiskApiTest {

    private MockRestServiceServer server;
    private HttpRiskApi api;

    @BeforeEach
    void setUp() {
        RestClient.Builder builder = RestClient.builder().baseUrl("http://api");
        server = MockRestServiceServer.bindTo(builder).build();
        api = new HttpRiskApi(builder.build());
    }

    @Test
    void parsesThePredictionResponse() {
        server.expect(requestTo("http://api/predict")).andExpect(method(HttpMethod.POST))
                .andRespond(withSuccess("""
                        {"risk_percentile": 96.5, "in_top_20_pct": true, "risk_score": 0.91,
                         "reasons": [{"feature": "over_time", "label": "Works overtime", "value": "Yes",
                                      "contribution": 0.8}],
                         "reason_uses_proxy": false, "warnings": [], "model_version": "logistic_regression_v1"}
                        """, MediaType.APPLICATION_JSON));
        Prediction p = api.predict(Map.of("over_time", "Yes"));
        assertThat(p.riskPercentile()).isEqualTo(96.5);
        assertThat(p.inTop20Pct()).isTrue();
        assertThat(p.reasons()).singleElement().satisfies(r -> assertThat(r.feature()).isEqualTo("over_time"));
        server.verify();
    }

    @Test
    void validationErrorBecomesInvalidProfile() {
        server.expect(requestTo("http://api/predict"))
                .andRespond(withStatus(HttpStatus.UNPROCESSABLE_CONTENT).contentType(MediaType.APPLICATION_JSON)
                        .body("{\"detail\": [{\"loc\": [\"body\", \"age\"], \"msg\": \"Extra inputs are not permitted\"}]}"));
        assertThatThrownBy(() -> api.predict(Map.of("age", 30)))
                .isInstanceOf(InvalidProfileException.class).hasMessageContaining("age");
    }

    @Test
    void serverErrorBecomesUnavailable() {
        server.expect(requestTo("http://api/predict")).andRespond(withServerError());
        assertThatThrownBy(() -> api.predict(Map.of())).isInstanceOf(RiskApiUnavailableException.class);
    }
}
