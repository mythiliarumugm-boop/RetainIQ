"""Risk Explorer: who should HR talk to first, and why?"""

import altair as alt
import pandas as pd
import streamlit as st

from common import BLUE, MUTED, footer, load_data
from retainiq.app_logic import CAPACITY_RULES, capacity_table, flag_top, recall_by_group

risk, frame, source = load_data()

st.title("Risk Explorer")
st.write("Who to prioritise for a retention conversation, ranked by model risk score, "
         "with the three factors that raise each person's score the most.")

# ---------- filters (one row, above everything they affect) ----------
f1, f2, f3 = st.columns([1, 2, 2])
rule = f1.selectbox("Outreach capacity", list(CAPACITY_RULES), index=1,
                    help="How many people HR can realistically talk to. "
                         "Top 20% = the 20% of employees with the highest scores.")
depts = f2.multiselect("Department", sorted(risk["department"].unique()))
roles = f3.multiselect("Job role", sorted(risk["job_role"].unique()))

share = CAPACITY_RULES[rule]
risk = risk.assign(in_list=flag_top(risk, share))
view = risk
if depts:
    view = view[view["department"].isin(depts)]
if roles:
    view = view[view["job_role"].isin(roles)]
listed = view[view["in_list"]]

# ---------- KPI tiles ----------
cap = capacity_table().set_index("rule").loc[rule.lower()]
k1, k2, k3, k4 = st.columns(4)
k1.metric("Employees in view", f"{len(view):,}")
k2.metric("On the outreach list", f"{len(listed):,}",
          help=f"Employees in the {rule.lower()} of risk scores, within the current filters.")
k3.metric("Leavers this list would reach", f"{cap['recall']:.0%}",
          help="Company-wide, out-of-fold: the share of employees who really left that "
               "this capacity rule would have flagged.")
k4.metric("Flagged who really left", f"{cap['precision']:.0%}",
          help="Company-wide precision. The rest are stayers: a conversation with them "
               "costs little and is not wasted.")

# ---------- fairness notice (a condition of using the model, see README) ----------
age = recall_by_group(risk, frame, share, "age_band")
st.warning(
    f"**Known limitation: the model under-reaches older leavers.** The {rule.lower()} list reaches "
    f"{age['50+']:.0%} of leavers aged 50+ vs. {age['18-29']:.0%} of those aged 18-29. "
    "Use it to prioritise outreach, never as the only route into retention programs.",
)

# ---------- the list ----------
st.subheader(f"Outreach list: {rule.lower()} ({len(listed):,} employees)")
reasons = listed[["reason_1", "reason_2", "reason_3"]].apply(
    lambda r: " · ".join(x for x in r if x), axis=1)
table = listed[["risk_rank", "employee_number", "department", "job_role", "risk_percentile"]].assign(
    reasons=reasons, reason_uses_proxy=listed["reason_uses_proxy"])
st.dataframe(
    table, hide_index=True, width="stretch", height=420,
    column_config={
        "risk_rank": st.column_config.NumberColumn("Rank"),
        "employee_number": st.column_config.NumberColumn("Employee", format="%d"),
        "department": "Department",
        "job_role": "Job role",
        "risk_percentile": st.column_config.ProgressColumn(
            "Risk percentile", min_value=0, max_value=100, format="%.0f", width="small",
            help="100 = highest score in the company."),
        "reasons": st.column_config.TextColumn("Top 3 reasons", width="large"),
        "reason_uses_proxy": st.column_config.CheckboxColumn(
            "Proxy reason", help="A top reason is stock option level or total working years, "
                                 "which stand in for marital status and age."),
    },
)
st.download_button("Download list (CSV)", table.to_csv(index=False).encode(),
                   file_name=f"retainiq_outreach_{rule.lower().replace(' ', '_').replace('%', 'pct')}.csv",
                   mime="text/csv")
st.caption("Reasons are what pushes the model's score up, not a diagnosis. "
           "Open the conversation with them; don't conclude from them.")

# ---------- where the list sits ----------
st.subheader("Where the outreach list is concentrated")
by_role = (view.groupby("job_role")
           .agg(headcount=("in_list", "size"), on_list=("in_list", "sum"))
           .assign(share=lambda d: d["on_list"] / d["headcount"])
           .reset_index()
           .sort_values("share", ascending=False))
company = risk["in_list"].mean()
bars = alt.Chart(by_role).mark_bar(color=BLUE, cornerRadiusEnd=4, height=18).encode(
    x=alt.X("share:Q", title="Share of the role on the outreach list", axis=alt.Axis(format="%")),
    y=alt.Y("job_role:N", sort="-x", title=None, axis=alt.Axis(labelLimit=250)),
    tooltip=[alt.Tooltip("job_role:N", title="Job role"),
             alt.Tooltip("on_list:Q", title="On list"),
             alt.Tooltip("headcount:Q", title="Headcount"),
             alt.Tooltip("share:Q", title="Share", format=".0%")],
)
rule_line = alt.Chart(pd.DataFrame({"x": [company]})).mark_rule(
    color=MUTED, strokeDash=[4, 3], size=1.5).encode(x="x:Q")
st.altair_chart((bars + rule_line).properties(height=36 * len(by_role) + 20), width="stretch")
st.caption(f"Dashed line = company-wide share on the list ({company:.0%}). "
           "Hover a bar for headcounts: small roles swing more.")

footer(source)
