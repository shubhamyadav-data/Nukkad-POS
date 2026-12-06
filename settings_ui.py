"""
The Settings screen. pos_app.py shows it in place of the counter screen when
the ⚙ Settings button is pressed; "Back to POS" returns to the counter.

The current order lives in st.session_state.cart, which nothing in this file
reads for anything except a message or writes at all, so it is exactly as the
cashier left it when they come back.

This module only draws screens. The work is done by:
    menu_admin.py  — products table (add / edit / enable / disable)
    printing.py    — printers, paper, test print
    bills.py       — search, open and reprint completed bills (read-only)
    business.py    — business name, address, GSTIN, logo
"""

import logging
from datetime import date

import pandas as pd
import streamlit as st

import bills
import business
import menu_admin
import printing

logger = logging.getLogger(__name__)

SECTIONS = ["Manage Menu", "Printer Settings", "Bills", "Business Settings"]
NEW_CATEGORY = "➕ New category…"


# =========================================================
# SMALL HELPERS
# =========================================================

def _back_to_pos():
    st.session_state.view = "pos"


def _go_to_section(name: str):
    st.session_state.settings_section = name


def _heading(title: str, note: str = ""):
    st.markdown(f'<div class="section-heading">{title}</div>', unsafe_allow_html=True)
    if note:
        st.markdown(f'<div class="section-note">{note}</div>', unsafe_allow_html=True)


def _flash(kind: str, message: str):
    """Show a message at the top of the next screen draw (survives st.rerun())."""
    st.session_state.settings_flash = (kind, message)


def _show_flash():
    flash = st.session_state.pop("settings_flash", None)
    if flash:
        getattr(st, flash[0])(flash[1])


def _drop_stale_choice(key: str, options: list):
    """A remembered selection that is no longer one of the options would raise an error."""
    if key in st.session_state and st.session_state[key] not in options:
        del st.session_state[key]


def _money(value) -> str:
    return f"₹{float(value):,.2f}"


# =========================================================
# SCREEN FRAME
# =========================================================

# The POS stylesheet styles st.button but not st.form_submit_button, which would
# otherwise show dark text on the red button. It also hides the disabled look.
FORM_BUTTON_CSS = """
<style>
    [data-testid="stFormSubmitButton"] button { background: var(--red) !important; border: 1px solid var(--red) !important; border-radius: 12px; min-height: 44px; }
    [data-testid="stFormSubmitButton"] button p { color: #fff !important; font-weight: 700; }
    [data-testid="stFormSubmitButton"] button:hover { background: #922525 !important; }
    div.stButton > button:disabled { opacity: .45 !important; cursor: not-allowed; }
</style>
"""


def render_settings():
    st.markdown(FORM_BUTTON_CSS, unsafe_allow_html=True)
    st.session_state.setdefault("settings_section", SECTIONS[0])

    cart = st.session_state.get("cart") or {}
    item_count = sum(item["quantity"] for item in cart.values())

    back_column, title_column, note_column = st.columns([1.3, 2.2, 3.5], vertical_alignment="center")
    with back_column:
        st.button("←  Back to POS", key="settings_back", type="primary",
                  use_container_width=True, on_click=_back_to_pos)
    with title_column:
        st.markdown('<div class="section-heading" style="margin:0">⚙ Settings</div>', unsafe_allow_html=True)
    with note_column:
        if item_count:
            plural = "item" if item_count == 1 else "items"
            st.caption(f"🛒 Your current order ({item_count} {plural}) is kept. Back to POS returns to it.")

    current = st.session_state.settings_section
    for column, name in zip(st.columns(len(SECTIONS)), SECTIONS):
        with column:
            st.button(name, key=f"settings_nav_{name}", use_container_width=True,
                      type="primary" if name == current else "secondary",
                      on_click=_go_to_section, args=(name,))

    st.divider()
    _show_flash()

    {
        "Manage Menu": _menu_section,
        "Printer Settings": _printer_section,
        "Bills": _bills_section,
        "Business Settings": _business_section,
    }[current]()


