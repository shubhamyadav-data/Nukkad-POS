"""
Counter billing screen. Run with:

    streamlit run pos_app.py

This file's only job is the UI and the cart in session state. All
pricing math and all database writes happen in billing.py — if you ever
need to change how GST is calculated, that's the only file to touch.
"""

import base64
import html
import logging
from datetime import datetime
from pathlib import Path
import streamlit as st

from logging_setup import configure_logging
from business import get_business_profile
from db import init_db, seed_menu_if_empty
from billing import get_products, price_cart, save_order
from menu_display import category_icon, tab_rows
from pdf_receipt import create_receipt_pdf, receipt_pdf_path
import printing

configure_logging()
logger = logging.getLogger(__name__)

# Safe to call on every launch — only ever adds missing tables/columns
# or seeds the menu once, never touches existing orders.
# Done once per server run, not on every tap. (A flag on the db module is used rather than
# st.cache_resource: older Streamlit versions refuse any cached call before set_page_config.)
import db as _db_module
if not getattr(_db_module, "_pos_ready", False):
    init_db()
    seed_menu_if_empty()
    _db_module._pos_ready = True

# Business name / GSTIN / logo come from Settings > Business Settings
# (config.py values until the owner changes them).
business_profile = get_business_profile()
SHOP_NAME = html.escape(business_profile["name"])
GSTIN = html.escape(business_profile["gstin"]) or "—"
LOGO_PATH = Path(business_profile["logo_path"])

# =========================================================
# PAGE  (this must stay the first Streamlit command in the file)
# =========================================================

st.set_page_config(
    page_title=f"{business_profile['name']} POS",
    page_icon=str(LOGO_PATH),
    layout="wide",
    initial_sidebar_state="collapsed",
)


@st.cache_data(show_spinner=False)
def header_logo_data(path: str, modified_time: float) -> str:
    """
    The header shows the logo at 72px, so send a 144px copy (sharp on high-DPI
    screens) instead of the full-size file. The full 768 KB logo used to be sent
    to the browser again on every tap. Bills still use the full-size logo.
    """
    from io import BytesIO
    from PIL import Image
    with Image.open(path) as image:
        image = image.convert("RGBA")
        image.thumbnail((144, 144))
        buffer = BytesIO()
        image.save(buffer, format="PNG", optimize=True)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


@st.cache_data(ttl=20, show_spinner=False)
def printer_status(printer_name: str) -> dict:
    """Asked at most every 20 seconds (and never for longer than 2), so taps stay fast."""
    return printing.get_printer_status(printer_name)


LOGO_DATA = header_logo_data(str(LOGO_PATH), LOGO_PATH.stat().st_mtime)

PRINTER_DOT_COLORS = {"ok": "#2e9d57", "warn": "#e0a100", "bad": "#d33a3a", "off": "#8a938e"}
saved_printer = printing.get_printer_settings()
if st.session_state.get("view", "pos") == "pos":
    printer_info = printer_status(saved_printer["printer"])
else:
    printer_info = {"level": "off", "title": "", "detail": ""}


# =========================================================
# STYLE — warm café palette, clear active states, and large touch targets
# =========================================================

