"""What-If Simulator: which levers move one employee's risk, and how far?"""

import altair as alt
import pandas as pd
import streamlit as st

from common import BLUE, footer, load_data, scoring_model
from retainiq.app_logic import LEVERS, what_if

risk, frame, source = load_data()
model, reference = scoring_model()

st.title("What-If Simulator")
st.write("Change the factors HR can influence for one employee and see where their risk would "
         "rank in the company. Use it to compare options before a conversation, not to promise outcomes.")

# ---------- pick an employee (highest risk first) ----------
ranked = risk.sort_values("risk_rank")
labels = {r.employee_number: f"#{r.employee_number} · {r.job_role}, {r.department} "
                             f"(risk percentile {r.risk_percentile:.0f})"
          for r in ranked.itertuples()}
emp = st.selectbox("Employee", list(labels), format_func=labels.get,
                   help="Sorted from highest to lowest risk score.")
row = frame.set_index("employee_number").loc[emp]
listed = ranked.set_index("employee_number").loc[emp]
reasons = [r for r in (listed["reason_1"], listed["reason_2"], listed["reason_3"]) if r]
st.caption("Top reasons now: " + (" · ".join(reasons) if reasons else "none (nothing raises this score)"))

# ---------- levers ----------
st.subheader("Levers")
changes = {}
cols = st.columns(4)
for i, lever in enumerate(LEVERS):
    col = cols[i % 4]
    current = row[lever.column]
    key = f"{emp}_{lever.column}"      # reset the controls when the employee changes
    if lever.kind == "choice":
        changes[lever.column] = col.selectbox(lever.label, lever.options,
                                              index=lever.options.index(current), key=key)
    elif lever.kind == "scale":
        changes[lever.column] = col.select_slider(lever.label, lever.options, value=int(current), key=key)
    elif lever.kind == "money":
        changes[lever.column] = col.number_input(lever.label, min_value=1000, max_value=20000,
                                                 value=int(current), step=250, key=key)
    else:
        changes[lever.column] = col.slider(lever.label, 0, 15, int(current), key=key)

result = what_if(model, reference, row, changes)

# ---------- result ----------
st.subheader("Result")
m1, m2, m3 = st.columns(3)
m1.metric("Risk percentile now", f"{result['baseline_percentile']:.0f}")
delta = result["new_percentile"] - result["baseline_percentile"]
m2.metric("With these changes", f"{result['new_percentile']:.0f}",
          delta=f"{delta:+.0f} points" if round(delta) else None, delta_color="inverse")
in_top20_now = result["baseline_percentile"] >= 80
in_top20_new = result["new_percentile"] >= 80
m3.metric("In the top 20% outreach list?",
          f"{'Yes' if in_top20_now else 'No'} → {'Yes' if in_top20_new else 'No'}")

effects = pd.DataFrame(
    [{"lever": next(lv.label for lv in LEVERS if lv.column == c), "points": v}
     for c, v in result["single_change_effect"].items()]
)
if effects.empty:
    st.info("Change a lever above to see its effect.")
else:
    st.write("**Effect of each change on its own** (percentile points; negative = lower risk)")
    chart = alt.Chart(effects).mark_bar(color=BLUE, cornerRadiusEnd=4, height=18).encode(
        x=alt.X("points:Q", title="Change in risk percentile"),
        y=alt.Y("lever:N", sort="x", title=None),
        tooltip=[alt.Tooltip("lever:N", title="Lever"),
                 alt.Tooltip("points:Q", title="Percentile points", format="+.1f")],
    )
    zero = alt.Chart(pd.DataFrame({"x": [0]})).mark_rule(color="#999999").encode(x="x:Q")
    st.altair_chart((chart + zero).properties(height=36 * len(effects) + 20), width="stretch")
    st.caption("Single effects don't add up exactly: percentiles are not linear, and levers interact "
               "through the score.")

with st.expander("How to read this"):
    st.markdown(
        "- The simulator uses the Phase 3 model refitted on all 1,470 employees, so its 'now' "
        "percentile can differ by a few points from the Risk Explorer, which shows out-of-fold scores.\n"
        "- The model learned **associations** from a snapshot. A lower score after removing overtime "
        "means people *like this* who don't work overtime leave less; it does not prove that cutting "
        "this person's overtime will keep them.\n"
        "- Phase 2 found pay relative to peers is **not** a significant driver once corrected for "
        "multiple tests, so treat large drops from income alone with caution.\n"
        "- Stock option level is not offered as a lever: it is a near-perfect proxy for marital status."
    )

footer(source)