# =========================================================
# 1. MANAGE MENU
# =========================================================

def _category_picker(container, key: str, categories: list, current: str = None,
                     label: str = "Category", collapsed: bool = False) -> str:
    """Pick an existing category, or type a new one. Returns the category text."""
    options = categories + [NEW_CATEGORY]
    _drop_stale_choice(key, options)
    index = categories.index(current) if current in categories else 0
    choice = container.selectbox(label, options, index=index, key=key,
                                 label_visibility="collapsed" if collapsed else "visible")
    if choice == NEW_CATEGORY:
        return container.text_input("New category name", key=f"{key}_new",
                                    max_chars=menu_admin.MAX_CATEGORY_CHARS,
                                    placeholder="e.g. Desserts")
    return choice


def _toggle_active(product_id: int):
    enabled = st.session_state[f"menu_active_{product_id}"]
    try:
        menu_admin.set_active(product_id, enabled)
    except ValueError as exc:
        st.session_state.menu_row_flash = {product_id: ("error", str(exc))}
        return
    message = ("Enabled — it is back on the counter screen." if enabled
               else "Disabled — hidden from the counter screen. Past bills are unchanged.")
    st.session_state.menu_row_flash = {product_id: ("success", message)}


def _show_row_flash(product_id: int):
    flashes = st.session_state.get("menu_row_flash") or {}
    if product_id in flashes:
        kind, message = flashes.pop(product_id)
        getattr(st, kind)(message)


def _product_row(product: dict, categories: list):
    product_id = product["id"]
    name_col, category_col, price_col, active_col, save_col = st.columns(
        [3, 2.2, 1.4, 1.1, 1], vertical_alignment="center")

    name = name_col.text_input("Item name", value=product["name"], key=f"menu_name_{product_id}",
                               max_chars=menu_admin.MAX_NAME_CHARS, label_visibility="collapsed")
    category = _category_picker(category_col, f"menu_cat_{product_id}", categories,
                                current=product["category"], collapsed=True)
    price = price_col.number_input("Price", value=float(product["price"]), min_value=0.0,
                                   max_value=float(menu_admin.MAX_PRICE), step=1.0, format="%.2f",
                                   key=f"menu_price_{product_id}", label_visibility="collapsed")
    active_col.toggle("Active", value=product["active"], key=f"menu_active_{product_id}",
                      on_change=_toggle_active, args=(product_id,))

    if save_col.button("Save", key=f"menu_save_{product_id}", use_container_width=True):
        try:
            changed = menu_admin.update_product(product_id, name, category, price)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state.menu_row_flash = {product_id: (
                ("success", "Saved. New orders use these details; bills already made are unchanged.")
                if changed else ("info", "No changes to save."))}
            st.rerun()
    _show_row_flash(product_id)


def _add_item_panel(categories: list):
    counter = st.session_state.setdefault("menu_add_counter", 0)
    st.markdown("**Add item**")
    name_col, category_col, price_col = st.columns([3, 2.2, 1.4])
    name = name_col.text_input("Item name", key=f"menu_add_name_{counter}",
                               max_chars=menu_admin.MAX_NAME_CHARS)
    category = _category_picker(category_col, f"menu_add_cat_{counter}", categories)
    price = price_col.number_input("Price (₹)", value=0.0, min_value=0.0,
                                   max_value=float(menu_admin.MAX_PRICE), step=1.0, format="%.2f",
                                   key=f"menu_add_price_{counter}")
    if st.button("Add item", key="menu_add_button", type="primary"):
        try:
            menu_admin.add_product(name, category, price)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state.menu_add_counter = counter + 1  # fresh, empty fields
            _flash("success", f"Added “{name.strip()}”. It is now on the counter screen.")
            st.rerun()


