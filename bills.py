"""
Read-only access to completed bills for Settings > Bills.

Nothing in this file writes to the database. A completed bill's items,
amounts and taxes cannot be changed from here — or from anywhere in the
Settings screen.

"Open" and "Reprint" always use the PDF that was saved when the bill was
created. They never rebuild the receipt, because a rebuilt receipt would pick
up today's business details instead of the ones that were on the original.
"""

import logging
from datetime import date, timedelta
from pathlib import Path

import printing
from db import get_connection
from pdf_receipt import receipt_pdf_path

logger = logging.getLogger(__name__)

PERIODS = ["All dates", "Today", "Yesterday", "Last 7 days", "This month", "Pick dates"]


def period_bounds(period: str, today: date = None, picked: tuple = None) -> tuple:
    """(start_date, end_date) for a period name; None means no limit on that side."""
    today = today or date.today()
    if period == "Today":
        return today, today
    if period == "Yesterday":
        yesterday = today - timedelta(days=1)
        return yesterday, yesterday
    if period == "Last 7 days":
        return today - timedelta(days=6), today
    if period == "This month":
        return today.replace(day=1), today
    if period == "Pick dates" and picked:
        start, end = picked[0], picked[-1]
        return (min(start, end), max(start, end))
    return None, None


def _like_pattern(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def search_bills(text: str = "", start: date = None, end: date = None, limit: int = 100) -> tuple:
    """
    Newest first. Every word in `text` must match the invoice number, an item
    name, the payment method, the order type or the total.
    Returns (rows, total_matching) so the screen can say when the list is capped.
    """
    where, params = ["o.invoice_number NOT LIKE ?"], ["DEMO/%"]
    if start:
        where.append("substr(o.order_date, 1, 10) >= ?")
        params.append(start.isoformat())
    if end:
        where.append("substr(o.order_date, 1, 10) <= ?")
        params.append(end.isoformat())
    for term in (text or "").split():
        pattern = _like_pattern(term)
        where.append("""(
            o.invoice_number LIKE ? ESCAPE '\\'
            OR o.payment_method LIKE ? ESCAPE '\\'
            OR o.order_type LIKE ? ESCAPE '\\'
            OR CAST(o.total AS TEXT) LIKE ? ESCAPE '\\'
            OR EXISTS (
                SELECT 1 FROM order_items oi
                WHERE oi.order_id = o.id AND oi.product_name LIKE ? ESCAPE '\\'
            )
        )""")
        params.extend([pattern] * 5)
    clause = ("WHERE " + " AND ".join(where)) if where else ""

    with get_connection() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM orders o {clause}", params).fetchone()[0]
        rows = conn.execute(f"""
            SELECT o.invoice_number, o.order_date, o.order_type, o.payment_method,
                   o.subtotal, o.cgst, o.sgst, o.total, o.gst_inclusive
            FROM orders o {clause}
            ORDER BY o.order_date DESC, o.id DESC
            LIMIT ?
        """, [*params, limit]).fetchall()

    keys = ["invoice", "date", "order_type", "payment", "subtotal", "cgst", "sgst", "total",
            "gst_inclusive"]
    return [dict(zip(keys, row)) for row in rows], total


def get_bill(invoice: str) -> dict:
    """One bill with its items exactly as they were saved, or None."""
    with get_connection() as conn:
        order = conn.execute("""
            SELECT id, invoice_number, order_date, order_type, payment_method,
                   subtotal, cgst, sgst, total, gst_inclusive
            FROM orders WHERE invoice_number = ? AND invoice_number NOT LIKE 'DEMO/%'
        """, (invoice,)).fetchone()
        if order is None:
            return None
        items = conn.execute("""
            SELECT product_name, quantity, price, total, taxable_total
            FROM order_items WHERE order_id = ? ORDER BY id
        """, (order[0],)).fetchall()
    return {
        "invoice": order[1], "date": order[2], "order_type": order[3], "payment": order[4],
        "subtotal": order[5], "cgst": order[6], "sgst": order[7], "total": order[8],
        "gst_inclusive": bool(order[9]),
        "items": [
            {"name": name, "quantity": quantity, "price": price, "total": total,
             "taxable_total": taxable_total}
            for name, quantity, price, total, taxable_total in items
        ],
    }


def bill_pdf_path(invoice: str):
    """The saved PDF for a bill, or None if the file is not there."""
    path = receipt_pdf_path(invoice)
    return path if Path(path).is_file() else None


def reprint_bill(invoice: str) -> str:
    """Send the bill's saved PDF to the saved printer. Returns the printer name."""
    path = bill_pdf_path(invoice)
    if path is None:
        raise printing.PrinterError(
            "This bill's PDF file could not be found, so it cannot be reprinted."
        )
    settings = printing.get_printer_settings()
    printing.print_pdf(path, settings["printer"], settings["paper"], job_name=f"Bill {invoice}")
    logger.info("Reprinted %s on %s", invoice, settings["printer"])
    return settings["printer"]
