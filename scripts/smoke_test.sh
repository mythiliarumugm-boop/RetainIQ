#!/usr/bin/env bash
# Smoke test for a running RetainIQ stack (docker compose up, or the Render deploy).
#   scripts/smoke_test.sh                                  # local defaults
#   API=https://... APP=https://... ACTIONS=https://... scripts/smoke_test.sh
set -euo pipefail

API=${API:-http://localhost:8000}
APP=${APP:-http://localhost:8501}
ACTIONS=${ACTIONS:-http://localhost:8081}

PROFILE='{"business_travel":"Travel_Frequently","department":"Sales","education_field":"Marketing",
"job_role":"Sales Representative","over_time":"Yes","distance_from_home":12,"education":3,
"environment_satisfaction":1,"job_involvement":2,"job_level":1,"job_satisfaction":2,"monthly_income":2400,
"num_companies_worked":3,"percent_salary_hike":12,"performance_rating":3,"relationship_satisfaction":3,
"stock_option_level":0,"total_working_years":3,"training_times_last_year":2,"work_life_balance":2,
"years_at_company":1,"years_in_current_role":0,"years_since_last_promotion":0,"years_with_curr_manager":0}'

fail() { echo "FAIL: $*" >&2; exit 1; }

# Wait up to 3 minutes per service: containers and free hosts start slowly.
wait_for() { for _ in $(seq 1 36); do curl -fs -o /dev/null "$1" && return 0; sleep 5; done; fail "$1 not up"; }
wait_for "$API/health"
wait_for "$ACTIONS/actuator/health"
wait_for "$APP/"

curl -fs "$API/health" | grep -q '"status":"ok"' || fail "API /health"
echo "ok   API health"

curl -fs -H 'Content-Type: application/json' -d "$PROFILE" "$API/predict" \
  | grep -q '"in_top_20_pct":true' || fail "API /predict did not flag the high-risk profile"
echo "ok   API predict"

code=$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' \
  -d "${PROFILE%\}},\"age\":30}" "$API/predict")
[ "$code" = "422" ] || fail "API accepted a sensitive attribute (HTTP $code)"
echo "ok   API rejects sensitive attributes"

curl -fs -H 'Content-Type: application/json' -d "$PROFILE" "$ACTIONS/actions" \
  | grep -q '"priority":"URGENT"' || fail "actions service did not return an URGENT plan"
echo "ok   actions service (Java -> API)"

curl -fs -o /dev/null "$APP/" || fail "Streamlit app"
echo "ok   Streamlit app"

echo "all smoke tests passed"
