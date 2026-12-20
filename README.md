# RetainIQ

Employee attrition analytics on the IBM HR Analytics dataset (1,470 employees, 35 attributes):
a PostgreSQL star schema, statistical driver testing, explainable risk models and an HR-facing app.

> **Status:** Phase 1 of 6 (data foundation) complete.

## Data

`data/raw/WA_Fn-UseC_-HR-Employee-Attrition.csv` is IBM's **fictional** HR dataset, created by IBM data
scientists for teaching. Findings show what the method produces; they are not facts about a real
company. Baseline: **237 of 1,470 employees left (16.1%)**.

Data quirks found during profiling, and how they are handled:

| Finding | Consequence |
|---|---|
| `EmployeeCount`, `Over18`, `StandardHours` are constant | Dropped by the loader, which first checks they are still constant |
| `DailyRate` / `HourlyRate` / `MonthlyRate` have \|r\| < 0.04 with `MonthlyIncome` | Not a pay measure; salary analysis uses `MonthlyIncome` only |
| `PerformanceRating` is only ever 3 or 4 | Cannot support "we lose low/high performers" claims |
| `Age` and `TotalWorkingYears` correlate at r = 0.68 | Dropping `age` from a model does not remove age information (see fairness audit, Phase 3) |
| Job role "Manager" exists in all 3 departments | `dim_job_role` is not nested under department |

## Star schema

Grain: **one row per employee** at the snapshot date (a periodic-snapshot fact; the data has no leave dates).

```
               dim_department (3)
                      |
dim_employee (1,470) — fact_attrition (1,470) — dim_job_role (9)
```

- `fact_attrition`: attrition flag plus job, pay, engagement and tenure measures
- `dim_employee`: demographics and background, including the sensitive attributes kept out of the model
- `dim_department`, `dim_job_role`

The load is ELT: the CSV is validated in Python, `COPY`'d into a staging table, then reshaped by SQL
(`sql/02_transform.sql`) in one transaction.

## Analytical views (`sql/03_views.sql`)

| View | Question | Technique |
|---|---|---|
| `vw_attrition_by_department` | Where is attrition concentrated? | CTE, `SUM() OVER ()` share of total |
| `vw_attrition_by_job_role` | Which roles are highest risk? | `RANK() OVER` |
| `vw_attrition_by_tenure_band` | When in the lifecycle do people leave? | Running `SUM() OVER (ORDER BY)` |
| `vw_attrition_by_salary_band` | Does pay level matter? | `NTILE(4)` income quartiles |
| `vw_attrition_by_overtime` | How much riskier is overtime? | Lift vs. company rate |
| `vw_attrition_by_satisfaction` | Which survey score is the best warning sign? | `UNION ALL` unpivot, `LAG()` |
| `vw_attrition_by_pay_vs_peers` | Are people underpaid *for their role and level* more likely to leave? | `PERCENT_RANK()` over a named `WINDOW` |
| `vw_executive_kpis` | One-row KPI feed for the dashboard | `FILTER` aggregates |

### Phase 1 findings (descriptive; significance is tested in Phase 2)

- **Overtime:** 30.5% attrition vs. 10.4% without (1.89x the company rate).
- **Early tenure:** 34.9% of employees with 0–1 years leave; this group is **31.6% of all leavers**.
- **Roles:** Sales Representatives lose 39.8%, Laboratory Technicians 23.9%.
- **Pay is mostly a seniority effect.** The lowest income quartile leaves at 29.3% vs. 10.4% for the
  highest. But compared with peers in the *same role and level*, the gap shrinks to roughly 18% vs. 14%.
  Raises across the board would therefore fix much less than the raw quartile chart suggests.
- **Work-life balance:** a score of 1 (n = 80) is linked to 31.3% attrition, but the group is small.

## Run it locally

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows; use bin/activate on macOS/Linux
pip install -r requirements.txt -e .
cp .env.example .env                                 # set DATABASE_URL
python -m retainiq.load                              # builds schema, loads data, creates views
pytest                                               # data + SQL tests
```

CI (GitHub Actions) runs the same load and tests against a PostgreSQL 17 service container.
There, database tests are required to run (`RETAINIQ_REQUIRE_DB=1`), so they can never be silently skipped.