def _menu_section():
    _heading("Manage Menu",
             "Name, category and price changes apply to new orders only. "
             "Bills already made are never changed. Items are disabled, not deleted.")

    products = menu_admin.list_products()
    groups = menu_admin.group_by_category(products)
    categories = [category for category, _ in groups]

    _add_item_panel(categories)
    st.divider()

    if not products:
        st.info("The menu is empty. Add your first item above.")
        return

    st.caption("Receipts show the first 20 characters of an item name.")
    for category, items in groups:
        enabled = sum(item["active"] for item in items)
        st.markdown(f"**{category}** · {enabled} on the counter"
                    + (f" · {len(items) - enabled} disabled" if enabled != len(items) else ""))
        header = st.columns([3, 2.2, 1.4, 1.1, 1])
        for column, label in zip(header, ["Item name", "Category", "Price (₹)", "Active", ""]):
            column.caption(label)
        for item in items:
            _product_row(item, categories)
        st.write("")


# =========================================================
# 2. PRINTER SETTINGS
# =========================================================

def _printer_section():
    _heading("Printer Settings",
             "Choose the printer for reprinting bills, then print a test page to check it.")

    saved = printing.get_printer_settings()
    printers, problem = printing.list_printers()
    if problem:
        st.warning(problem)
    names = [printer["name"] for printer in printers]

    if saved["printer"] and names and saved["printer"] not in names:
        st.warning(f"The saved printer “{saved['printer']}” is not available right now. "
                   "Choose another below, or connect it and reload.")

    printer = None
    if names:
        default_name = next((p["name"] for p in printers if p["is_default"]), None)
        _drop_stale_choice("printer_choice", names)
        index = names.index(saved["printer"]) if saved["printer"] in names else (
            names.index(default_name) if default_name else 0)
        labels = {p["name"]: p["name"] + ("   (Windows default)" if p["is_default"] else "") for p in printers}
        printer = st.radio(f"Printers on this computer ({len(names)} found)", names, index=index,
                           key="printer_choice", format_func=labels.get)
    elif not problem:
        st.info("No printers were found on this computer.")

    papers = list(printing.PAPER_SIZES)
    _drop_stale_choice("printer_paper_choice", papers)
    paper = st.selectbox("Paper size", papers, index=papers.index(saved["paper"]),
                         key="printer_paper_choice")
    st.caption("The printer's own paper setting in Windows still applies. This controls how wide "
               "the receipt is printed on it.")

    test_column, save_column = st.columns(2)
    with test_column:
        if st.button("🖨  Print test page", key="printer_test", use_container_width=True,
                     disabled=printer is None):
            try:
                with st.spinner("Sending test page…"):
                    printing.print_test_page(printer, paper)
            except printing.PrinterError as exc:
                st.error(str(exc))
            else:
                st.success(f"Test page sent to {printer}.")
    with save_column:
        if st.button("Save printer settings", key="printer_save", type="primary",
                     use_container_width=True, disabled=printer is None):
            try:
                printing.save_printer_settings(printer, paper)
            except ValueError as exc:
                st.error(str(exc))
            else:
                _flash("success", f"Saved. Bills will print on {printer} ({paper}).")
                st.rerun()

    if saved["printer"]:
        st.caption(f"Currently saved: {saved['printer']} · {saved['paper']}")
    else:
        st.caption("No printer saved yet.")


# =========================================================
# 3. BILLS (read-only)
# =========================================================

