# RetainIQ

Employee attrition analytics on the IBM HR Analytics dataset (1,470 employees, 35 attributes):
a PostgreSQL star schema, statistical driver testing, explainable risk models and an HR-facing app.

> **Status:** Phases 1–2 of 6 complete (data foundation, statistical driver analysis).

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

## Phase 2: which drivers are statistically real? (`python -m retainiq.drivers`)

13 candidate drivers were tested against attrition, reading from the warehouse.

**Method**
- **Categorical and 1–4 survey scales:** chi-squared test of independence, with Cramér's V as the effect size. Survey scores are ordinal, so they are not averaged.
- **Numeric measures:** Welch's t-test, with Cohen's d as the effect size and Mann-Whitney U as a check that doesn't assume normality (income and tenure are skewed).
- **Multiple testing:** all 13 p-values are adjusted with **Holm-Bonferroni**. At 0.05 per test, 13 tests have a ~49% chance of at least one false positive; Holm keeps that at 5%.
- **Sensitive attributes:** age, gender and marital status are excluded as drivers: HR cannot and must not act on them. They are summarised only as context for the fairness audit.

![Driver strength](reports/figures/driver_strength.png)

| Driver | Test | Adjusted p | Effect | HR lever |
|---|---|---|---|---|
| Works overtime | χ² | < 0.001 | V = 0.25 (small) | Workload / staffing |
| Job role | χ² | < 0.001 | V = 0.24 (small) | Role-specific programs |
| Stock option level | χ² | < 0.001 | V = 0.20 (small) | Equity grants |
| Monthly income | Welch t | < 0.001 | d = −0.44 (small) | Compensation |
| Years at company | Welch t | < 0.001 | d = −0.37 (small) | Onboarding / early tenure |
| Business travel | χ² | < 0.001 | V = 0.13 (small) | Travel policy |
| Environment satisfaction | χ² | < 0.001 | V = 0.12 (small) | Workplace improvements |
| Job satisfaction | χ² | 0.003 | V = 0.11 (small) | Manager 1:1s |
| Work-life balance | χ² | 0.005 | V = 0.11 (small) | Flexible work |
| Distance from home | Welch t | 0.017 | d = 0.21 (small) | Remote / hybrid |
| *Paid below role+level peer median* | χ² | *0.149* | *V = 0.05* | *not significant* |
| *Years since last promotion* | Welch t | *0.397* | *d = −0.09* | *not significant* |
| *Last salary increase (%)* | Welch t | *0.614* | *d = −0.04* | *not significant* |

Full results: [`reports/driver_tests.csv`](reports/driver_tests.csv).

**What this means**
- **10 of 13 drivers are significant, and every effect is small.** No single factor explains attrition, which is
  why Phase 3 combines them in a model instead of acting on one variable.
- **Overtime is the most credible lever.** The effect holds within tenure groups (7.5% → 23.7% for staff with
  more than 2 years, 20.6% → 51.0% for staff with 2 or fewer), so it is not just new hires working longer hours.
- **Pay relative to peers is not a significant driver once corrected.** Its raw p-value is 0.0497, which would
  "pass" at 0.05. After correcting for 13 tests it is 0.149, with a negligible effect. Income matters mainly
  because junior roles pay less, so broad raises are unlikely to be an efficient retention tool.
- **Stock options are a proxy for marital status.** All 470 single employees have stock level 0 (V = 0.58
  between the two). Among married and divorced staff, level 0 still shows higher attrition (20% and 38% vs. ~9%
  at level 1), so the effect is real, but a model using stock options also absorbs marital status. This is
  checked in the Phase 3 fairness audit.
- These are associations in observational (and fictional) data. They tell HR where to run a pilot, not what
  will definitely work.

Attrition by sensitive group (context only): age 18–29: 27.9%; single: 25.5%; male 17.0% vs. female 14.8%.
See [`reports/sensitive_attributes.csv`](reports/sensitive_attributes.csv).

## Run it locally

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows; use bin/activate on macOS/Linux
pip install -r requirements.txt -e .
cp .env.example .env                                 # set DATABASE_URL
python -m retainiq.load                              # builds schema, loads data, creates views
python -m retainiq.drivers                           # statistical driver tests -> reports/
pytest                                               # data, SQL and statistics tests
```

CI (GitHub Actions) runs the same load and tests against a PostgreSQL 17 service container.
There, database tests are required to run (`RETAINIQ_REQUIRE_DB=1`), so they can never be silently skipped.
