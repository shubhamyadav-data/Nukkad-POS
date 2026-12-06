"""
All schema creation and connection handling lives here.
Nothing else in this project should call sqlite3.connect() directly —
that duplication is what let create_order.py and pos.py drift into two
separate copies of the same GST calculation. Import get_connection()
from this file everywhere else.

Run this file directly once to bring an existing pos.db up to
date:

    python db.py

It only ever creates tables/columns that are missing. It never drops
or rewrites a row, so it's safe to run against a database that already
has real orders in it.
"""

import sqlite3
import logging
from contextlib import contextmanager

from config import DATABASE_PATH

logger = logging.getLogger(__name__)


@contextmanager
def get_connection():
    """
    Opens one connection, commits on success, rolls back and re-raises
    on any error, and always closes — so a crash mid-order can never
    leave a half-written row behind.

    PRAGMA journal_mode = WAL is the important line. The counter
    (pos_app.py) writes to this file constantly; the owner's dashboard
    (dashboard_app.py) reads from it at the same time, possibly from
    his phone. Without WAL mode, SQLite's default journal makes the
    reader and the writer block each other, and you'll eventually hit
    "database is locked" — usually during your busiest hour. WAL lets
    reads and writes happen together safely.
    """
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 5000")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        logger.exception("Database error — transaction rolled back")
        raise
    finally:
        connection.close()


def _add_column_if_missing(cursor, table, column, definition):
    cursor.execute(f"PRAGMA table_info({table})")
    existing = {row[1] for row in cursor.fetchall()}
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        logger.info("Migrated: added %s.%s", table, column)


def init_db():
    with get_connection() as conn:
        cur = conn.cursor()

        cur.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                price REAL NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_number TEXT UNIQUE NOT NULL,
                order_date TEXT NOT NULL,
                order_type TEXT NOT NULL DEFAULT 'Takeaway',
                subtotal REAL NOT NULL,
                discount REAL NOT NULL DEFAULT 0,
                cgst REAL NOT NULL DEFAULT 0,
                sgst REAL NOT NULL DEFAULT 0,
                round_off REAL NOT NULL DEFAULT 0,
                total REAL NOT NULL,
                payment_method TEXT NOT NULL,
                gst_inclusive INTEGER NOT NULL DEFAULT 0
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL,
                product_id INTEGER NOT NULL,
                product_name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                total REAL NOT NULL,
                taxable_total REAL,
                FOREIGN KEY (order_id) REFERENCES orders(id),
                FOREIGN KEY (product_id) REFERENCES products(id)
            )
        """)

        cur.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value REAL NOT NULL
            )
        """)

        # Text settings for the Settings screen (business details, printer).
        # Kept separate from `settings` on purpose: that table's value column
        # is REAL (it holds the GST rates), so SQLite would turn text such as
        # "0123" into 123.0. Nothing here is read by the tax calculation.
        cur.execute("""
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)

        # Atomic per-financial-year invoice counter — see
        # billing._next_invoice_number() for why this replaces COUNT(*).
        cur.execute("""
            CREATE TABLE IF NOT EXISTS invoice_counters (
                financial_year TEXT PRIMARY KEY,
                last_number INTEGER NOT NULL DEFAULT 0
            )
        """)

        # Migrate an existing orders table (like yours) that predates
        # these columns, without touching any row already in it.
        _add_column_if_missing(cur, "orders", "order_type", "TEXT NOT NULL DEFAULT 'Takeaway'")
        _add_column_if_missing(cur, "orders", "discount", "REAL NOT NULL DEFAULT 0")
        _add_column_if_missing(cur, "orders", "round_off", "REAL NOT NULL DEFAULT 0")
        _add_column_if_missing(cur, "orders", "gst_inclusive", "INTEGER NOT NULL DEFAULT 0")
        _add_column_if_missing(cur, "order_items", "taxable_total", "REAL")

        cur.execute("SELECT COUNT(*) FROM settings")
        if cur.fetchone()[0] == 0:
            cur.executemany(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                [
                    ("GST_RATE", 5.0),
                    ("CGST_RATE", 2.5),
                    ("SGST_RATE", 2.5),
                    ("SERVICE_CHARGE", 0.0),
                ],
            )


def seed_menu_if_empty():
    """Only inserts the starting menu the very first time products is empty."""
    menu = [
        ("Americano", "Hot Brews", 99),
        ("Cappuccino", "Hot Brews", 130),
        ("Café Latte", "Hot Brews", 130),
        ("Flat White", "Hot Brews", 130),
        ("Café Mocha", "Hot Brews", 150),
        ("House Signature Coffee", "Hot Brews", 159),
        ("Iced Americano", "Cold Brews", 110),
        ("Iced Cappuccino", "Cold Brews", 120),
        ("Iced Café Latte", "Cold Brews", 120),
        ("Spanish Latte", "Cold Brews", 149),
        ("Iced Mocha", "Cold Brews", 159),
        ("House Signature Cold Coffee", "Cold Brews", 189),
    ]
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM products")
        if cur.fetchone()[0] == 0:
            cur.executemany(
                "INSERT INTO products (name, category, price) VALUES (?, ?, ?)",
                menu,
            )
            logger.info("Seeded starting menu (%d items)", len(menu))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")
    init_db()
    seed_menu_if_empty()
    print(f"Database ready at {DATABASE_PATH}")