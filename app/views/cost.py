"""Cost of Attrition: what does attrition cost, and does targeted outreach pay?"""

from dataclasses import replace

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from common import BLUE, MUTED, footer, load_data
from retainiq.app_logic import CAPACITY_RULES, CostInputs, attrition_cost, program_estimate

risk, _, source = load_data()

st.title("Cost of Attrition")
st.write("What the leavers in the data cost to replace, and whether talking to the highest-risk "
         "employees would pay for itself. Every input is an assumption you can change.")

# ---------- inputs ----------
d = CostInputs()
c1, c2, c3, c4 = st.columns(4)
replacement = c1.slider("Replacement cost (% of annual salary)", 10, 200, int(d.replacement_pct * 100), 5,
                        help="Recruiting, onboarding and lost productivity. Common HR estimates range "
                             "from about half to twice annual salary; use your own figure.") / 100
rule = c2.selectbox("Outreach capacity", list(CAPACITY_RULES), index=1)
success = c3.slider("Retention success rate (%)", 0, 50, int(d.success_rate * 100),
                    help="Of the real leavers the program reaches, the share who stay because of it. "
                         "This data cannot measure it: a pilot would.") / 100
per_conv = c4.number_input("Cost per conversation ($)", 0, 5000, int(d.cost_per_conversation), 50,
                           help="Manager and HR time plus follow-up, per employee on the list.")
inputs = CostInputs(replacement, CAPACITY_RULES[rule], success, per_conv)

cost = attrition_cost(risk, replacement)
est = program_estimate(risk, inputs)

# ---------- the cost of doing nothing ----------
st.subheader("The cost of attrition today")
k1, k2, k3 = st.columns(3)
k1.metric("Leavers", f"{cost['leavers']:,}")
k2.metric("Replacement cost", f"${cost['total_cost'] / 1e6:,.2f}M")
k3.metric("Average per leaver", f"${cost['cost_per_leaver']:,.0f}")

by_dept = cost["by_department"].reset_index()
chart = alt.Chart(by_dept).mark_bar(color=BLUE, cornerRadiusEnd=4, height=22).encode(
    x=alt.X("cost:Q", title="Replacement cost ($)", axis=alt.Axis(format="$,.0f")),
    y=alt.Y("department:N", sort="-x", title=None, axis=alt.Axis(labelLimit=250)),
    tooltip=[alt.Tooltip("department:N", title="Department"),
             alt.Tooltip("leavers:Q", title="Leavers"),
             alt.Tooltip("cost:Q", title="Cost", format="$,.0f")],
)
st.altair_chart(chart.properties(height=150), width="stretch")
st.caption("The dataset has no dates, so its 237 leavers are treated as one year of attrition.")

# ---------- the outreach program ----------
st.subheader(f"Outreach to the {rule.lower()} by risk")
p1, p2, p3, p4 = st.columns(4)
p1.metric("Employees contacted", f"{est['flagged']:,}")
p2.metric("Real leavers reached", f"{est['leavers_reached']} of {est['leavers_total']}")
p3.metric("Expected savings", f"${est['savings']:,.0f}",
          help="Replacement cost of the reached leavers × success rate.")
p4.metric("Net after program cost", f"${est['net']:,.0f}",
          help=f"Expected savings minus program cost ({est['flagged']:,} conversations × ${per_conv:,}).")
st.caption(f"Program cost: ${est['program_cost']:,.0f}.")

be = est["break_even_success_rate"]
message = f"**Break-even: the program pays for itself if at least {be:.1%} of the reached leavers stay.**"
if est["net"] >= 0:
    st.success(f"{message} At the assumed {success:.0%}, it does.")
else:
    st.error(f"{message} At the assumed {success:.0%}, it does not.")

# ---------- sensitivity to the one input nobody knows ----------
rates = np.arange(0, 0.501, 0.01)
sens = pd.DataFrame({"success_rate": rates,
                     "net": [program_estimate(risk, replace(inputs, success_rate=r))["net"] for r in rates]})
line = alt.Chart(sens).mark_line(color=BLUE, strokeWidth=2).encode(
    x=alt.X("success_rate:Q", title="Retention success rate", axis=alt.Axis(format="%")),
    y=alt.Y("net:Q", title="Net savings ($)", axis=alt.Axis(format="$,.0f")),
    tooltip=[alt.Tooltip("success_rate:Q", title="Success rate", format=".0%"),
             alt.Tooltip("net:Q", title="Net savings", format="$,.0f")],
)
zero = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(color=MUTED, strokeDash=[4, 3]).encode(y="y:Q")
point = alt.Chart(pd.DataFrame({"success_rate": [success], "net": [est["net"]]})).mark_point(
    color=BLUE, filled=True, size=90, stroke="white", strokeWidth=2).encode(x="success_rate:Q", y="net:Q")
st.write("**Net savings across success rates** (the dot is your assumption)")
st.altair_chart((zero + line + point).properties(height=260), width="stretch")

with st.expander("Method and assumptions"):
    st.markdown(
        "- **Leavers reached** uses out-of-fold risk scores: each employee was scored by a model that "
        "never saw them, so this is what the model would really have caught, not a best case.\n"
        "- Savings count only the replacement cost of reached leavers who stay. Conversations with "
        "stayers on the list are counted as cost and given no benefit, which is conservative.\n"
        "- The success rate cannot be estimated from this data. Run a pilot with a control group "
        "before relying on any savings figure; the break-even rate tells you the bar the pilot must clear.\n"
        "- Salaries are monthly income × 12 from a fictional dataset."
    )

footer(source)
