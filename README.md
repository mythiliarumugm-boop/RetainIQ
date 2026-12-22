# RetainIQ

Employee attrition analytics on the IBM HR Analytics dataset (1,470 employees, 35 attributes):
a PostgreSQL star schema, statistical driver testing, explainable risk models and an HR-facing app.

> **Status:** Phases 1–5 of 6 complete (data foundation, statistical driver analysis, risk model and fairness audit, HR app, API + Docker + Java service). The Tableau dashboard is deferred.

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

## Phase 3: who is at risk, why, and is the model fair? (`python -m retainiq.train`)

### Setup

- **Inputs:** 24 job, pay, engagement and tenure features. Age, gender and marital status are **never** model inputs.
- **Split:** stratified 80/20. The 294-employee holdout is scored once. Model choice and the decision threshold
  come from 5-fold cross-validation on the 1,176 training employees only.
- **Imbalance (16% leavers):** class weights. SMOTE was tested as an alternative inside the CV folds. It did not
  beat class weights (CV ROC-AUC 0.828 vs 0.829), so the simpler method stays. Accuracy is never reported: predicting
  "stays" for everyone would be 84% accurate and useless.
- **Threshold:** maximises F2, which weighs recall twice as much as precision. A missed leaver costs a
  replacement hire; a false alarm costs one conversation.

### Model comparison

![Holdout ROC curves](reports/figures/roc_holdout.png)

| Model | CV ROC-AUC | CV PR-AUC | Holdout ROC-AUC (95% CI) | Holdout recall | Holdout precision |
|---|---|---|---|---|---|
| **Logistic regression** (selected) | **0.829** | **0.614** | **0.7998** (0.721–0.871) | 0.74 | 0.29 |
| XGBoost | 0.820 | 0.598 | 0.7902 (0.712–0.860) | 0.74 | 0.33 |
| Random forest | 0.805 | 0.548 | 0.7805 (0.695–0.856) | 0.77 | 0.35 |

**Target (ROC-AUC ≥ 0.80 on the holdout): missed, by 0.0002.** Cross-validation (0.829) and out-of-fold scoring
of all 1,470 employees (0.821) both clear 0.80, and the holdout CI is ±0.075 wide, so the shortfall is noise rather
than a real gap. The holdout was not used to retune anything: tuning until it passes would turn the
holdout into a second training set and make the number meaningless.

The simplest model wins. With 1,176 rows and mostly monotonic effects (more overtime means more risk), the trees'
extra flexibility mostly fits noise. Logistic regression is also the easiest model to explain to HR and to audit.

### What HR can act on: the flagged list

The F2 threshold flags **44% of employees** to reach 81% of leavers. That is too many conversations for most HR
teams, so [`reports/capacity.csv`](reports/capacity.csv) gives the trade-off for a fixed capacity
(out-of-fold scores, all employees):

| Rule | Flagged | Leavers reached (recall) | Flagged who really leave (precision) |
|---|---|---|---|
| F2 threshold (0.38) | 44% | 81% | 30% |
| Top 30% | 30% | 71% | 38% |
| Top 20% | 20% | 61% | 49% |
| Top 10% | 10% | 41% | 66% |

The scores are a **ranking, not probabilities**: class weighting inflates them, so a score of 0.6 does not
mean a 60% chance of leaving. Every employee is scored by a model that did not see them (out-of-fold),
in [`reports/risk_scores.csv`](reports/risk_scores.csv).

### Why: SHAP top 3 reasons

![SHAP importance](reports/figures/shap_importance.png)

Each employee gets the 3 features that push their score up the most, e.g. *"Works overtime: Yes · Environment
satisfaction (1-4): 1 · Business travel: Travel_Frequently"*. Among flagged employees, overtime is a top-3
reason for 47%, job role for 32% and total working years for 25%.

SHAP explains the **model**, not the person: "overtime raises this score" is not "overtime will make this person
leave". Some reasons are not levers at all (education field, previous employers), and 34% of flagged employees
have a proxy feature among their top 3 (`reason_uses_proxy`). The dashboard should show reasons as starting
points for a conversation, not as a diagnosis.

### Fairness audit

![Recall by group](reports/figures/fairness_recall.png)

The criterion is **equal opportunity**: similar recall across groups, so that real leavers in each group get the same
chance of a retention conversation. Selection rate is reported but not used as the criterion: under-30s leave at
28% vs. 10–14% at 30+, so a correct model *should* flag them more. Gaps are flagged when they exceed 0.10 **and**
their bootstrap 95% CI excludes zero (groups hold only 23–150 leavers).

| Attribute | Recall by group | Largest gap (95% CI) | Flagged? |
|---|---|---|---|
| Age band | 18–29: 0.91 · 30–39: 0.81 · 40–49: 0.76 · **50+: 0.52** | **0.39** (0.17–0.60) | **Yes** |
| Marital status | Divorced: 0.88 · Single: 0.87 · Married: 0.71 | 0.16 (0.01–0.31) | Yes, borderline |
| Gender | Female: 0.84 · Male: 0.80 | 0.04 (−0.07–0.14) | No |

