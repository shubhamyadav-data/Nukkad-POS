"""
Owner's reports screen. Run with:

    streamlit run dashboard_app.py --server.address localhost --server.port 8504

The dashboard stays on the billing computer by default. See README.md
before enabling access from another device.
"""

import base64
import html
import hmac
import os
from datetime import date, timedelta
from pathlib import Path

import streamlit as st
import pandas as pd
from dotenv import load_dotenv

from logging_setup import configure_logging
from business import get_business_profile
from config import BASE_DIR, LOGO_PATH, SHOP_NAME
from db import init_db
from dashboard_settings import is_valid_dashboard_password, read_settings, save_settings
from reports import get_order_items, get_orders, get_today_summary

load_dotenv()
configure_logging()
logo_exists = LOGO_PATH.is_file()
page_icon = str(LOGO_PATH) if logo_exists else "☕"
st.set_page_config(page_title=f"{SHOP_NAME} | Owner Dashboard", page_icon=page_icon, layout="wide")


def require_dashboard_password():
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if not is_valid_dashboard_password(password):
        return

    if st.session_state.get("dashboard_authenticated"):
        return

    with st.form("dashboard_login"):
        entered_password = st.text_input(
            "Dashboard password",
            type="password",
            autocomplete="off",
        )
        submitted = st.form_submit_button("Unlock dashboard")

    if submitted:
        if hmac.compare_digest(entered_password.encode("utf-8"), password.encode("utf-8")):
            st.session_state["dashboard_authenticated"] = True
            st.rerun()
        else:
            st.error("Incorrect password.")
    st.stop()


require_dashboard_password()
init_db()  # harmless if pos_app.py already ran this — see db.py
business_profile = get_business_profile()
dashboard_name = business_profile["name"] or SHOP_NAME
dashboard_logo_path = Path(business_profile["logo_path"])
dashboard_logo_exists = dashboard_logo_path.is_file()
LOGO_DATA = (
    base64.b64encode(dashboard_logo_path.read_bytes()).decode("ascii")
    if dashboard_logo_exists else ""
)
logo_markup = (
    f'<img src="data:image/png;base64,{LOGO_DATA}" alt="{html.escape(dashboard_name)} logo">'
    if LOGO_DATA else ""
)


def owner_settings_sidebar():
    saved_settings = read_settings(BASE_DIR / ".env")
    saved_message = st.session_state.pop("dashboard_settings_feedback", None)
    if saved_message:
        st.sidebar.success(saved_message)

    with st.sidebar.expander(
        "Owner settings",
        expanded=not saved_settings["password_configured"],
    ):
        if not saved_settings["password_configured"]:
            st.warning(
                "First-time setup: set a dashboard password here to protect sales reports. "
                "Until then, anyone who can reach this dashboard can view them."
            )
        st.caption("Settings are saved locally in .env. The bot token is never shown here.")
        token_status = "configured" if saved_settings["telegram_token_configured"] else "not configured"
        st.caption(f"Telegram bot token: {token_status}")

        form_version = st.session_state.get("dashboard_settings_form_version", 0)
        with st.form(f"dashboard_owner_settings_{form_version}"):
            new_password = st.text_input(
                "New dashboard password",
                type="password",
                autocomplete="off",
                help="Leave blank to keep the current password.",
                key=f"dashboard_new_password_{form_version}",
            )
            password_confirmation = st.text_input(
                "Confirm new dashboard password",
                type="password",
                autocomplete="off",
                key=f"dashboard_confirm_password_{form_version}",
            )
            new_bot_token = st.text_input(
                "New Telegram bot token",
                type="password",
                autocomplete="off",
                placeholder="Leave blank to keep the saved token",
                key=f"dashboard_new_bot_token_{form_version}",
            )
            remove_bot_token = st.checkbox(
                "Remove saved Telegram token",
                key=f"dashboard_remove_bot_token_{form_version}",
            )
            allowed_user_ids = st.text_input(
                "Allowed Telegram user IDs",
                value=saved_settings["allowed_user_ids"],
                help="Use numeric IDs separated by commas. Leave blank to disable bot access.",
                key=f"dashboard_allowed_user_ids_{form_version}",
            )
            daily_report_time = st.text_input(
                "Daily report time (IST, 24-hour HH:MM)",
                value=saved_settings["daily_report_time"],
                key=f"dashboard_daily_report_time_{form_version}",
            )
            submitted = st.form_submit_button("Save settings")

        if submitted:
            if new_password and new_password != password_confirmation:
                st.error("The new dashboard passwords do not match.")
                return
            try:
                telegram_changed = save_settings(
                    BASE_DIR / ".env",
                    new_password=new_password,
                    new_bot_token=new_bot_token,
                    remove_bot_token=remove_bot_token,
                    allowed_user_ids=allowed_user_ids,
                    daily_report_time=daily_report_time,
                )
            except (OSError, ValueError) as error:
                st.error(f"Settings were not saved: {error}")
            else:
                if new_password.strip():
                    os.environ["DASHBOARD_PASSWORD"] = new_password.strip()
                    st.session_state["dashboard_authenticated"] = True
                os.environ["TELEGRAM_ALLOWED_USER_IDS"] = allowed_user_ids.strip()
                os.environ["DAILY_REPORT_TIME"] = daily_report_time.strip()
                if remove_bot_token:
                    os.environ["TELEGRAM_BOT_TOKEN"] = ""
                elif new_bot_token.strip():
                    os.environ["TELEGRAM_BOT_TOKEN"] = new_bot_token.strip()
                st.session_state["dashboard_settings_form_version"] = form_version + 1
                st.session_state["dashboard_settings_feedback"] = (
                    "Settings saved. Stop and restart the Telegram bot for Telegram changes to take effect."
                    if telegram_changed else "Settings saved."
                )
                st.rerun()

    if saved_settings["password_configured"] and st.session_state.get("dashboard_authenticated"):
        if st.sidebar.button("Log out", key="dashboard_logout"):
            st.session_state.pop("dashboard_authenticated", None)
            st.rerun()


