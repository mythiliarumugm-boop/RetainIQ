package com.retainiq.actions;

import java.util.Map;

/** Client for the RetainIQ prediction API. An interface so tests can swap in a fake. */
public interface RiskApi {

    /** Scores one employee profile (the 24 model features). */
    Prediction predict(Map<String, Object> profile);
}
