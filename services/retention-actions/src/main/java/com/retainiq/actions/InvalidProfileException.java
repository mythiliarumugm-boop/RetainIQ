package com.retainiq.actions;

/** The prediction API rejected the profile (HTTP 422); the body explains which field and why. */
public class InvalidProfileException extends RuntimeException {

    public InvalidProfileException(String detail) {
        super(detail);
    }
}
