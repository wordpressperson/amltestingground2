import streamlit as st
import requests
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from datetime import datetime
import json
from concurrent.futures import ThreadPoolExecutor, as_completed

# ------------------- CUSTOM CSS (unchanged) -------------------
st.markdown("""
<style>
    .main {background-color: #0f172a; color: #f1f5f9;}
    .stMetric {background: linear-gradient(135deg, #1e2937, #334155); border-radius: 16px; padding: 15px 20px; box-shadow: 0 10px 30px rgba(245, 166, 35, 0.25);}
    .stMetric label {color: #f5a623 !important; font-size: 1.1rem;}
    .stMetric div[data-testid="stMetricValue"] {font-size: 2.4rem; font-weight: 700;}
    h1, h2, h3 {color: #f5a623 !important;}
    .block-container {padding-top: 2rem; padding-bottom: 2rem;}
    .css-1d391kg {background-color: #1e2937; border-radius: 12px; padding: 1rem;}
    .alert-card {background: #1e2937; border-radius: 12px; padding: 15px; margin-bottom: 10px; border-left: 5px solid #f5a623;}
    .dataframe {background-color: #1e2937 !important;}
</style>
""", unsafe_allow_html=True)

# ------------------- SECRETS -------------------
try:
    BASE_URL = st.secrets["api"]["base_url"]
    BEARER_TOKEN = st.secrets["api"]["bearer_token"]
    OPENAI_API_KEY = st.secrets["openai"]["api_key"]
except Exception:
    st.error("Missing secrets. Please add [api] and [openai] sections in Streamlit Secrets.")
    st.stop()

HEADERS = {"Authorization": f"Bearer {BEARER_TOKEN}", "accept": "application/json"}

st.set_page_config(page_title="FinGuard AML", layout="wide", page_icon="🛡️")

# ------------------- SIDEBAR -------------------
st.sidebar.image("https://via.placeholder.com/220x60/1e2937/f5a623?text=FinGuard+AML", width=220)
page = st.sidebar.radio("Navigation", ["Dashboard", "Customers", "Transactions", "Alerts", "Screening", "Reports"])

