"""RetainIQ: employee attrition risk app.

Run:  streamlit run app/streamlit_app.py
"""

import streamlit as st

st.set_page_config(page_title="RetainIQ", layout="wide")

pages = [
    st.Page("views/risk_explorer.py", title="Risk Explorer", default=True),
    st.Page("views/what_if.py", title="What-If Simulator"),
    st.Page("views/cost.py", title="Cost of Attrition"),
]
st.navigation(pages).run()