def _bills_section():
    _heading("Bills",
             "Find a past bill, open its PDF or reprint it. Completed bills are locked: "
             "items, amounts and taxes cannot be edited.")

    search_column, period_column = st.columns([2, 1.3])
    text = search_column.text_input("Search", key="bills_search",
                                    placeholder="Bill number, item, Cash / UPI / Card, amount…")
    period = period_column.selectbox("Date", bills.PERIODS, key="bills_period")
    picked = None
    if period == "Pick dates":
        picked = st.date_input("From – to", value=(date.today(), date.today()), key="bills_dates")
    start, end = bills.period_bounds(period, picked=picked)

    limit = 100
    rows, total = bills.search_bills(text, start, end, limit=limit)
    if not rows:
        st.info("No bills match. Try a different search or date.")
        return

    st.caption(f"{total} bill{'s' if total != 1 else ''} found"
               + (f" — showing the newest {limit}. Narrow the search to see older ones." if total > limit else ""))
    table = pd.DataFrame({
        "Bill No.": [r["invoice"] for r in rows],
        "Date": [r["date"][:10] for r in rows],
        "Time": [r["date"][11:16] for r in rows],
        "Type": [r["order_type"] for r in rows],
        "Payment": [r["payment"] for r in rows],
        "Taxable value": [r["subtotal"] for r in rows],
        "Tax": [r["cgst"] + r["sgst"] for r in rows],
        "Total": [r["total"] for r in rows],
    })
    money_column = st.column_config.NumberColumn(format="₹%.2f")
    st.dataframe(table, hide_index=True, use_container_width=True, height=min(38 * (len(rows) + 1) + 3, 320),
                 column_config={"Taxable value": money_column, "Tax": money_column, "Total": money_column})

    labels = {r["invoice"]: f"{r['invoice']}  ·  {r['date'][:16]}  ·  {_money(r['total'])}  ·  {r['payment']}"
              for r in rows}
    invoice = st.selectbox("Select a bill", list(labels), format_func=labels.get)
    _bill_detail(invoice)


def _bill_detail(invoice: str):
    bill = bills.get_bill(invoice)
    if bill is None:
        st.error("That bill could not be found.")
        return

    st.divider()
    st.markdown(f"**{bill['invoice']}**")
    st.caption(f"{bill['date']}  ·  {bill['order_type']}  ·  Paid by {bill['payment']}")
    st.dataframe(
        pd.DataFrame({
            "Item": [i["name"] for i in bill["items"]],
            "Qty": [i["quantity"] for i in bill["items"]],
            "Unit price": [i["price"] for i in bill["items"]],
            "Total": [i["total"] for i in bill["items"]],
        }),
        hide_index=True, use_container_width=True,
        column_config={"Unit price": st.column_config.NumberColumn(format="₹%.2f"),
                       "Total": st.column_config.NumberColumn(format="₹%.2f")},
    )
    st.markdown(f"""
        <div class="summary-line"><span>Taxable value</span><strong>{_money(bill['subtotal'])}</strong></div>
        {('<div class="section-note">Menu prices include GST; tax is included in the total.</div>' if bill['gst_inclusive'] else '')}
        <div class="summary-line"><span>CGST</span><strong>{_money(bill['cgst'])}</strong></div>
        <div class="summary-line"><span>SGST</span><strong>{_money(bill['sgst'])}</strong></div>
        <div class="total-box" style="margin-bottom: 14px"><div class="total-label">TOTAL</div><div class="total-value">{_money(bill['total'])}</div></div>
    """, unsafe_allow_html=True)
    st.caption("🔒 This bill is locked and cannot be edited.")

    pdf_path = bills.bill_pdf_path(invoice)
    if pdf_path is None:
        st.warning("This bill's PDF file was not found in monthly_sales/e-bill, so it cannot be "
                   "opened or reprinted. The bill record itself is safe.")
        return

    open_column, download_column, reprint_column = st.columns(3)
    is_open = st.session_state.get("bills_open_pdf") == invoice
    with open_column:
        if st.button("Close PDF" if is_open else "📄  Open PDF", key="bills_open_button",
                     use_container_width=True):
            st.session_state.bills_open_pdf = None if is_open else invoice
            st.rerun()
    with download_column:
        st.download_button("⬇  Download PDF", data=pdf_path.read_bytes(), file_name=pdf_path.name,
                           mime="application/pdf", use_container_width=True, key="bills_download")
    with reprint_column:
        if st.button("🖨  Reprint", key="bills_reprint", type="primary", use_container_width=True):
            try:
                with st.spinner("Sending to printer…"):
                    printer = bills.reprint_bill(invoice)
            except printing.PrinterError as exc:
                st.error(str(exc))
            else:
                st.success(f"Sent {invoice} to {printer}.")

    if is_open:
        try:
            pages = printing.render_pdf_pages(pdf_path, width_px=560)
        except printing.PrinterError as exc:
            st.error(f"{exc} You can still use Download PDF.")
        else:
            preview_column, _ = st.columns([1, 1])
            with preview_column:
                for page in pages:
                    st.image(page, use_container_width=True)
            st.caption("This is the saved PDF, exactly as it was created with the bill.")