owner_settings_sidebar()

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800;900&display=swap');
    :root { --ink: #19312a; --red: #ad2f2f; --cream: #f7f5ef; --line: #e7e1d5; }
    .stApp { background: var(--cream); }
    .block-container { max-width: 1500px; padding: 1rem 2rem 2rem; }
    body, p, span, label, div { font-family: 'DM Sans', sans-serif; }
    h1, h2, h3 { color: var(--ink) !important; font-weight: 900 !important; }
    .dashboard-header { box-sizing: border-box; width: 100%; min-width: 0; background: var(--ink); color: white; border-radius: 16px; padding: 20px 24px; display: flex; align-items: center; gap: 20px; box-shadow: 0 8px 20px rgba(25,49,42,.14); }
    .dashboard-header img { flex: 0 0 180px; width: 180px; height: 180px; object-fit: contain; border-radius: 14px; background: white; }
    .dashboard-header > div { flex: 1 1 0; min-width: 0; }
    .dashboard-header h1 { color: white !important; margin: 0; font-size: 2.25rem; line-height: 1.05; overflow-wrap: anywhere; }
    .dashboard-header p { color: #dce5df; margin: 7px 0 0; font-size: .84rem; }
    .welcome-banner { color: var(--ink); font-size: 1.45rem; font-weight: 900; margin: 12px 2px 4px; }
    .dashboard-rule { height: 1px; background: var(--line); margin: 10px 0 14px; }
    .section-break { height: 2px; background: var(--ink); opacity: .7; margin: 14px 0 10px; border-radius: 2px; }
    .footer-love { color: #ad2f2f; font-size: .95rem; font-weight: 800; text-align: center; margin: 4px 0 0; }
    .footer-love span { color: #c62828; font-size: 1.15rem; }
    .footer-brand { color: var(--ink); font-size: 1.2rem; font-weight: 900; text-align: center; margin: 0 0 4px; }
    .footer-divider { height: 1px; background: var(--line); margin: 4px 0 8px; }
    .top-product-box { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 14px 0 2px; padding: 14px 16px; border: 1px solid #d8c8ae; border-left: 6px solid var(--red); border-radius: 12px; background: #fffdf9; color: var(--ink); box-shadow: 0 4px 12px rgba(25,49,42,.07); }
    .top-product-box span { font-size: .9rem; font-weight: 700; color: #68736d; }
    .top-product-box strong { font-size: 1.15rem; font-weight: 900; color: var(--ink); text-align: right; }
    [data-testid="stMetric"] { background: #fffdf9; border: 1px solid var(--line); border-radius: 14px; padding: 15px 16px; box-shadow: 0 4px 12px rgba(25,49,42,.07); }
    [data-testid="stMetricLabel"] { color: #68736d !important; font-weight: 700; }
    [data-testid="stMetricValue"] { color: var(--ink) !important; font-weight: 900; }
    [data-testid="stDataFrame"] { border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
    @media (max-width: 1000px) {
        .dashboard-header { padding: 14px 16px; gap: 14px; }
        .dashboard-header img { flex-basis: 120px; width: 120px; height: 120px; }
        .dashboard-header h1 { font-size: 1.7rem; }
        .dashboard-header p { font-size: .76rem; line-height: 1.2; }
    }
    @media (max-width: 700px) {
        header[data-testid="stHeader"] { background: var(--cream); }
        button[data-testid="stExpandSidebarButton"] {
            position: relative !important;
            z-index: 1000001 !important;
            color: var(--ink) !important;
        }
        button[data-testid="stExpandSidebarButton"] [data-testid="stIconMaterial"] {
            color: var(--ink) !important;
        }
        .block-container { padding: 56px .75rem 1.5rem !important; }
        h1 { font-size: 1.65rem !important; }
        h2 { font-size: 1.3rem !important; }
        h3 { font-size: 1.1rem !important; }
        [data-testid="stMetric"] { padding: 12px; }
        [data-testid="stMetricValue"] { font-size: 1.25rem; }
        [data-testid="stMetricLabel"] { font-size: .78rem; }
        [data-testid="stDataFrame"] { font-size: .75rem; }
        .dashboard-header { padding: 14px 16px; }
        .dashboard-header img { flex-basis: 104px; width: 104px; height: 104px; }
        .dashboard-header h1 { font-size: 1.55rem; line-height: 1; }
        .dashboard-header p { font-size: .76rem; line-height: 1.2; }
    }
</style>
""", unsafe_allow_html=True)

st.markdown(f"""
<div class="dashboard-header">
    {logo_markup}
    <div>
        <h1>{html.escape(dashboard_name)}</h1>
        <p>Owner Dashboard | Sales &amp; Reports | Live Overview</p>
    </div>
</div>
""", unsafe_allow_html=True)

st.markdown('<div class="welcome-banner">Sales Overview</div>', unsafe_allow_html=True)
st.markdown('<div class="dashboard-rule"></div>', unsafe_allow_html=True)

include_demo = False


# =========================================================
# TODAY AT A GLANCE
# =========================================================

today_date = date.today()
today_label = f"{today_date.day:02d}/{today_date.month:02d}/{today_date.year}"
st.subheader(f"📊 Today • {today_label}")

today = get_today_summary(include_demo=include_demo)
col1, col2, col3, col4 = st.columns(4)
col1.metric("🧾 Bills today", today["bills"])
col2.metric("💰 Sales today", f"₹{today['sales']:,.2f}")
col3.metric("🧮 GST collected", f"₹{today['tax']:,.2f}")
col4.metric("📈 Average bill", f"₹{today['average_bill']:,.2f}")

today_products = get_order_items(today_date, include_demo=include_demo).head(1)
if today_products.empty:
    st.markdown('<div class="top-product-box"><span>🏆 Most ordered today</span><strong>No products sold yet</strong></div>', unsafe_allow_html=True)
else:
    st.markdown(
        f"<div class=\"top-product-box\"><span>🏆 Most ordered today</span><strong>{html.escape(str(today_products.iloc[0]['product_name']))}</strong></div>",
        unsafe_allow_html=True,
    )

st.divider()


# =========================================================
# ALL-TIME METRICS
# =========================================================

orders = get_orders(include_demo=include_demo)

if orders.empty:
    total_sales = total_orders = average_bill = gst_collected = 0
else:
    total_sales = orders["total"].sum()
    total_orders = len(orders)
    average_bill = total_sales / total_orders
    gst_collected = orders["cgst"].sum() + orders["sgst"].sum()

st.subheader("🍽️ Ordered products")
product_period = st.selectbox(
    "Product period",
    ["Today", "Yesterday", "Last 7 days", "Last 30 days", "All time"],
    key="product_period",
)
if product_period == "Today":
    product_orders = get_order_items(today_date, include_demo=include_demo)
elif product_period == "Yesterday":
    product_orders = get_order_items(today_date - timedelta(days=1), include_demo=include_demo)
elif product_period == "Last 7 days":
    product_orders = get_order_items(start_date=today_date - timedelta(days=6), include_demo=include_demo)
elif product_period == "Last 30 days":
    product_orders = get_order_items(start_date=today_date - timedelta(days=29), include_demo=include_demo)
else:
    product_orders = get_order_items(include_demo=include_demo)

st.markdown(f"**Top products | {product_period}**")
product_table = product_orders.head(5).rename(columns={
        "product_name": "Product",
        "quantity_sold": "Qty",
        "revenue": "Sales",
    })
if product_table.empty:
    st.info(f"No products sold for {product_period.lower()}.")
else:
    st.dataframe(product_table, use_container_width=True, hide_index=True)

st.divider()


# =========================================================
# PERIOD FILTER
# =========================================================

st.subheader("🗓️ View period")
period_options = ["Today", "Yesterday", "Last 7 days", "Last 30 days", "All time"]
selected_period = st.selectbox("Choose a period", period_options, label_visibility="collapsed")

order_dates = pd.to_datetime(orders["order_date"]).dt.date if not orders.empty else pd.Series(dtype="object")
if selected_period == "Today":
    period_orders = orders[order_dates == today_date]
elif selected_period == "Yesterday":
    period_orders = orders[order_dates == today_date - timedelta(days=1)]
elif selected_period == "Last 7 days":
    period_orders = orders[order_dates >= today_date - timedelta(days=6)]
elif selected_period == "Last 30 days":
    period_orders = orders[order_dates >= today_date - timedelta(days=29)]
else:
    period_orders = orders


# =========================================================
# RECENT ORDERS
# =========================================================

st.subheader(f"🧾 Orders | {selected_period}")

if period_orders.empty:
    st.info(f"No orders found for {selected_period.lower()}.")
else:
    recent_orders = period_orders.head(10).rename(columns={
        "invoice_number": "Invoice",
        "order_date": "Date",
        "order_type": "Type",
        "subtotal": "Taxable value",
        "discount": "Discount",
        "cgst": "CGST",
        "sgst": "SGST",
        "round_off": "Round off",
        "total": "Total",
        "payment_method": "Payment",
    })
    st.dataframe(recent_orders, use_container_width=True, hide_index=True)


# =========================================================
# REPORTS
# =========================================================

st.subheader("📈 Reports")
if period_orders.empty:
    st.info(f"No payment data found for {selected_period.lower()}.")
else:
    payment_summary = (
        period_orders.groupby("payment_method")["total"].sum().reindex(["Cash", "UPI", "Card"], fill_value=0)
    )
    payment_columns = st.columns(3)
    for payment_column, payment_name in zip(payment_columns, payment_summary.index):
        payment_column.metric(payment_name, f"₹{payment_summary[payment_name]:,.2f}")
    st.caption(f"Payment collection for {selected_period.lower()}")

st.markdown('<div class="section-break"></div>', unsafe_allow_html=True)
st.subheader("📚 All time")
col1, col2, col3, col4 = st.columns(4)
col1.metric("💰 Total sales", f"₹{total_sales:,.2f}")
col2.metric("🧾 Total orders", total_orders)
col3.metric("📈 Average bill", f"₹{average_bill:,.2f}")
col4.metric("🧮 GST collected", f"₹{gst_collected:,.2f}")

st.markdown(
    f'<div class="footer-brand">{html.escape(dashboard_name)} !! Owner Dashboard !!</div>',
    unsafe_allow_html=True,
)
st.markdown('<div class="footer-divider"></div>', unsafe_allow_html=True)
st.markdown('<div class="footer-love">Made with <span>♥</span> LOVE &amp; Care</div>', unsafe_allow_html=True)