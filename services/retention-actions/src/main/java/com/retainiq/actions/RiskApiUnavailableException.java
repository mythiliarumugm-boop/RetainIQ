package com.retainiq.actions;

/** The prediction API could not be reached or failed. */
public class RiskApiUnavailableException extends RuntimeException {

    public RiskApiUnavailableException(String message) {
        super(message);
    }
}