**The model misses older leavers.** It reaches only half of the leavers aged 50+, because it learned that short
tenure means risk, and older employees who leave usually have long tenure. Young *stayers* pay the opposite price:
47% of 18–29 stayers are flagged vs. 28% at 50+.

**Proxies: dropping a column does not drop the information.** How well the model's features predict each sensitive
attribute (cross-validated ROC-AUC; 0.5 = no information), from [`reports/proxy_check.csv`](reports/proxy_check.csv):

| Sensitive attribute | All features | Known proxies removed |
|---|---|---|
| Single | **0.93** | 0.52 |
| Under 30 | **0.87** | 0.83 |
| Female | 0.50 | 0.51 |

Stock option level carries almost all marital-status information; removing it ends that leak. Age information is
spread across every tenure feature, so removing total working years barely changes it.

Retraining without the two proxies ([`reports/proxy_variants.csv`](reports/proxy_variants.csv)):

| Variant | ROC-AUC | Age recall gap | Marital recall gap |
|---|---|---|---|
| All features | 0.821 | 0.39 | 0.16 |
| Proxies removed | 0.805 | 0.23 | 0.26 |

Removing the proxies narrows the age gap but widens the marital gap and costs 0.016 AUC. Neither version is
fair on every attribute, so removing columns does not fix this.

**Decision and recommendation.** The deployed model keeps all features, under three conditions:

1. **The flag is never the only way into a retention program.** It prioritises outreach; it does not gate
   eligibility. Otherwise the 50+ gap becomes fewer offers for older employees.
2. **No group-specific thresholds.** Lowering the cut-off for 50+ would close the gap but means using age at decision
   time, which is disparate treatment under age-discrimination law. Better: add features that capture why
   long-tenured people leave (e.g. role stagnation, retirement eligibility) once that data exists.
3. **The gap is shown on the dashboard** (Phase 4), next to the list, and re-audited whenever the model is retrained.

These results come from a fictional dataset, but the failure mode (a model that equates "new" with "at risk"
and misses long-tenured leavers) is common in real attrition models.

## Phase 4: the product (`streamlit run app/streamlit_app.py`)

The model's output goes back into the warehouse: `python -m retainiq.publish` loads the out-of-fold risk scores
into `fact_risk_score` (`sql/04_risk.sql`) and builds two views on top of it:
- `vw_employee_risk`: the HR list, with no sensitive attributes in it
- `vw_risk_by_department`

The Streamlit app reads those views. When no database is reachable it reads the CSVs instead, and a test checks
that both give an identical frame.

### Streamlit app: 3 pages, one question each

| Page | Question | What it shows |
|---|---|---|
| **Risk Explorer** | Who should HR talk to first, and why? | The outreach list for a chosen capacity (top 10/20/30%), each person's top 3 SHAP reasons, recall and precision for that capacity, a fairness warning, and where the list is concentrated by role. CSV download. |
| **What-If Simulator** | Which levers move one person's risk, and how far? | Change overtime, travel, satisfaction scores, work-life balance, income or years since promotion, and see the new risk percentile plus the effect of each change on its own. |
| **Cost of Attrition** | What does attrition cost, and does outreach pay? | Replacement cost (adjustable % of salary) by department, the expected savings and net value of outreach, its break-even success rate, and a sensitivity curve. |

Design decisions:
- **Percentiles, not probabilities.** Class weighting inflates the scores, so "70% risk" would be false precision.
  The app says "top 5% in the company" instead.
- **The cost model uses real leavers.** "Leavers reached" counts the actual leavers that out-of-fold scores would have
  flagged, valued at their own salaries. Salaries are never multiplied by uncalibrated scores.
- **The unknown input gets the spotlight.** No data here can measure how many reached leavers a conversation retains.
  So the page leads with the **break-even rate**, the bar a pilot must clear, rather than a savings figure.
- **Stock option level is not a what-if lever.** It is a near-perfect proxy for marital status (Phase 3).
- **The fairness warning is always on screen**, and it is recomputed for the chosen capacity.

### What the app shows (defaults: top 20%, 50% replacement cost, $500 per conversation)

- Replacement cost of the 237 leavers: **$6.81M**, about $28.7k per leaver. The dataset has no dates, so this treats
  them as one year.
- Talking to the top 20% (295 people) reaches **144 of 237 leavers** (61%). Half of the list really left (49%).
- That outreach costs $147.5k and **pays for itself if 4.3% of reached leavers stay**. At an assumed 20%, it nets about
  $537k. Since 4.3% is a low bar, a pilot is clearly worth running. The 20% is a guess; the bar is not.
- **The age gap is worse under capacity limits.** The top-20% list reaches 35% of leavers aged 50+ vs. 71% of
  under-30s (at the Phase 3 F2 threshold: 52% vs. 91%). The tighter the list, the more it is made of young, short-tenure staff.

### Tableau executive dashboard (deferred)

**Target not met yet.** The data side is done, but the dashboard has not been published:
- CSV extracts are exported from the warehouse views.
- `dashboards/tableau/build_workbook.py` generates the workbook and its `.hyper` extracts, and the workbook opens
  in Tableau Public without errors.
- Reviewing the rendered dashboard and publishing it are deferred.

