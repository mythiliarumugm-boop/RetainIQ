# Tableau executive dashboard

> **Status: deferred.** The extracts and the workbook generator (`build_workbook.py`) are done, and the
> generated workbook opens in Tableau Public 2025.1 without errors. Reviewing the rendered dashboard and
> publishing it to Tableau Public are still to do.

Tableau Public cannot connect to PostgreSQL, so the dashboard reads the CSV extracts in this folder.
They are exported **from the warehouse views** by `python -m retainiq.publish`, so Tableau shows the same
numbers as the SQL and the Streamlit app. Rerun that command after retraining, then refresh the extracts in Tableau.

| File | Source view | Grain |
|---|---|---|
| `kpis.csv` | `vw_executive_kpis` | 1 row: company KPIs |
| `employee_risk.csv` | `vw_employee_risk` | 1 row per employee: risk score, percentile, top 3 reasons (no sensitive attributes) |
| `risk_by_department.csv` | `vw_risk_by_department` | 1 row per department: high-risk (top 20%) counts |
| `attrition_by_department.csv` | `vw_attrition_by_department` | 1 row per department |
| `attrition_by_job_role.csv` | `vw_attrition_by_job_role` | 1 row per job role |
| `attrition_by_tenure_band.csv` | `vw_attrition_by_tenure_band` | 1 row per tenure band |
| `attrition_by_overtime.csv` | `vw_attrition_by_overtime` | 2 rows |

## Audience and question

**Who:** the HR leadership team, in a monthly review.
**Question:** how big is the attrition problem, where is it concentrated, and who should we talk to first?

## Build spec

**Parameter:** `Replacement cost %` (float, 0.1–2.0, step 0.05, default 0.5). It matches the app's slider.

**Calculated fields**
- `Replacement cost ($)` (on `kpis.csv`): `[Annual Payroll Of Leavers] * [Replacement cost %]`
- `High risk` (on `employee_risk.csv`): `[Risk Percentile] >= 80`. This is the top 20%, the same rule as the app's default.

**KPI tiles (top row, left to right).** Each one is a sheet with a single big number and a one-line label:

| Tile | Field | Format |
|---|---|---|
| Headcount | `Headcount` | 1,470 |
| Attrition rate | `Attrition Rate Pct` | 16.1% |
| Replacement cost | `Replacement cost ($)` | $6.8M at 50% |
| High-risk employees | `COUNTD(Employee Number)` where `High risk` | 295 (top 20%) |
| Early-tenure attrition | `Early Tenure Attrition Rate Pct` | 0–2 years |

**Charts (below the tiles)**
1. *Attrition by job role*: horizontal bars of `Attrition Rate Pct`, sorted descending, with `Headcount` in the tooltip.
2. *Attrition by tenure band*: bars of `Attrition Rate Pct` in band order (0–1 years first).
3. *High-risk employees by department*: bars of `High Risk Pct` from `risk_by_department.csv`.
4. *Outreach list*: a table from `employee_risk.csv` filtered to `High risk`, showing Rank, Employee, Department,
   Job role and Reasons 1–3, sorted by `Risk Rank`.

**Filter:** one `Department` filter across all sheets, placed above the charts.

**Style:** marks in `#257de0`, text in `#191919` and `#666666`, light gray gridlines, no dual axes.

**Required caption** (a text object under the list):
> Risk scores rank employees; they are not probabilities. The model reaches fewer leavers aged 50+ than under 30 (35% vs 71% at top 20%):
> use the list to prioritise outreach, never as the only route into retention programs. IBM HR dataset (fictional).

## Publish

Tableau Public: **File → Save to Tableau Public As…** → `RetainIQ Executive Dashboard`. Then add the public URL to the main README.
