"""
Every query the owner's dashboard and Telegram bot needs.

Read-only — this file never writes to the database.

All database access goes through db.get_connection() so WAL mode
allows the counter POS to write while reports are being read.

Conventions — read these before adding a query
----------------------------------------------
* orders.order_date is shop-local time (IST) stored as text,
  'YYYY-MM-DD HH:MM:SS'. A day is therefore a plain string range:
  order_date >= 'D' AND order_date < 'D+1'.
* A (start_date, end_date) pair is INCLUSIVE of the whole end date in
  every function here. "1 Sep to 11 Sep" includes every bill on 11 Sep.
  (get_order_items used to treat end_date as exclusive, which silently
  dropped the last day from the item lists in /weekly, /monthly,
  /range, /top and so on. All date maths now lives in _bounds().)
* "sales" is the GST-inclusive bill total (orders.total). Item "revenue"
  is pre-tax (order_items.taxable_total, falling back to order_items.total
  for older bills). They are different measures.
* Category comes from the CURRENT products table, so re-categorising a
  product also re-categorises its history.
"""

from datetime import date, timedelta
from typing import Optional

import pandas as pd

from db import get_connection


# ---------------------------------------------------------------------
# Date handling — the single place that decides what a date range means
# ---------------------------------------------------------------------

def _day_after(day: date) -> date:
    return day + timedelta(days=1)


def _bounds(order_date: Optional[date] = None,
            start_date: Optional[date] = None,
            end_date: Optional[date] = None):
    """
    Turn date arguments into (lower, upper_exclusive) ISO strings.
    Either side may be None, meaning open-ended.

      order_date            -> that one day
      start_date + end_date -> start through end, both days included
      start_date only       -> start onward
      end_date only         -> everything up to and including end
    """
    if order_date:
        return order_date.isoformat(), _day_after(order_date).isoformat()
    lower = start_date.isoformat() if start_date else None
    upper = _day_after(end_date).isoformat() if end_date else None
    return lower, upper


def _date_conditions(column: str, lower, upper, include_demo=False,
                     invoice_column="invoice_number"):
    conditions, params = [], []
    if lower is not None:
        conditions.append(f"{column} >= ?")
        params.append(lower)
    if upper is not None:
        conditions.append(f"{column} < ?")
        params.append(upper)
    if not include_demo:
        conditions.append(f"{invoice_column} NOT LIKE ?")
        params.append("DEMO/%")
    return conditions, params


def _where(conditions) -> str:
    return "WHERE " + " AND ".join(conditions) if conditions else ""


# ---------------------------------------------------------------------
# Orders and items
# ---------------------------------------------------------------------

def get_orders(include_demo=False) -> pd.DataFrame:
    """Orders for reports; clearly marked demo orders are excluded by default."""
    conditions, params = _date_conditions("order_date", None, None, include_demo)
    with get_connection() as conn:
        return pd.read_sql_query(f"""
            SELECT
                invoice_number,
                order_date,
                order_type,
                subtotal,
                discount,
                cgst,
                sgst,
                round_off,
                total,
                payment_method
            FROM orders
            {_where(conditions)}
            ORDER BY order_date DESC
        """, conn, params=params)


def get_order_items(
    order_date: date = None,
    start_date: date = None,
    end_date: date = None,
    include_demo=False,
) -> pd.DataFrame:
    """
    Units and pre-tax revenue per product.

    start_date alone means "from that day onward" (the dashboard's
    "last 7 days" relies on this). With end_date, both days are included.
    """
    conditions, parameters = _date_conditions(
        "o.order_date", *_bounds(order_date, start_date, end_date),
        include_demo=include_demo, invoice_column="o.invoice_number",
    )

    with get_connection() as conn:
        return pd.read_sql_query(f"""
            SELECT
                oi.product_name,
                SUM(oi.quantity) AS quantity_sold,
                SUM(COALESCE(oi.taxable_total, oi.total)) AS revenue
            FROM order_items oi
            JOIN orders o ON o.id = oi.order_id
            {_where(conditions)}
            GROUP BY oi.product_name
            ORDER BY quantity_sold DESC, revenue DESC
        """, conn, params=parameters)


# ---------------------------------------------------------------------
# Summaries — one query, four doors
# ---------------------------------------------------------------------

def _summary(lower, upper, include_demo=False) -> dict:
    conditions, params = _date_conditions("order_date", lower, upper, include_demo)

    with get_connection() as conn:
        bills, sales, cgst, sgst = conn.execute(f"""
            SELECT
                COUNT(*),
                COALESCE(SUM(total), 0),
                COALESCE(SUM(cgst), 0),
                COALESCE(SUM(sgst), 0)
            FROM orders
            {_where(conditions)}
        """, params).fetchone()

    # Money is stored as REAL, so a raw SUM can come back as
    # 480.91999999999996. Round once here so every caller sees clean values.
    sales, cgst, sgst = round(sales, 2), round(cgst, 2), round(sgst, 2)

    return {
        "bills": bills,
        "sales": sales,
        "cgst": cgst,
        "sgst": sgst,
        "tax": round(cgst + sgst, 2),
        "average_bill": round(sales / bills, 2) if bills else 0,
    }