Planned: a one-screen view for HR leadership: 5 KPI tiles (headcount, attrition rate, replacement cost, high-risk
employees, early-tenure attrition), attrition by role and tenure, high risk by department, and the outreach list.
Tableau Public cannot connect to PostgreSQL, so it reads CSV extracts exported from the warehouse views.
See [`dashboards/tableau/README.md`](dashboards/tableau/README.md) for the extracts and build spec.

## Phase 5: services, containers and deployment

```
                 ┌──────────────────────┐
 HR user ──────► │ Streamlit app :8501  │──┐
                 └──────────────────────┘  │      ┌────────────────────┐
                 ┌──────────────────────┐  ├────► │ PostgreSQL 17      │
 client ───────► │ FastAPI  :8000       │──┘      │ star schema, views,│
                 │ /predict /employees  │         │ fact_risk_score    │
                 └──────────▲───────────┘         └────────────────────┘
                            │ POST /predict
                 ┌──────────┴───────────┐
 client ───────► │ Java actions  :8081  │  Spring Boot: risk + reasons -> HR action plan
                 └──────────────────────┘
```

### Prediction API (FastAPI, `src/retainiq/api.py`)

| Endpoint | Returns |
|---|---|
| `POST /predict` | Risk percentile, top-20% flag, top 3 SHAP reasons, proxy flag and warnings for one employee profile |
| `GET /employees/{id}` | The published out-of-fold score and reasons for an existing employee |
| `GET /model` | Model card: version, holdout AUC against the target, known limitations, intended use |
| `GET /health` | Liveness and data source |

- **Sensitive attributes are rejected, not ignored.** The schema forbids unknown fields, so a request with `age`,
  `gender` or `marital_status` gets a 422 error. A client sending them has a bug worth surfacing.
- **Extrapolation is flagged.** Values outside the training range are accepted but listed in `warnings`.
- **SHAP per request is exact and cheap.** For a linear model, SHAP values are coefficient × (value − background
  mean). The API computes that closed form (`src/retainiq/scoring.py`), and a test checks it equals `shap.LinearExplainer`.
  The API never imports `shap`, which keeps its memory within a 512 MB free-tier instance.

### Retention actions service (Java 21, Spring Boot, `services/retention-actions`)

`POST /actions` takes the same profile, calls `/predict`, and returns a prioritised plan:
- **Priority:** urgent (top 10%, respond within 7 days), high (top 20%, within 14 days), or monitor (no outreach).
- **Actions:** one concrete action and owner per actionable reason. For example, overtime leads to a workload review
  with the manager.

Rules worth noting:
- **Proxy reasons never trigger an individual action.** Stock options and total working years stand in for marital
  status and age, so acting on them would treat people differently by a sensitive attribute.
- Reasons HR cannot change for one person (education field, department) are listed as skipped rather than padded
  with generic advice.
- Pay reasons point to a peer benchmark first, because Phase 2 found peer pay gaps were not significant.
- Every plan carries the fairness note.

### Run the whole stack

```bash
docker compose up --build        # db, one-shot init (warehouse + scores), api, app, actions
scripts/smoke_test.sh            # checks every service end to end
```

The one-shot `init` service (`python -m retainiq.bootstrap`) builds the warehouse and loads the audited scores from
`reports/risk_scores.csv`. It is idempotent and guarded by a PostgreSQL advisory lock. It does not retrain at
deploy time, so a deploy is fast and always serves the model that was audited.

### Deployment (Render)

`render.yaml` is a Render Blueprint: a free PostgreSQL database plus three Docker web services (API, app, actions).
Free-plan limits:
- Services sleep after about 15 idle minutes, so the first request after that takes about a minute.
- The free database expires after 30 days.

### Tests and CI

| Suite | Tests | Covers |
|---|---|---|
| pytest | 137 | Data checks, SQL views, statistics, models, fairness, app logic, every Streamlit page, the API |
| JUnit | 13 | Playbook rules (incl. proxy handling), HTTP client errors, controller status codes |

GitHub Actions runs three jobs:
1. pytest against a PostgreSQL service container.
2. The Java tests.
3. A Docker job that builds the full Compose stack and runs the smoke test.

## Run it locally

```bash
python -m venv .venv && .venv/Scripts/activate      # Windows; use bin/activate on macOS/Linux
pip install -r requirements.txt -e .
cp .env.example .env                                 # set DATABASE_URL
python -m retainiq.load                              # builds schema, loads data, creates views
python -m retainiq.drivers                           # statistical driver tests -> reports/
python -m retainiq.train                             # models, SHAP, fairness audit -> reports/, models/
python -m retainiq.publish                           # scores -> warehouse, Tableau extracts -> dashboards/
streamlit run app/streamlit_app.py                   # the HR app at http://localhost:8501
uvicorn retainiq.api:app                             # the API, docs at http://localhost:8000/docs
pytest                                               # data, SQL, statistics, model and app tests
```

CI (GitHub Actions) runs the same load and tests against a PostgreSQL 17 service container.
There, database tests are required to run (`RETAINIQ_REQUIRE_DB=1`), so they can never be silently skipped.
