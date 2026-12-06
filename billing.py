"""
The one place that knows how to price an order and save it.

pos_app.py must never compute GST or write to the `orders` table
directly — everything routes through here. That's what stops the
counter screen and any future script from quietly drifting into two
different tax calculations, which is exactly what create_order.py and
pos.py had already started to do.
"""

import logging
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime

from business import get_business_profile
from db import get_connection
from config import INVOICE_PREFIX, DEFAULT_CGST_RATE, DEFAULT_SGST_RATE
from excel_export import export_order
from pdf_receipt import save_receipt_pdf

logger = logging.getLogger(__name__)


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def financial_year(dt: datetime = None) -> str:
    """April-to-March Indian financial year, e.g. '25-26'."""
    dt = dt or datetime.now()
    start_year = dt.year if dt.month >= 4 else dt.year - 1
    return f"{start_year % 100:02d}-{(start_year + 1) % 100:02d}"


# Category order on the counter screen. Shared with Settings > Manage Menu so
# both always list the menu in the same order.
#
# A category sits where its first item was added, and items keep their own
# order inside it. (This used to put 'Hot Brews', 'Cold Brews' and 'Sandwiches'
# first by NAME and everything else after, so a new menu could not be arranged
# the way the owner wanted without renaming things.) Disabled items still count
# towards a category's position, so hiding an item never moves its tab.
MENU_ORDER_SQL = """
    (SELECT MIN(first_item.id) FROM products AS first_item
      WHERE first_item.category = products.category), id
"""


def get_products():
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute(f"""
            SELECT id, name, category, price
            FROM products
            WHERE active = 1
            ORDER BY {MENU_ORDER_SQL}
        """)
        return cur.fetchall()


def get_gst_rates():
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT key, value FROM settings
            WHERE key IN ('CGST_RATE', 'SGST_RATE')
        """)
        settings = dict(cur.fetchall())
    return (
        Decimal(str(settings.get("CGST_RATE", DEFAULT_CGST_RATE))),
        Decimal(str(settings.get("SGST_RATE", DEFAULT_SGST_RATE))),
    )


def price_cart(cart: dict) -> dict:
    """
    Pure calculation — no database writes. The counter screen calls this
    to show live totals as items are tapped, and save_order() below
    calls this exact same function at the moment of billing, so the
    number the cashier sees on screen is guaranteed to match the number
    that gets saved and printed.
    """
    cgst_rate, sgst_rate = get_gst_rates()

    subtotal = Decimal("0.00")
    gross_total = Decimal("0.00")
    total_rate = cgst_rate + sgst_rate
    order_items = []

    for product_id, item in cart.items():
        price = Decimal(str(item["price"]))
        quantity = int(item["quantity"])
        item_total = money(price * quantity)
        taxable_total = (
            money(item_total / (Decimal("1") + total_rate / Decimal("100")))
            if total_rate else item_total
        )
        gross_total += item_total
        subtotal += taxable_total
        order_items.append({
            "product_id": product_id,
            "product_name": item["name"],
            "quantity": quantity,
            "price": price,
            "total": item_total,
            "taxable_total": taxable_total,
        })

    subtotal = money(subtotal)
    gross_total = money(gross_total)
    cgst = money(subtotal * cgst_rate / Decimal("100"))
    sgst = money(gross_total - subtotal - cgst)
    total = gross_total

    return {
        "items": order_items,
        "subtotal": subtotal,
        "gst_inclusive": True,
        "cgst_rate": cgst_rate,
        "sgst_rate": sgst_rate,
        "cgst": cgst,
        "sgst": sgst,
        "total": total,
    }


def _next_invoice_number(cursor, dt: datetime) -> str:
    """
    Atomically issues the next invoice number for the current financial year.

    The old approach — SELECT COUNT(*) FROM orders, then add 1 — breaks
    two ways: if any order row is ever deleted (a refund, a cleaned-up
    test row), a future bill reuses a number that's already been used,
    which is exactly what a GST officer checks for. And it never resets
    across financial years, so numbers just climb forever instead of
    restarting the series each April.

    Doing the increment inside the same transaction as the order insert
    means two bills saved back-to-back can never be handed the same
    number, even under load.
    """
    fy = financial_year(dt)
    cursor.execute("""
        INSERT INTO invoice_counters (financial_year, last_number)
        VALUES (?, 1)
        ON CONFLICT(financial_year) DO UPDATE SET last_number = last_number + 1
    """, (fy,))
    cursor.execute(
        "SELECT last_number FROM invoice_counters WHERE financial_year = ?",
        (fy,),
    )
    seq = cursor.fetchone()[0]
    return f"{INVOICE_PREFIX}/{fy}/{seq:04d}"


def save_order(cart: dict, payment_method: str, order_type: str = "Takeaway") -> dict:
    """
    Prices the cart, issues an invoice number, and writes the order plus
    its line items in a single transaction. If anything fails partway
    through, get_connection() rolls the whole thing back — you never end
    up with an order row that has no items, or a bill that printed but
    was never actually saved.
    """
    if not cart:
        raise ValueError("save_order() was called with an empty cart")
    if payment_method not in ("Cash", "UPI", "Card"):
        raise ValueError(f"Unknown payment method: {payment_method!r}")
    if order_type not in ("Takeaway", "Delivery"):
        raise ValueError(f"Unknown order type: {order_type!r}")

    priced = price_cart(cart)
    order_date = datetime.now()

    with get_connection() as conn:
        cur = conn.cursor()
        invoice_number = _next_invoice_number(cur, order_date)

        cur.execute("""
            INSERT INTO orders (
                invoice_number, order_date, order_type,
                subtotal, discount, cgst, sgst, round_off, total, payment_method, gst_inclusive
            )
            VALUES (?, ?, ?, ?, 0, ?, ?, 0, ?, ?, 1)
        """, (
            invoice_number,
            order_date.strftime("%Y-%m-%d %H:%M:%S"),
            order_type,
            float(priced["subtotal"]),
            float(priced["cgst"]),
            float(priced["sgst"]),
            float(priced["total"]),
            payment_method,
        ))

        order_id = cur.lastrowid

        for item in priced["items"]:
            cur.execute("""
                INSERT INTO order_items (
                    order_id, product_id, product_name, quantity, price, total, taxable_total
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                order_id,
                item["product_id"],
                item["product_name"],
                item["quantity"],
                float(item["price"]),
                float(item["total"]),
                float(item["taxable_total"]),
            ))

    saved_order = {
        "invoice": invoice_number,
        "date": order_date.strftime("%Y-%m-%d %H:%M:%S"),
        "order_type": order_type,
        "payment": payment_method,
        "excel_exported": False,
        "ebill_saved": False,
        # Business details in force for this bill (see business.py).
        "business": get_business_profile(),
        **priced,
    }

    try:
        export_path = export_order(saved_order)
        saved_order["excel_exported"] = True
        logger.info("Monthly Excel updated: %s", export_path)
    except Exception:
        # The SQLite order is authoritative; an export problem must not
        # make a successfully saved bill look like it failed.
        logger.exception("Could not update monthly Excel export for %s", invoice_number)

    try:
        ebill_path = save_receipt_pdf(saved_order)
        saved_order["ebill_saved"] = True
        logger.info("E-bill PDF saved: %s", ebill_path)
    except Exception:
        logger.exception("Could not save e-bill PDF for %s", invoice_number)

    logger.info("Saved order %s — %s (%s)", invoice_number, priced["total"], payment_method)
    return saved_order