def get_today_summary(include_demo=False) -> dict:
    """Today's bills, sales, GST and average bill."""
    return get_date_summary(date.today(), include_demo=include_demo)


def get_date_summary(report_date: date, include_demo=False) -> dict:
    """Sales information for one specific date."""
    return _summary(*_bounds(order_date=report_date), include_demo=include_demo)


def get_month_summary(year: int, month: int, include_demo=False) -> dict:
    """Sales information for one calendar month."""
    first = date(year, month, 1)  # raises ValueError for a bad month
    next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    return _summary(
        *_bounds(start_date=first, end_date=next_month - timedelta(days=1)),
        include_demo=include_demo,
    )


def get_range_summary(start_date: date, end_date: date, include_demo=False) -> dict:
    """
    Sales information between two dates, inclusive.

    1 Sep to 11 Sep includes the entire day of 11 Sep.
    """
    return _summary(*_bounds(start_date=start_date, end_date=end_date), include_demo=include_demo)


# ---------------------------------------------------------------------
# Breakdowns
# ---------------------------------------------------------------------

def get_hourly_sales(target_date: date = None, include_demo=False) -> pd.DataFrame:
    """
    Orders and sales per hour for one date (all orders if None).
    """
    conditions, params = _date_conditions(
        "order_date", *_bounds(order_date=target_date), include_demo=include_demo
    )

    with get_connection() as conn:
        return pd.read_sql_query(f"""
            SELECT
                strftime('%H:00', order_date) AS hour,
                COUNT(*) AS orders_count,
                COALESCE(SUM(total), 0) AS sales
            FROM orders
            {_where(conditions)}
            GROUP BY hour
            ORDER BY hour ASC
        """, conn, params=params)


def get_daily_sales_trend(days: int = 14, end_date: date = None,
                          include_demo=False) -> pd.DataFrame:
    """
    Orders and sales for each of the last `days` CALENDAR days, ending on
    end_date (default: today), oldest first. Days with no sales appear
    with zeros — previously quiet days were left out, so a chart quietly
    joined Monday straight to Wednesday.
    """
    if days < 1:
        raise ValueError("days must be at least 1")

    last_day = end_date or date.today()
    first_day = last_day - timedelta(days=days - 1)
    conditions, params = _date_conditions(
        "order_date", *_bounds(start_date=first_day, end_date=last_day),
        include_demo=include_demo,
    )

    with get_connection() as conn:
        rows = conn.execute(f"""
            SELECT
                substr(order_date, 1, 10) AS sale_day,
                COUNT(*),
                COALESCE(SUM(total), 0)
            FROM orders
            {_where(conditions)}
            GROUP BY sale_day
        """, params).fetchall()

    by_day = {day: (count, sales) for day, count, sales in rows}
    records = []
    for offset in range(days):
        day = (first_day + timedelta(days=offset)).isoformat()
        count, sales = by_day.get(day, (0, 0))
        records.append({
            "order_date": day,
            "orders_count": count,
            "sales": round(sales, 2),
        })
    return pd.DataFrame(records, columns=["order_date", "orders_count", "sales"])


def get_payment_breakdown(start_date: date = None, end_date: date = None,
                          include_demo=False) -> pd.DataFrame:
    """
    Order count and sales per payment method.

    A lone start_date means that single day (kept as-is for existing
    callers; note get_order_items treats a lone start_date as "onward").
    """
    if start_date and not end_date:
        end_date = start_date
    conditions, params = _date_conditions(
        "order_date", *_bounds(start_date=start_date, end_date=end_date),
        include_demo=include_demo,
    )

    with get_connection() as conn:
        return pd.read_sql_query(f"""
            SELECT
                payment_method,
                COUNT(*) AS count,
                COALESCE(SUM(total), 0) AS total
            FROM orders
            {_where(conditions)}
            GROUP BY payment_method
            ORDER BY total DESC
        """, conn, params=params)


def get_category_sales(start_date: date = None, end_date: date = None,
                       include_demo=False) -> pd.DataFrame:
    """
    Units and pre-tax revenue per product category.

    A lone start_date means that single day, same as get_payment_breakdown.
    """
    if start_date and not end_date:
        end_date = start_date
    conditions, params = _date_conditions(
        "o.order_date", *_bounds(start_date=start_date, end_date=end_date),
        include_demo=include_demo, invoice_column="o.invoice_number",
    )

    with get_connection() as conn:
        return pd.read_sql_query(f"""
            SELECT
                COALESCE(p.category, 'Other') AS category,
                SUM(oi.quantity) AS quantity,
                COALESCE(SUM(COALESCE(oi.taxable_total, oi.total)), 0) AS revenue
            FROM order_items oi
            JOIN orders o ON o.id = oi.order_id
            LEFT JOIN products p ON p.id = oi.product_id
            {_where(conditions)}
            GROUP BY category
            ORDER BY revenue DESC
        """, conn, params=params)
