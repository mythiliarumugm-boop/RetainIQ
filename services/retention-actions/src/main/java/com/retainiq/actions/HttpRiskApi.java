package com.retainiq.actions;

import java.nio.charset.StandardCharsets;
import java.util.Map;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClient;

/** Calls POST /predict on the Python API. Validation stays there: one schema, one source of truth. */
@Component
public class HttpRiskApi implements RiskApi {

    private final RestClient client;

    public HttpRiskApi(RestClient riskApiRestClient) {
        this.client = riskApiRestClient;
    }

    @Override
    public Prediction predict(Map<String, Object> profile) {
        try {
            return client.post()
                    .uri("/predict")
                    .contentType(MediaType.APPLICATION_JSON)
                    .body(profile)
                    .retrieve()
                    .onStatus(s -> s.value() == HttpStatus.UNPROCESSABLE_CONTENT.value(), (req, res) -> {
                        throw new InvalidProfileException(
                                new String(res.getBody().readAllBytes(), StandardCharsets.UTF_8));
                    })
                    .onStatus(s -> s.is5xxServerError(), (req, res) -> {
                        throw new RiskApiUnavailableException("prediction API returned " + res.getStatusCode());
                    })
                    .body(Prediction.class);
        } catch (ResourceAccessException e) {
            throw new RiskApiUnavailableException("prediction API unreachable: " + e.getMessage());
        }
    }
}
