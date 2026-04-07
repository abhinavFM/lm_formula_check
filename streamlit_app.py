import streamlit as st
import pandas as pd
import sqlalchemy as sa
import difflib
import os
from sqlalchemy import text
from urllib.parse import quote_plus

from dotenv import load_dotenv
load_dotenv()

st.set_page_config(page_title="Formula Comparison", layout="wide")
st.title("🔍 UAT vs Production Formula Comparison")

# -----------------------------
# BUILD CONNECTION STRING
# -----------------------------
def build_conn(prefix):
    host = os.getenv(f"{prefix}_DB_HOST")
    user = os.getenv(f"{prefix}_DB_USER")
    password = os.getenv(f"{prefix}_DB_PASSWORD")
    db = os.getenv(f"{prefix}_DB_NAME")
    port = os.getenv(f"{prefix}_DB_PORT", "5432")  # default

    print(prefix, host, user, password, db, port)
    if not all([host, user, password, db]):
        return None

    password_encoded = quote_plus(password)

    return f"postgresql://{user}:{password_encoded}@{host}:{port}/{db}"


uat_conn = build_conn("UAT")
prod_conn = build_conn("PROD")

if not uat_conn or not prod_conn:
    st.error("❌ Missing environment variables for DB connection")
    st.stop()

st.success("✅ DB configs loaded from environment variables")

run_btn = st.button("Run Comparison")

# -----------------------------
# QUERY
# -----------------------------
QUERY = """
select 
    lf.id as fund_id, 
    lf.fund_name, 
    lkmm.id as key_id,
    ldmm.datagroup_lookup, 
    lkmm.key_lookup, 
    lkmm.formula, 
    lkmm.is_current
from lm_funds lf 
join lm_datagroup_metadata_master ldmm 
    on lf.id = ldmm.fund_id 
join lm_key_metadata_master lkmm 
    on ldmm.id = lkmm.datagroup_id 
where lf.parent_fund_id is not null 
    and lkmm.is_calculated is true 
order by 
    lf.fund_name, 
    ldmm.datagroup_lookup, 
    lkmm.key_lookup, 
    lkmm.is_current
"""

# -----------------------------
# LOAD DATA
# -----------------------------
@st.cache_data
def load_data(conn):
    engine = sa.create_engine(conn)
    with engine.connect() as connection:
        return pd.read_sql(text(QUERY), connection)

# -----------------------------
# DIFF FUNCTION
# -----------------------------
def get_diff_html(a, b):
    a = "" if pd.isna(a) else str(a)
    b = "" if pd.isna(b) else str(b)

    diff = difflib.HtmlDiff(wrapcolumn=80)
    return diff.make_table(
        a.splitlines(),
        b.splitlines(),
        fromdesc="UAT",
        todesc="Production",
        context=True,
        numlines=2
    )

# -----------------------------
# MAIN
# -----------------------------
if run_btn:

    with st.spinner("Loading data..."):
        try:
            uat_df = load_data(uat_conn)
            
        except Exception as e:
            st.error(f"DB Error in uat: {e}")
            st.stop()
            print(e)
        try:
            prod_df = load_data(prod_conn)
        except Exception as e:
            st.error(f"DB Error in prod: {e}")
            st.stop()
            print(e)

    # Rename
    uat_df = uat_df.rename(columns={"formula": "uat_formula", "key_id": "uat_key_id"})
    prod_df = prod_df.rename(columns={"formula": "production_formula", "key_id": "prod_key_id"})

    # Merge
    merged = pd.merge(
        uat_df,
        prod_df,
        on=["fund_name", "datagroup_lookup", "key_lookup", "is_current"],
        how="outer",
        indicator=True
    )

    # Exact match
    merged["formula_match"] = merged["uat_formula"] == merged["production_formula"]

    # Final columns
    final_df = merged[
        [
            "fund_id_x",
            "fund_name",
            "uat_key_id",
            "prod_key_id",
            "datagroup_lookup",
            "key_lookup",
            "is_current",
            "uat_formula",
            "production_formula",
            "formula_match",
            "_merge"
        ]
    ].rename(columns={"fund_id_x": "fund_id"})

    # -----------------------------
    # FILTER
    # -----------------------------
    st.subheader("🔎 Filters")

    view = st.selectbox(
        "View",
        ["All", "Only Differences", "Only Matches", "Missing in UAT", "Missing in Production"]
    )

    if view == "Only Differences":
        final_df = final_df[final_df["formula_match"] == False]
    elif view == "Only Matches":
        final_df = final_df[final_df["formula_match"] == True]
    elif view == "Missing in UAT":
        final_df = final_df[final_df["_merge"] == "right_only"]
    elif view == "Missing in Production":
        final_df = final_df[final_df["_merge"] == "left_only"]

    # -----------------------------
    # TABLE
    # -----------------------------
    st.subheader("📊 Comparison Table")
    st.dataframe(final_df, use_container_width=True)

    # -----------------------------
    # SUMMARY
    # -----------------------------
    st.subheader("📈 Summary")

    col1, col2, col3 = st.columns(3)
    col1.metric("Total", len(final_df))
    col2.metric("Matches", int(final_df["formula_match"].sum()))
    col3.metric("Differences", int(len(final_df) - final_df["formula_match"].sum()))

    # -----------------------------
    # DIFF VIEWER
    # -----------------------------
    st.subheader("🔍 Formula Difference Viewer")

    diffs = final_df[final_df["formula_match"] == False]

    if diffs.empty:
        st.success("✅ No differences found!")
    else:
        for _, row in diffs.iterrows():
            with st.expander(
                f"{row['fund_name']} | {row['datagroup_lookup']} | {row['key_lookup']} | is_current={row['is_current']}"
            ):
                st.markdown("### UAT Formula")
                st.code(row["uat_formula"] or "NULL", language="sql")

                st.markdown("### Production Formula")
                st.code(row["production_formula"] or "NULL", language="sql")

                st.markdown("### 🔍 Highlighted Difference")
                html = get_diff_html(row["uat_formula"], row["production_formula"])
                st.components.v1.html(html, height=400, scrolling=True)