# =========================================================
# 4. BUSINESS SETTINGS
# =========================================================

def _gst_panel():
    st.markdown("**GST rate**")
    st.caption("Applies to orders billed after you save. Bills already made keep the rate "
               "they were charged at. Check with your accountant before changing this.")
    rates = business.get_gst_rates()
    counter = st.session_state.setdefault("gst_form_counter", 0)
    with st.form(f"gst_form_{counter}", border=True):
        cgst_col, sgst_col = st.columns(2)
        cgst = cgst_col.number_input("CGST %", value=rates["cgst"], min_value=float(business.GST_MIN),
                                     max_value=float(business.GST_MAX), step=0.5, format="%.3f")
        sgst = sgst_col.number_input("SGST %", value=rates["sgst"], min_value=float(business.GST_MIN),
                                     max_value=float(business.GST_MAX), step=0.5, format="%.3f")
        st.caption(f"Total GST on a bill: {cgst + sgst:g}%")
        submitted = st.form_submit_button("Save GST rate", type="primary")
    if submitted:
        try:
            business.save_gst_rates(cgst, sgst)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state.gst_form_counter = counter + 1
            _flash("success", f"Saved. New bills will charge {cgst + sgst:g}% GST. Existing bills are unchanged.")
            st.rerun()


def _business_section():
    _heading("Business Settings",
             "These details print on bills made <b>after</b> you save. "
             "Bills already made — and their PDFs — are never changed.")

    profile = business.get_business_profile()
    counter = st.session_state.setdefault("business_form_counter", 0)

    with st.form(f"business_form_{counter}", border=True):
        name = st.text_input("Business name", value=profile["name"],
                             max_chars=business.MAX_NAME_CHARS)
        address = st.text_area("Address (one line per row)", value=profile["address"], height=110)
        gstin = st.text_input("GSTIN", value=profile["gstin"], max_chars=15,
                              help="Enter your 15-character GSTIN, or leave blank to print none.")
        show_name = st.checkbox(
            "Also print the business name as text on bills",
            value=profile["show_name_on_receipt"],
            help="Bills show the logo image. Leave this off if your logo already spells out the "
                 "name. Turn it on if it does not, or after you change the name.")
        logo_column, upload_column = st.columns([1, 3])
        with logo_column:
            st.image(profile["logo_path"], width=110)
            st.caption("Current logo")
        with upload_column:
            upload = st.file_uploader("Replace logo (PNG or JPG, up to 1 MB)", type=["png", "jpg", "jpeg"],
                                      key=f"business_logo_upload_{counter}")
        submitted = st.form_submit_button("Save business settings", type="primary")

    if submitted:
        try:
            business.save_business_profile(name, address, gstin, show_name,
                                           upload.getvalue() if upload else None)
        except ValueError as exc:
            st.error(str(exc))
        else:
            st.session_state.business_form_counter = counter + 1  # fresh form, uploader cleared
            _flash("success", "Saved. New bills will use these details. Existing bills are unchanged.")
            st.rerun()

    if not profile["logo_is_default"]:
        if st.button("Use the original logo", key="business_logo_reset"):
            business.reset_logo_to_original()
            st.session_state.business_form_counter = counter + 1
            _flash("success", "Original logo restored for new bills.")
            st.rerun()

    st.divider()
    _gst_panel()
