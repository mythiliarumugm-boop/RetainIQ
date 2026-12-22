package com.retainiq.actions;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/** Turns an attrition risk score and its reasons into a prioritised HR action plan. */
@SpringBootApplication
public class RetentionActionsApplication {

    public static void main(String[] args) {
        SpringApplication.run(RetentionActionsApplication.class, args);
    }
}