st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&display=swap');
    :root { --ink: #19312a; --muted: #68736d; --red: #ad2f2f; --cream: #f7f5ef; --line: #e7e1d5; }
    header[data-testid="stHeader"] { display: none; }
    .stApp { background: var(--cream) !important; }
    .block-container { padding: .7rem 1.4rem 1.4rem !important; max-width: 1500px; }
    [data-testid="stVerticalBlock"] { gap: 0.55rem !important; }
    .element-container { margin-bottom: 0 !important; }
    body, p, span, label, div { color: var(--ink); font-family: 'DM Sans', sans-serif; }

    .pos-header { background: var(--ink); padding: 13px 24px; border-radius: 14px; margin-bottom: 14px; min-height: 72px; box-shadow: 0 8px 20px rgba(25,49,42,.12); display: flex; align-items: center; position: relative; }
    .pos-brand { display: flex; align-items: center; gap: 14px; }
    .pos-brand img { width: 72px; height: 72px; object-fit: contain; border-radius: 10px; background: #fff; }
    .pos-title { font-size: 25px; font-weight: 800; margin: 0; color: #fff !important; letter-spacing: .2px; }
    .pos-subtitle { font-size: 13px; color: #dce5df !important; margin-top: 3px; }
    .header-details { display: flex; align-items: center; gap: 24px; color: #fff !important; text-align: right; position: absolute; top: 18px; right: 24px; }
    .header-detail-label { display: block; color: #aebeb5 !important; font-size: 11px; margin-bottom: 3px; }
    .header-detail-value { display: block; color: #fff !important; font-size: 13px; font-weight: 700; }
    .sync-status { color: #9ac9a5 !important; font-size: 12px; white-space: nowrap; }
    .section-heading, .section-heading p { color: #081812 !important; font-size: 21px; font-weight: 900 !important; margin: 10px 0 7px; }
    .section-note { color: var(--muted); font-size: 12px; margin: -4px 0 7px; }

    div.stButton > button { border-radius: 12px; min-height: 44px; font-weight: 700; font-size: 15px; border: 1px solid var(--line) !important; background: #fffdf9 !important; color: var(--ink) !important; box-shadow: 0 2px 5px rgba(25,49,42,.05); transition: .15s ease; }
    div.stButton > button p { color: var(--ink) !important; }
    div.stButton > button:hover { border-color: var(--red) !important; color: var(--red) !important; transform: translateY(-1px); }
    div.stButton > button[kind="primary"] { background: var(--red) !important; border-color: var(--red) !important; color: white !important; box-shadow: 0 5px 12px rgba(173,47,47,.2); }
    div.stButton > button[kind="primary"] p { color: white !important; }
    div.stButton > button[kind="primary"]:hover { background: #922525 !important; color: white !important; }
    .category-area div.stButton > button { min-height: 52px; font-size: 15px; border-radius: 13px; background: #19312a !important; border-color: #19312a !important; color: #fff !important; box-shadow: 0 4px 10px rgba(25,49,42,.16); }
    .category-area div.stButton > button p { color: #fff !important; font-weight: 800; }
    .category-area div.stButton > button:hover { background: #10261f !important; border-color: #10261f !important; }
    .category-area div.stButton > button[kind="primary"] { background: var(--red) !important; border-color: var(--red) !important; }
    /* One real button per item: the whole tile is clickable. Name and price in large text. */
    [class*="st-key-product_"] div.stButton > button { height: 104px; min-height: 104px; border-radius: 16px; padding: 10px 14px; white-space: pre-line; line-height: 1.35; background: #fffdf9 !important; border: 2px solid #d8c8ae !important; box-shadow: 0 3px 8px rgba(25,49,42,.08); }
    [class*="st-key-product_"] div.stButton > button p { color: #10261f !important; font-size: 18px !important; font-weight: 700 !important; text-align: center; white-space: normal !important; overflow: visible !important; text-overflow: clip !important; }
    [class*="st-key-product_"] div.stButton > button p::first-line { font-size: 21px; font-weight: 900; }
    [class*="st-key-product_"] div.stButton > button:hover { border-color: var(--red) !important; background: #fff8f5 !important; }
    [class*="st-key-product_"] div.stButton > button[kind="primary"] { background: var(--red) !important; border-color: var(--red) !important; }
    [class*="st-key-product_"] div.stButton > button[kind="primary"] p { color: #fff !important; }
    [class*="st-key-product_"] div.stButton > button:disabled { opacity: 1; background: #f2eee5 !important; border: 2px dashed #c8bda9 !important; }
    [class*="st-key-product_"] div.stButton > button:disabled p { color: var(--muted) !important; }
    [class*="st-key-quantity-"] div.stButton > button { height: 38px; min-height: 38px; padding: 0; font-size: 14px; border-radius: 9px; }

    .cart-box { background: #fffdf9; border-radius: 16px; padding: 18px; border: 1px solid var(--line); box-shadow: 0 8px 20px rgba(25,49,42,.08); }
    .cart-title { font-size: 21px; font-weight: 900; margin-bottom: 8px; color: var(--ink) !important; white-space: nowrap; }
    .cart-item-name { font-size: 17px; font-weight: 900; color: var(--ink) !important; margin-top: 7px; }
    .cart-item-detail { font-size: 13px; color: var(--muted) !important; margin-top: 4px; }
    .cart-item-total { font-size: 16px; font-weight: 900; color: var(--ink) !important; text-align: right; margin-top: 17px; }
    .cart-controls [data-testid="column"] { padding: 0 !important; }
        .cart-controls div.stButton > button { height: 38px; min-height: 38px; padding: 0; border-radius: 50%; font-size: 19px; background: #f1f1ed !important; }
        .cart-controls div.stButton > button:hover { background: #e2e2dc !important; }
        .clear-order div.stButton > button { min-height: 40px; font-size: 13px; border-radius: 12px; color: var(--red) !important; font-weight: 800; white-space: nowrap; }
    [class*="st-key-payment-"] div.stButton > button { height: 88px; min-height: 88px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 4px; font-size: 20px; padding: 8px 4px; border-radius: 18px; }
    [class*="st-key-payment-"] div.stButton > button::before { content: ""; display: block; width: 27px; height: 24px; background-repeat: no-repeat; background-position: center; background-size: contain; }
    [class*="st-key-payment-cash"] button::before { background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 24' fill='none' stroke='currentColor' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Crect x='2' y='4' width='28' height='16' rx='2'/%3E%3Cpath d='M2 8h28M2 16h28M16 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5Z'/%3E%3C/svg%3E"); }
    [class*="st-key-payment-upi"] button::before { background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 24' fill='none' stroke='currentColor' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m8 4 8 8-8 8M16 4l8 8-8 8'/%3E%3Cpath d='M3 12h4M25 12h4'/%3E%3C/svg%3E"); }
    [class*="st-key-payment-card"] button::before { background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 24' fill='none' stroke='currentColor' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Crect x='2' y='4' width='28' height='16' rx='2'/%3E%3Cpath d='M2 9h28M7 15h7'/%3E%3C/svg%3E"); }
    [class*="st-key-payment-"] button::before, [class*="st-key-generate-bill"] button::before { display: none !important; }
    [class*="st-key-generate-bill"] button { min-height: 88px; height: 88px; font-size: 21px; border-radius: 18px; }
    .payment-title { font-weight: 900; font-size: 20px; margin-top: 14px; margin-bottom: 8px; color: var(--ink) !important; }
    .summary-line { display: flex; justify-content: space-between; color: var(--muted); font-size: 13px; margin: 5px 0; }
    .summary-line strong { color: var(--ink) !important; }
    .total-box { background: var(--ink); color: white !important; padding: 13px 16px; border-radius: 12px; margin-top: 9px; display: flex; align-items: center; justify-content: space-between; }
    .total-label { font-size: 14px; color: #dce5df !important; font-weight: 700; }
    .total-value { font-size: 27px; font-weight: 800; color: white !important; }
    .success-box { background: #e7f2eb; border: 1px solid #85ad92; padding: 14px; border-radius: 12px; margin-top: 10px; color: var(--ink) !important; }
    .error-box { background: #fff0ed; border: 1px solid var(--red); padding: 14px; border-radius: 12px; margin-top: 10px; color: #8e2222 !important; font-weight: 600; }
    [data-testid="column"]:has(.cart-title) { background: #fffdf9; border: 1px solid var(--line); border-radius: 16px; padding: 18px; box-shadow: 0 8px 20px rgba(25,49,42,.08); }
    [data-testid="stRadio"] label { font-weight: 600; }
    footer { visibility: hidden; }

    /* Header: brand + details on the left, ⚙ | 🖨 icons on the right, all on one dark card.
       Built from st.columns so it behaves the same on every Streamlit version; the row is
       picked out by the invisible .pos-header-flag inside its first column. */
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) { background: var(--ink); border-radius: 14px; box-shadow: 0 8px 20px rgba(25,49,42,.12); padding: 13px 20px 13px 24px; margin-bottom: 14px; min-height: 98px; gap: 0 !important; flex-wrap: nowrap !important; align-items: center !important; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) > div { min-width: 0 !important; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) > div:first-child { flex: 1 1 auto !important; width: auto !important; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) > div:last-child { flex: 0 0 128px !important; width: 128px !important; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) .pos-header { background: transparent; box-shadow: none; padding: 0; margin: 0; min-height: 0; justify-content: space-between; gap: 24px; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) .header-details { position: static; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) > div { margin-top: 0 !important; margin-bottom: 0 !important; }
    @media (max-width: 640px) { [data-testid="stHorizontalBlock"]:has(.pos-header-flag) { padding: 12px 10px 12px 14px; } [data-testid="stHorizontalBlock"]:has(.pos-header-flag) > div:last-child { flex: 0 0 112px !important; width: 112px !important; } [data-testid="stHorizontalBlock"]:has(.pos-header-flag) [data-testid="stHorizontalBlock"] > div { flex: 0 0 54px !important; width: 54px !important; } [data-testid="stHorizontalBlock"]:has(.pos-header-flag) .header-details { flex-wrap: wrap; gap: 8px 16px; } [data-testid="stHorizontalBlock"]:has(.pos-header-flag) .pos-title { font-size: 20px; } [data-testid="stHorizontalBlock"]:has(.pos-header-flag) .pos-brand img { width: 56px; height: 56px; } }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) [data-testid="stHorizontalBlock"] { gap: 0 !important; flex-wrap: nowrap !important; justify-content: flex-end; align-items: center !important; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) [data-testid="stHorizontalBlock"] > div { flex: 0 0 62px !important; width: 62px !important; min-width: 0 !important; display: flex; justify-content: center; }
    .pos-header-flag { display: none; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) [data-testid="stHorizontalBlock"] > div:last-child { position: relative; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) [data-testid="stHorizontalBlock"] > div:last-child::before { content: ""; position: absolute; left: 0; top: 50%; height: 26px; margin-top: -13px; width: 1px; background: rgba(255,255,255,.3); }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) div.stButton > button, [data-testid="stPopoverButton"] { width: 46px !important; min-width: 46px !important; height: 46px !important; min-height: 46px !important; padding: 0 !important; border-radius: 12px !important; background: transparent !important; border: 0 !important; box-shadow: none !important; position: relative; transform: none; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) div.stButton > button > *, [data-testid="stPopoverButton"] > * { display: none !important; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) div.stButton > button:hover, [data-testid="stPopoverButton"]:hover, [data-testid="stPopoverButton"][aria-expanded="true"] { background: rgba(255,255,255,.18) !important; transform: none; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) div.stButton > button::before, [data-testid="stPopoverButton"]::before { content: ""; position: absolute; inset: 0; margin: auto; width: 28px; height: 28px; background: #fff; -webkit-mask: var(--header-icon) center / contain no-repeat; mask: var(--header-icon) center / contain no-repeat; }
    [data-testid="stHorizontalBlock"]:has(.pos-header-flag) div.stButton > button { --header-icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58c.18-.14.23-.41.12-.61l-1.92-3.32c-.12-.22-.37-.29-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54c-.04-.24-.24-.41-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58c-.18.14-.23.41-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z'/%3E%3C/svg%3E"); }
    [data-testid="stPopoverButton"] { --header-icon: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M19 8H5c-1.66 0-3 1.34-3 3v6h4v4h12v-4h4v-6c0-1.66-1.34-3-3-3zm-3 11H8v-5h8v5zm3-7c-.55 0-1-.45-1-1s.45-1 1-1 1 .45 1 1-.45 1-1 1zm-1-9H6v4h12V3z'/%3E%3C/svg%3E"); }
    [data-testid="stPopoverButton"]::after { content: ""; position: absolute; right: 4px; top: 4px; width: 11px; height: 11px; border-radius: 50%; background: __PRINTER_DOT__; border: 2px solid #19312a; }
    [data-testid="stPopoverBody"] { min-width: 300px; }
    .printer-status-title { display: flex; align-items: center; gap: 9px; font-weight: 800; font-size: 17px; }
    .printer-dot { width: 12px; height: 12px; border-radius: 50%; display: inline-block; flex: none; }
    .printer-status-detail { margin: 6px 0 2px; font-size: 14px; }
    .printer-status-meta { font-size: 13px; color: var(--muted); }
    .printer-status-note { font-size: 11.5px; color: var(--muted); margin: 6px 0 8px; }
    .st-key-print_last_bill { margin-top: 10px; }
    /* Checkout stays on screen: totals, payment and GENERATE are pinned to the bottom of the
       window, so a long order never pushes them out of sight. */
    /* Streamlit wraps the container in an outer element as tall as itself, and that outer
       element is the one that has to be pinned, so both are targeted (names differ by version). */
    div:has(> .st-key-checkout), .st-key-checkout { position: sticky; bottom: 0; z-index: 20; background: var(--cream); }
    .st-key-checkout { padding: 10px 0 6px; box-shadow: 0 -12px 14px -12px rgba(25,49,42,.25); }
    /* Shorter screens (small laptops, or Windows display scaling): tighten the spacing. */
    @media (max-height: 860px) {
        .st-key-checkout .payment-title { display: none; }
        .st-key-checkout .summary-line { margin: 1px 0; }
        .st-key-checkout .total-box { padding: 8px 16px; margin-top: 4px; }
        .st-key-checkout .total-value { font-size: 24px; }
        .st-key-checkout [class*="st-key-payment_"] div.stButton > button { height: 52px; min-height: 52px; }
        .st-key-checkout [class*="st-key-generate_"] div.stButton > button { height: 58px; min-height: 58px; }
        .st-key-checkout [data-testid="stCaptionContainer"] { display: none; }
        [data-testid="stHorizontalBlock"]:has(.pos-header-flag) { min-height: 76px; padding-top: 8px; padding-bottom: 8px; }
        [data-testid="stHorizontalBlock"]:has(.pos-header-flag) .pos-brand img { width: 56px; height: 56px; }
    }
    /* Bill buttons */
    [class*="st-key-generate_"] div.stButton > button { min-height: 72px; height: 72px; font-size: 17px; border-radius: 16px; }
    @media (max-width: 900px) { .block-container { padding: 0 .8rem .8rem !important; } [data-testid="stHorizontalBlock"]:has(.pos-header-flag) { margin-top: -.55rem; } .pos-header { align-items: flex-start; flex-direction: column; } .header-details { position: static; width: 100%; justify-content: space-between; gap: 10px; text-align: left; margin-top: 10px; } .pos-title { font-size: 23px; } }
</style>
""".replace("__PRINTER_DOT__", PRINTER_DOT_COLORS[printer_info["level"]]), unsafe_allow_html=True)


# =========================================================
# SETTINGS SCREEN
# Shown instead of the counter screen while open. The cart lives in
# st.session_state.cart and is never touched by Settings, so "Back to POS"
# returns to the order exactly as it was left.
# =========================================================

st.session_state.setdefault("view", "pos")


def open_settings():
    st.session_state.view = "settings"


def back_to_pos():
    st.session_state.view = "pos"


if st.session_state.view == "settings":
    try:
        from settings_ui import render_settings
    except Exception:
        # Billing must keep working even if the Settings screen has a problem.
        logger.exception("Could not load the Settings screen")
        st.error("The Settings screen could not be loaded. Details are in pos_errors.log. "
                 "Your current order is safe.")
        st.button("←  Back to POS", type="primary", on_click=back_to_pos)
    else:
        render_settings()
    st.stop()


# =========================================================
# LOAD MENU
# =========================================================

products = get_products()

categories = {}
for product_id, name, category, price in products:
    categories.setdefault(category, []).append(
        {"id": product_id, "name": name, "price": price}
    )




# =========================================================
# SESSION STATE
# =========================================================

if "cart" not in st.session_state:
    st.session_state.cart = {}

if categories and st.session_state.get("selected_category") not in categories:
    st.session_state.selected_category = list(categories.keys())[0]

if "order_type" not in st.session_state:
    st.session_state.order_type = "Takeaway"

if "last_bill" not in st.session_state:
    st.session_state.last_bill = None

if "last_print" not in st.session_state:
    st.session_state.last_print = None

if "last_error" not in st.session_state:
    st.session_state.last_error = None


def markdown_safe(text):
    """Item names are typed in Settings; stop characters like * or _ turning into formatting."""
    for character in "\\`*_{}[]<>()#+-!|~":
        text = text.replace(character, "\\" + character)
    return text


def refresh_printer_status():
    printer_status.clear()


def open_printer_settings():
    st.session_state.view = "settings"
    st.session_state.settings_section = "Printer Settings"


def print_bill(bill):
    """Print a saved bill on the saved printer. Returns ("ok" | "error", message). Never raises."""
    settings = printing.get_printer_settings()
    try:
        pdf_path = receipt_pdf_path(bill["invoice"])
        source = pdf_path if pdf_path.is_file() else create_receipt_pdf(bill)
        printing.print_pdf(source, settings["printer"], settings["paper"],
                           job_name=f"Bill {bill['invoice']}")
        return "ok", f"Printed on {settings['printer']}"
    except printing.PrinterError as exc:
        return "error", str(exc)
    except Exception:
        logger.exception("Unexpected error while printing %s", bill.get("invoice"))
        return "error", "Could not print. Check pos_errors.log."


def print_last_bill():
    if st.session_state.last_bill:
        st.session_state.last_print = print_bill(st.session_state.last_bill)


def select_category(category):
    st.session_state.selected_category = category


def clear_cart():
    st.session_state.cart = {}


def change_quantity(product_id, change):
    item = st.session_state.cart.get(product_id)
    if item is None:
        return
    item["quantity"] += change
    if item["quantity"] <= 0:
        del st.session_state.cart[product_id]


def choose_payment(payment_value):
    st.session_state.payment = payment_value


def add_product_to_cart(product):
    product_id = product["id"]
    if product_id in st.session_state.cart:
        st.session_state.cart[product_id]["quantity"] += 1
    else:
        st.session_state.cart[product_id] = {
            "name": product["name"],
            "price": product["price"],
            "quantity": 1,
        }


# =========================================================
# HEADER
# =========================================================

bill_number = st.session_state.last_bill["invoice"] if st.session_state.last_bill else "—"
header_time = datetime.now().strftime("%d %b %Y  %I:%M %p")

header_column, icons_column = st.columns([14, 2.2], vertical_alignment="center")

with header_column:
    st.markdown(f"""
<div class="pos-header"><span class="pos-header-flag"></span>
    <div class="pos-brand">
        <img src="data:image/png;base64,{LOGO_DATA}" alt="{SHOP_NAME} logo">
        <div>
        <div class="pos-title">{SHOP_NAME}</div>
        <div class="pos-subtitle">Counter Billing System</div>
        </div>
    </div>
    <div class="header-details">
        <div><span class="header-detail-label">Bill No.</span><span class="header-detail-value">{bill_number}</span></div>
        <div><span class="header-detail-label">GSTIN</span><span class="header-detail-value">{html.escape(str(GSTIN))}</span></div>
        <div><span class="header-detail-label">Date &amp; time</span><span class="header-detail-value">{header_time}</span></div>
        <span class="sync-status">● Local database</span>
    </div>
</div>
""", unsafe_allow_html=True)

with icons_column:
    # ⚙ opens Settings; 🖨 shows the printer status. (No help= tooltips on these on purpose:
    # they wrap the buttons in extra elements and break the CSS above.)
    settings_column, printer_column = st.columns(2)
    with settings_column:
        st.button("Settings", key="open-settings", on_click=open_settings)
    with printer_column:
        with st.popover("Printer"):
            printer_color = PRINTER_DOT_COLORS[printer_info["level"]]
            printer_name = html.escape(saved_printer["printer"] or "No printer saved")
            st.markdown(
                f'''<div class="printer-status-title"><span class="printer-dot" style="background:{printer_color}"></span>{html.escape(printer_info["title"])}</div>
                <div class="printer-status-detail">{html.escape(printer_info["detail"])}</div>
                <div class="printer-status-meta">{printer_name} · {html.escape(saved_printer["paper"])}</div>
                <div class="printer-status-note">This is what Windows reports. Some USB printers show "ready" until a bill is printed.</div>''',
                unsafe_allow_html=True,
            )
            # Stacked, not in columns: older Streamlit allows columns only two levels deep.
            st.button("↻  Check again", key="printer_refresh", on_click=refresh_printer_status,
                      use_container_width=True)
            st.button("Printer settings", key="printer_open_settings",
                      on_click=open_printer_settings, use_container_width=True)

if not categories:
    st.warning(
        "No menu items found. Run `python db.py` once to create the "
        "database and load the starting menu, then reload this page."
    )
    st.stop()


menu_column, cart_column = st.columns([1.65, 1], gap="large")


# =========================================================
# MENU
# =========================================================

with menu_column:
    st.markdown('<div class="section-heading">Menu</div>', unsafe_allow_html=True)
    st.markdown('<div class="section-note">Select a category, then tap a product to add it</div>', unsafe_allow_html=True)

    category_names = list(categories.keys())
    st.markdown('<div class="category-area">', unsafe_allow_html=True)
    rows_of_tabs = tab_rows(category_names)

    for tab_row in rows_of_tabs:
        # every row uses the width of the first, so wrapped tabs stay the same size
        category_columns = st.columns(len(rows_of_tabs[0]))
        for column, category in zip(category_columns, tab_row):
            with column:
                st.button(
                    f"{category_icon(category)}  {category}",
                    key=f"category_{category}",
                    use_container_width=True,
                    type="primary" if category == st.session_state.selected_category else "secondary",
                    on_click=select_category,
                    args=(category,),
                )
    st.markdown('</div>', unsafe_allow_html=True)

    selected_category = st.session_state.selected_category
    selected_icon = category_icon(selected_category)
    st.markdown(
        f'<div class="section-heading">{selected_icon} {html.escape(str(selected_category))}</div>',
        unsafe_allow_html=True,
    )

    st.markdown('<div class="product-area">', unsafe_allow_html=True)

    product_list = categories.get(selected_category, [])

    for row_start in range(0, len(product_list), 3):
        product_columns = st.columns(3)
        for column_index, product in enumerate(product_list[row_start:row_start + 3]):
            with product_columns[column_index]:
                price_label = f"₹{product['price']:.0f}" if product["price"] is not None else "Price pending"
                # Two lines: name (large, may wrap) then price. "  \n" is a real line break in
                # button labels; a plain "\n" gets collapsed into one line.
                st.button(
                    f"{'✓  ' if product['id'] in st.session_state.cart else ''}{markdown_safe(product['name'])}  \n{price_label}",
                    key=f"product_{product['id']}",
                    use_container_width=True,
                    type="primary" if product["id"] in st.session_state.cart else "secondary",
                    disabled=product["price"] is None,
                    on_click=add_product_to_cart,
                    args=(product,),
                )

    st.markdown("</div>", unsafe_allow_html=True)


# =========================================================
# CART
# =========================================================

with cart_column:
    title_column, clear_column = st.columns([2.4, 1.2])
    with title_column:
        st.markdown('<div class="cart-title">🛒 Current Order</div>', unsafe_allow_html=True)
    with clear_column:
        st.markdown('<div class="clear-order">', unsafe_allow_html=True)
        st.button("🗑  Clear Order", key="clear_order_top", help="Clear Order",
                  use_container_width=True, on_click=clear_cart)
        st.markdown('</div>', unsafe_allow_html=True)

    st.markdown('<div class="payment-title">Order Type</div>', unsafe_allow_html=True)
    order_type = st.radio(
        "Order type",
        ["Takeaway", "Delivery"],
        horizontal=True,
        label_visibility="collapsed",
        index=["Takeaway", "Delivery"].index(st.session_state.order_type),
    )
    st.session_state.order_type = order_type

    cart = st.session_state.cart

    if not cart:
        st.info("Tap an item to add it to the order.")
    else:
        for product_id in list(cart.keys()):
            item = cart[product_id]
            quantity = item["quantity"]
            item_total = quantity * item["price"]

            item_column, controls_column, total_column = st.columns([1.9, 1.35, .8])
            with item_column:
                st.markdown(
                    f'<div class="cart-item-name">{html.escape(str(item["name"]))}</div>',
                    unsafe_allow_html=True,
                )
                st.markdown(f'<div class="cart-item-detail">₹{item["price"]:.0f} × {quantity}</div>', unsafe_allow_html=True)

            with controls_column:
                st.markdown('<div class="cart-controls">', unsafe_allow_html=True)
                col_minus, col_qty, col_plus = st.columns([1, .8, 1])

                with col_minus:
                    st.button("−", key=f"minus_{product_id}", use_container_width=True,
                              on_click=change_quantity, args=(product_id, -1))

                with col_qty:
                    st.markdown(f"<center><b>{quantity}</b></center>", unsafe_allow_html=True)

                with col_plus:
                    st.button("＋", key=f"plus_{product_id}", use_container_width=True,
                              on_click=change_quantity, args=(product_id, 1))
                st.markdown('</div>', unsafe_allow_html=True)

            with total_column:
                st.markdown(f'<div class="cart-item-total">₹{item_total:.0f}</div>', unsafe_allow_html=True)

        # price_cart() is the exact same function save_order() uses below,
        # so this preview can never disagree with what actually gets saved.
        priced = price_cart(cart)

        st.divider()
        # Pinned to the bottom of the window (see .st-key-checkout in the stylesheet), so the
        # totals, payment and GENERATE buttons stay in reach however long the order gets.
        with st.container(key="checkout"):
            st.caption("Menu prices include GST; the tax amounts below are already included in the total.")
            st.markdown(f'<div class="summary-line"><span>Taxable value</span><strong>₹{priced["subtotal"]:.2f}</strong></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="summary-line"><span>CGST {priced["cgst_rate"]}%</span><strong>₹{priced["cgst"]:.2f}</strong></div>', unsafe_allow_html=True)
            st.markdown(f'<div class="summary-line"><span>SGST {priced["sgst_rate"]}%</span><strong>₹{priced["sgst"]:.2f}</strong></div>', unsafe_allow_html=True)

            st.markdown(f"""
                <div class="total-box">
                    <div class="total-label">TOTAL</div>
                    <div class="total-value">₹{priced['total']:.2f}</div>
                </div>
            """, unsafe_allow_html=True)

            st.markdown('<div class="payment-title">Payment Method</div>', unsafe_allow_html=True)
            if "payment" not in st.session_state:
                st.session_state.payment = "Cash"

            payment_columns = st.columns(3)
            for payment_column, payment_name in zip(payment_columns, ["💵  Cash", "▦  UPI", "💳  Card"]):
                with payment_column:
                    st.markdown('<div class="payment-option">', unsafe_allow_html=True)
                    payment_value = payment_name.split()[-1]
                    st.button(
                        payment_name,
                        key=f"payment_{payment_value.lower()}",
                        use_container_width=True,
                        type="primary" if st.session_state.payment == payment_value else "secondary",
                        on_click=choose_payment,
                        args=(payment_value,),
                    )
                    st.markdown('</div>', unsafe_allow_html=True)

            payment = st.session_state.payment

            st.markdown("")

            # With a printer saved in Settings the cashier chooses per bill: print it or not.
            # Either way the sale is recorded with its bill number and PDF — only the paper is optional.
            if saved_printer["printer"]:
                print_column, only_column = st.columns([1.35, 1])
                generate_and_print = print_column.button("🖨  GENERATE ORDER", key="generate_print",
                                                         use_container_width=True, type="primary")
                generate_only = only_column.button("🚫  NO PRINT", key="generate_bill",
                                                   use_container_width=True)
                st.caption("GENERATE ORDER saves and prints the bill. NO PRINT saves the order without printing.")
            else:
                generate_and_print = False
                generate_only = st.button("GENERATE ORDER", key="generate_bill",
                                          use_container_width=True, type="primary")

            if generate_and_print or generate_only:
                try:
                    bill = save_order(
                        st.session_state.cart,
                        payment,
                        st.session_state.order_type,
                    )
                    st.session_state.last_bill = bill
                    st.session_state.last_error = None
                    st.session_state.cart = {}
                    st.session_state.last_print = None
                    if generate_and_print:
                        with st.spinner("Printing…"):
                            st.session_state.last_print = print_bill(bill)
                    st.rerun()
                except Exception as exc:
                    logger.exception("Failed to save order")
                    st.session_state.last_error = str(exc)
                    st.rerun()

# =========================================================
# ERROR / CONFIRMATION
# =========================================================

if st.session_state.last_error:
    st.divider()
    st.markdown(f"""
        <div class="error-box">
            ✕ Bill was NOT saved.<br><br>
            {html.escape(str(st.session_state.last_error))}<br><br>
            The order is still in your cart — nothing was charged. Check
            pos_errors.log for the full detail, or try again.
        </div>
    """, unsafe_allow_html=True)

elif st.session_state.last_bill:
    bill = st.session_state.last_bill
    last_print = st.session_state.last_print
    if last_print is None:
        print_text = "not printed"
    elif last_print[0] == "ok":
        print_text = html.escape(last_print[1])
    else:
        print_text = "⚠ NOT printed — " + html.escape(last_print[1])
    st.divider()
    st.markdown(f"""
        <div class="success-box">
            <b>✓ Order saved to POS database</b><br><br>
            Invoice: <b>{bill['invoice']}</b><br>
            Order type: <b>{bill['order_type']}</b><br>
            Total: <b>₹{bill['total']:.2f}</b><br>
            Payment: <b>{bill['payment']}</b><br>
            Paper bill: <b>{print_text}</b><br>
            Excel export: <b>{"updated" if bill["excel_exported"] else "not updated — check pos_errors.log"}</b><br>
            E-bill: <b>{"saved in monthly_sales/e-bill" if bill["ebill_saved"] else "not saved — download a copy below"}</b>
        </div>
    """, unsafe_allow_html=True)
    if saved_printer["printer"] and not (st.session_state.last_print and st.session_state.last_print[0] == "ok"):
        st.button("🖨  Print this bill", key="print_last_bill", on_click=print_last_bill, use_container_width=True)
    st.download_button(
        "DOWNLOAD / PRINT BILL PDF",
        data=create_receipt_pdf(bill),
        file_name=f"{bill['invoice'].replace('/', '-')}.pdf",
        mime="application/pdf",
        use_container_width=True,
    )