# ------------------- DATA LOADING (API only) -------------------
@st.cache_data(ttl=60)
def fetch_alerts(limit=100):
    """Return (alerts_df, total_count) from /v1/alerts."""
    try:
        resp = requests.get(f"{BASE_URL}/v1/alerts", headers=HEADERS,
                            params={"limit": limit, "offset": 0}, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        alerts = data.get("alerts", data if isinstance(data, list) else [])
        total = data.get("total", len(alerts))
        df = pd.DataFrame(alerts)
        return df, total
    except Exception as e:
        st.warning(f"Failed to fetch alerts: {e}")
        return pd.DataFrame(), 0

@st.cache_data(ttl=300)
def fetch_transaction_detail(txn_id):
    """Return a dict with amount/currency/timestamp for a single transaction."""
    try:
        resp = requests.get(f"{BASE_URL}/v1/transactions/{txn_id}", headers=HEADERS, timeout=5)
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return None

def enrich_alerts_with_transactions(alerts_df):
    """
    For each alert, fetch its transaction detail (parallelised).
    Returns a DataFrame with columns: amount, currency, timestamp, risk_score, etc.
    """
    if alerts_df.empty:
        return alerts_df

    txn_ids = alerts_df["txn_id"].unique()
    details = {}

    # Use ThreadPoolExecutor to speed up I/O-bound calls
    with ThreadPoolExecutor(max_workers=10) as executor:
        future_to_id = {executor.submit(fetch_transaction_detail, tid): tid for tid in txn_ids}
        for future in as_completed(future_to_id):
            tid = future_to_id[future]
            details[tid] = future.result()

    # Merge amount/currency/timestamp into alerts
    alerts_df["amount"] = alerts_df["txn_id"].map(lambda x: details.get(x, {}).get("amount"))
    alerts_df["currency"] = alerts_df["txn_id"].map(lambda x: details.get(x, {}).get("currency", "GHS"))
    alerts_df["timestamp"] = alerts_df["txn_id"].map(lambda x: details.get(x, {}).get("timestamp"))
    alerts_df["timestamp"] = pd.to_datetime(alerts_df["timestamp"], errors="coerce")
    return alerts_df

def load_data():
    # 1) Fetch alerts (limit 500 for a richer view)
    alerts_df, total_alerts = fetch_alerts(limit=500)
    # 2) Enrich with transaction details
    alerts_df = enrich_alerts_with_transactions(alerts_df)

    # 3) For the old fixtures, we no longer load them.
    # Return dummy empty dataframes for compatibility with other pages.
    customers_df = pd.DataFrame()
    transactions_df = pd.DataFrame()
    return customers_df, transactions_df, alerts_df, total_alerts

customers_df, transactions_df, alerts_df, TOTAL_ALERTS = load_data()

# ------------------- HELPER: risk category -------------------
def risk_category(score):
    if score is None:
        return "Unassigned"
    if score >= 0.7:
        return "Fraud"
    elif score >= 0.3:
        return "Unassigned"
    else:
        return "Valid"

# ------------------- DASHBOARD PAGE -------------------
if page == "Dashboard":
    st.title("🛡️ AML & Fraud Monitoring Dashboard")
    st.caption("Real-time data from AML Gateway API | Alert‑centric view")

    # --- KPI Cards using real data ---
    total_alerts = TOTAL_ALERTS if not alerts_df.empty else 0
    high_risk_alerts = len(alerts_df[alerts_df["risk_score"] >= 0.7]) if not alerts_df.empty else 0
    unique_customers = alerts_df["customer_id"].nunique() if not alerts_df.empty else 0
    total_amount = alerts_df["amount"].sum() if not alerts_df.empty and "amount" in alerts_df.columns else 0

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Alerts Received", f"{total_alerts:,}")
    col2.metric("High‑Risk Alerts", high_risk_alerts, "🔥", delta_color="inverse")
    col3.metric("Unique Customers", f"{unique_customers:,}")
    col4.metric("Total Alert Amount", f"₵{total_amount:,.0f}" if total_amount else "N/A")

    # --- Main row: Recent Activity, Hourly Bar, Pie ---
    left_col, center_col, right_col = st.columns([1.2, 2.5, 1.2])

    with left_col:
        st.subheader("Recent Activity")
        # Number of alerts in the last 24h (if timestamp exists)
        if not alerts_df.empty and "timestamp" in alerts_df.columns:
            now = pd.Timestamp.now(tz=None)
            recent = alerts_df[alerts_df["timestamp"] >= now - pd.Timedelta(days=1)]
            st.metric("Today", len(recent))
            high_today = len(recent[recent["risk_score"] >= 0.7])
            st.metric("High‑Risk Today", high_today, "🔥")
        else:
            st.metric("Today", "N/A")
            st.metric("High‑Risk Today", "N/A")

    with center_col:
        st.subheader("Alerts by Hour & Risk Category")
        if not alerts_df.empty and "timestamp" in alerts_df.columns:
            alerts_df["hour"] = alerts_df["timestamp"].dt.hour
            alerts_df["risk_cat"] = alerts_df["risk_score"].apply(risk_category)
            hourly = alerts_df.groupby(["hour", "risk_cat"]).size().unstack(fill_value=0)
            # Ensure all expected columns
            for cat in ["Valid", "Fraud", "Unassigned"]:
                if cat not in hourly.columns:
                    hourly[cat] = 0
            hourly = hourly.reset_index().melt(id_vars="hour", var_name="Category", value_name="Count")
            fig_bar = px.bar(
                hourly, x="hour", y="Count", color="Category",
                color_discrete_map={"Valid": "#f5a623", "Fraud": "#ef553b", "Unassigned": "#a3bffa"},
                barmode="stack", title="Valid vs Fraud vs Unassigned"
            )
            fig_bar.update_layout(template="plotly_dark", plot_bgcolor="#1e2937",
                                  paper_bgcolor="#1e2937", height=380)
            st.plotly_chart(fig_bar, use_container_width=True)
        else:
            st.info("Chart will appear once transaction timestamps are available.")

    with right_col:
        st.subheader("Today – Verification")
        if not alerts_df.empty and "risk_cat" in locals():
            today_counts = recent["risk_cat"].value_counts()
            labels = ["Verified as valid", "Confirmed as fraudulent", "Unassigned"]
            values = [
                today_counts.get("Valid", 0),
                today_counts.get("Fraud", 0),
                today_counts.get("Unassigned", 0)
            ]
            fig_pie = go.Figure(data=[go.Pie(
                labels=labels, values=values, hole=0.65,
                marker_colors=["#f5a623", "#ef553b", "#64748b"]
            )])
            fig_pie.update_layout(template="plotly_dark", margin=dict(t=0,b=0,l=0,r=0), height=300)
            st.plotly_chart(fig_pie, use_container_width=True)
        else:
            st.info("No data for pie chart.")

    # --- Tabs: Alert Details, Investigations, Risk Monitoring ---
    tab1, tab2, tab3 = st.tabs(["Unusual Transaction Alerts", "Ongoing Investigations", "Risk Monitoring"])

    with tab1:
        st.subheader("High‑Risk Alerts (risk ≥ 0.7)")
        if not alerts_df.empty:
            high_alerts = alerts_df[alerts_df["risk_score"] >= 0.7].head(10)
            for _, row in high_alerts.iterrows():
                customer = row.get("customer_id", "Unknown")
                amount = row.get("amount", "N/A")
                txn = row.get("txn_id", "")
                st.markdown(f"""
                <div class="alert-card">
                    <strong>⚠️ {customer}</strong> – Txn {txn}<br>
                    Amount: ₵{amount:,.2f} | Risk Score: {row['risk_score']:.2f}
                </div>
                """, unsafe_allow_html=True)
        else:
            st.info("No high‑risk alerts found.")

    with tab2:
        st.subheader("Ongoing Investigation")
        # Show alerts with status that suggests investigation (e.g., "open", "investigating")
        if not alerts_df.empty and "status" in alerts_df.columns:
            investigating = alerts_df[alerts_df["status"].isin(["open", "investigating"])]
            if not investigating.empty:
                st.dataframe(investigating[["alert_id", "customer_id", "txn_id", "risk_score", "status"]],
                             use_container_width=True, hide_index=True)
            else:
                st.info("No open investigations.")
        else:
            st.info("No status field available.")

    with tab3:
        st.subheader("Synthetic Identities – Risk Alerts (Demo)")
        st.warning("This section relies on synthetic identity endpoints not yet exposed by the API. Displaying placeholder.")
        risk_data = pd.DataFrame({
            "Risk Category": ["Low risk", "Medium risk", "High risk"],
            "Transactions": [98, 8, 4]
        })
        fig_risk = px.bar(risk_data, x="Transactions", y="Risk Category", orientation='h',
                          color="Risk Category", color_discrete_sequence=["#ec4899", "#f43f5e", "#be123c"])
        fig_risk.update_layout(template="plotly_dark", height=280)
        st.plotly_chart(fig_risk, use_container_width=True)

        st.subheader("Transaction Summary (by Country) – Demo")
        dates = pd.date_range(start="2026-04-15", periods=7, freq='D')
        area_data = pd.DataFrame({
            "Date": dates,
            "US": [320, 180, 250, 380, 450, 390, 480],
            "Sweden": [150, 90, 220, 180, 300, 420, 490],
            "France": [280, 120, 90, 210, 340, 280, 310],
            "India": [90, 70, 110, 250, 400, 370, 460]
        })
        fig_area = px.area(area_data, x="Date", y=["US","Sweden","France","India"],
                           color_discrete_sequence=px.colors.sequential.Plasma_r)
        fig_area.update_layout(template="plotly_dark", height=340)
        st.plotly_chart(fig_area, use_container_width=True)

# ------------------- OTHER PAGES (adjusted) -------------------
elif page == "Customers":
    st.subheader("Customer Directory")
    if not alerts_df.empty:
        # Show distinct customers seen in alerts
        cust_info = alerts_df[["customer_id"]].drop_duplicates()
        st.dataframe(cust_info, use_container_width=True, height=700)
    else:
        st.info("No customer data available from API yet.")

elif page == "Transactions":
    st.subheader("Transactions (from Alerts)")
    if not alerts_df.empty:
        tx_columns = ["txn_id", "customer_id", "amount", "currency", "timestamp", "risk_score"]
        available = [c for c in tx_columns if c in alerts_df.columns]
        st.dataframe(alerts_df[available], use_container_width=True, height=700)
    else:
        st.info("No transaction data.")

elif page == "Alerts":
    st.subheader("Alert Queue")
    if not alerts_df.empty:
        st.dataframe(alerts_df, use_container_width=True, height=500)
    else:
        st.info("No alerts fetched.")

    st.subheader("SAR Narratives (AI Generated)")
    model_choice = st.selectbox("OpenAI Model", ["gpt-4o", "gpt-4-turbo", "gpt-3.5-turbo"], index=0)
    if st.button("Generate New SAR Narrative", type="primary"):
        with st.spinner("Generating professional SAR narrative with OpenAI..."):
            try:
                import openai
                openai.api_key = OPENAI_API_KEY
                if not alerts_df.empty:
                    sample = alerts_df.iloc[0]
                    customer = sample.get("customer_id", "Unknown")
                    risk = sample.get("risk_score", 0.92)
                else:
                    customer = "Unknown"
                    risk = 0.92
                prompt = f"""You are a senior AML compliance officer. Generate a formal Suspicious Activity Report (SAR) narrative.
Customer: {customer}
Risk Score: {risk}
Alert Type: Multiple rapid high-value transfers"""
                response = openai.chat.completions.create(
                    model=model_choice,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.7
                )
                st.success("SAR Generated!")
                st.markdown(response.choices[0].message.content)
            except Exception as e:
                st.error(f"OpenAI error: {e}")

elif page == "Screening":
    st.subheader("Screening Results")
    st.info("Screening data not yet integrated. Showing placeholder.")
    st.dataframe(customers_df, use_container_width=True)

elif page == "Reports":
    st.subheader("Generated Reports")
    reports = pd.DataFrame([
        {"Report Name": "SAR-2026-04-001", "Type": "SAR", "Generated Date": "2026-04-23", "Status": "Draft"},
        {"Report Name": "CTR-Q2-2026", "Type": "CTR", "Generated Date": "2026-04-20", "Status": "Submitted"},
    ])
    st.dataframe(reports, use_container_width=True)

# ------------------- FOOTER -------------------
st.caption(f"Last updated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | Connected to {BASE_URL} | Live Alerts: {TOTAL_ALERTS}")
if st.button("🔄 Refresh All Data"):
    st.cache_data.clear()
    st.rerun()
