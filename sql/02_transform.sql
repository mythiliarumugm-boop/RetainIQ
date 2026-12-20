-- Staging -> star schema (ELT: the transform runs inside the database).
SET search_path TO retainiq;

INSERT INTO dim_department (department_name)
SELECT DISTINCT department FROM stg_hr_raw ORDER BY department;

INSERT INTO dim_job_role (job_role_name)
SELECT DISTINCT job_role FROM stg_hr_raw ORDER BY job_role;

INSERT INTO dim_employee (
    employee_number, age, gender, marital_status, education_level,
    education_field, distance_from_home, num_companies_worked, total_working_years
)
SELECT employee_number, age, gender, marital_status, education,
       education_field, distance_from_home, num_companies_worked, total_working_years
FROM stg_hr_raw
ORDER BY employee_number;

INSERT INTO fact_attrition (
    employee_key, department_key, job_role_key, attrition_flag,
    job_level, monthly_income, percent_salary_hike, stock_option_level,
    daily_rate, hourly_rate, monthly_rate, over_time, business_travel,
    environment_satisfaction, job_involvement, job_satisfaction,
    relationship_satisfaction, work_life_balance, performance_rating,
    training_times_last_year, years_at_company, years_in_current_role,
    years_since_last_promotion, years_with_curr_manager
)
SELECT e.employee_key,
       d.department_key,
       r.job_role_key,
       CASE s.attrition WHEN 'Yes' THEN 1 WHEN 'No' THEN 0 END,
       s.job_level, s.monthly_income, s.percent_salary_hike, s.stock_option_level,
       s.daily_rate, s.hourly_rate, s.monthly_rate,
       (s.over_time = 'Yes'),
       s.business_travel,
       s.environment_satisfaction, s.job_involvement, s.job_satisfaction,
       s.relationship_satisfaction, s.work_life_balance, s.performance_rating,
       s.training_times_last_year, s.years_at_company, s.years_in_current_role,
       s.years_since_last_promotion, s.years_with_curr_manager
FROM stg_hr_raw s
JOIN dim_employee   e ON e.employee_number = s.employee_number
JOIN dim_department d ON d.department_name = s.department
JOIN dim_job_role   r ON r.job_role_name   = s.job_role;
