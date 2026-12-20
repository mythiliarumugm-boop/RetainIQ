-- RetainIQ star schema
-- Grain of the fact table: one row per employee, as of the dataset snapshot.
-- The IBM HR dataset is a single point-in-time extract, so this is a
-- periodic-snapshot fact, not an event fact (we do not know *when* people left).

DROP SCHEMA IF EXISTS retainiq CASCADE;
CREATE SCHEMA retainiq;
SET search_path TO retainiq;

-- Staging: the raw CSV, renamed to snake_case, loaded as-is.
-- Constant columns (EmployeeCount, Over18, StandardHours) are dropped by the
-- loader after it checks that they really are constant.
CREATE TABLE stg_hr_raw (
    age                         SMALLINT,
    attrition                   TEXT,
    business_travel             TEXT,
    daily_rate                  INTEGER,
    department                  TEXT,
    distance_from_home          SMALLINT,
    education                   SMALLINT,
    education_field             TEXT,
    employee_number             INTEGER,
    environment_satisfaction    SMALLINT,
    gender                      TEXT,
    hourly_rate                 SMALLINT,
    job_involvement             SMALLINT,
    job_level                   SMALLINT,
    job_role                    TEXT,
    job_satisfaction            SMALLINT,
    marital_status              TEXT,
    monthly_income              INTEGER,
    monthly_rate                INTEGER,
    num_companies_worked        SMALLINT,
    over_time                   TEXT,
    percent_salary_hike         SMALLINT,
    performance_rating          SMALLINT,
    relationship_satisfaction   SMALLINT,
    stock_option_level          SMALLINT,
    total_working_years         SMALLINT,
    training_times_last_year    SMALLINT,
    work_life_balance           SMALLINT,
    years_at_company            SMALLINT,
    years_in_current_role       SMALLINT,
    years_since_last_promotion  SMALLINT,
    years_with_curr_manager     SMALLINT
);

-- Dimension: department (3 rows)
CREATE TABLE dim_department (
    department_key   SMALLSERIAL PRIMARY KEY,
    department_name  TEXT NOT NULL UNIQUE
);

-- Dimension: job role (9 rows).
-- Deliberately NOT linked to department: "Manager" exists in all three
-- departments, so role -> department is not a hierarchy. Forcing one would
-- silently misattribute managers.
CREATE TABLE dim_job_role (
    job_role_key   SMALLSERIAL PRIMARY KEY,
    job_role_name  TEXT NOT NULL UNIQUE
);

-- Dimension: employee. Holds who the person is (demographics, background).
-- Sensitive attributes (age, gender, marital_status) live here, separated from
-- the job/pay facts, which makes it easy to keep them out of the model later
-- while still using them for the fairness audit.
CREATE TABLE dim_employee (
    employee_key          SERIAL PRIMARY KEY,
    employee_number       INTEGER NOT NULL UNIQUE,      -- natural key from HRIS
    age                   SMALLINT NOT NULL CHECK (age BETWEEN 18 AND 70),
    gender                TEXT NOT NULL CHECK (gender IN ('Female', 'Male')),
    marital_status        TEXT NOT NULL CHECK (marital_status IN ('Single', 'Married', 'Divorced')),
    education_level       SMALLINT NOT NULL CHECK (education_level BETWEEN 1 AND 5),
    education_field       TEXT NOT NULL,
    distance_from_home    SMALLINT NOT NULL CHECK (distance_from_home >= 0),
    num_companies_worked  SMALLINT NOT NULL CHECK (num_companies_worked >= 0),
    total_working_years   SMALLINT NOT NULL CHECK (total_working_years >= 0)
);

-- Fact: one row per employee with the outcome and the job/pay/engagement measures.
CREATE TABLE fact_attrition (
    employee_key                INTEGER  PRIMARY KEY REFERENCES dim_employee (employee_key),
    department_key              SMALLINT NOT NULL REFERENCES dim_department (department_key),
    job_role_key                SMALLINT NOT NULL REFERENCES dim_job_role (job_role_key),

    attrition_flag              SMALLINT NOT NULL CHECK (attrition_flag IN (0, 1)),  -- 1 = left

    -- job & pay
    job_level                   SMALLINT NOT NULL CHECK (job_level BETWEEN 1 AND 5),
    monthly_income              INTEGER  NOT NULL CHECK (monthly_income > 0),
    percent_salary_hike         SMALLINT NOT NULL,
    stock_option_level          SMALLINT NOT NULL CHECK (stock_option_level BETWEEN 0 AND 3),
    daily_rate                  INTEGER  NOT NULL,
    hourly_rate                 SMALLINT NOT NULL,
    monthly_rate                INTEGER  NOT NULL,
    over_time                   BOOLEAN  NOT NULL,
    business_travel             TEXT     NOT NULL CHECK (business_travel IN ('Non-Travel', 'Travel_Rarely', 'Travel_Frequently')),

    -- engagement (1 = low ... 4 = very high)
    environment_satisfaction    SMALLINT NOT NULL CHECK (environment_satisfaction BETWEEN 1 AND 4),
    job_involvement             SMALLINT NOT NULL CHECK (job_involvement BETWEEN 1 AND 4),
    job_satisfaction            SMALLINT NOT NULL CHECK (job_satisfaction BETWEEN 1 AND 4),
    relationship_satisfaction   SMALLINT NOT NULL CHECK (relationship_satisfaction BETWEEN 1 AND 4),
    work_life_balance           SMALLINT NOT NULL CHECK (work_life_balance BETWEEN 1 AND 4),
    performance_rating          SMALLINT NOT NULL CHECK (performance_rating BETWEEN 1 AND 4),
    training_times_last_year    SMALLINT NOT NULL CHECK (training_times_last_year >= 0),

    -- tenure
    years_at_company            SMALLINT NOT NULL CHECK (years_at_company >= 0),
    years_in_current_role       SMALLINT NOT NULL CHECK (years_in_current_role >= 0),
    years_since_last_promotion  SMALLINT NOT NULL CHECK (years_since_last_promotion >= 0),
    years_with_curr_manager     SMALLINT NOT NULL CHECK (years_with_curr_manager >= 0)
);

CREATE INDEX ix_fact_department ON fact_attrition (department_key);
CREATE INDEX ix_fact_job_role   ON fact_attrition (job_role_key);
