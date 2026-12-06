"""
Menu management for Settings > Manage Menu.

The only data source is the existing `products` table (and its `active`
column) — the same rows the counter screen sells from.

Rules that keep old bills safe:
  * Items are never deleted, only disabled. order_items points at products.
  * This file never reads or writes `orders` or `order_items`. Each bill line
    stores its own copy of the name and price, so changing a product here
    only affects orders created afterwards.
"""

import logging
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from billing import MENU_ORDER_SQL
from db import get_connection

logger = logging.getLogger(__name__)

MAX_NAME_CHARS = 60
MAX_CATEGORY_CHARS = 40
MAX_PRICE = Decimal("100000")


def _row_to_dict(row) -> dict:
    return {"id": row[0], "name": row[1], "category": row[2],
            "price": float(row[3]), "active": bool(row[4])}


def list_products() -> list:
    """Every product, including disabled ones, in the same order as the counter."""
    with get_connection() as conn:
        rows = conn.execute(
            f"SELECT id, name, category, price, active FROM products ORDER BY {MENU_ORDER_SQL}"
        ).fetchall()
    return [_row_to_dict(row) for row in rows]


def group_by_category(products: list) -> list:
    """[(category, [product, ...]), ...] in the order categories first appear."""
    groups = {}
    for product in products:
        groups.setdefault(product["category"], []).append(product)
    return list(groups.items())


def list_categories() -> list:
    return [category for category, _ in group_by_category(list_products())]


def same_text(text) -> str:
    """
    A key for deciding whether two names are the same item or category:
    ignores capitals, accents, curly apostrophes and extra spaces, so
    "Cafe Latte" is "Café Latte" and curly apostrophes match straight ones.
    """
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    return " ".join(text.casefold().split())


def _canonical_category(category: str, existing: list) -> str:
    """'hot brews' -> 'Hot Brews', so a typo in case can't create a second tab."""
    wanted = same_text(category)
    for known in existing:
        if same_text(known) == wanted:
            return known
    return category


def clean_fields(name, category, price) -> tuple:
    """Check one item's name, category and price on their own. Returns (name, category, price)."""
    name = " ".join((name or "").split())
    category = " ".join((category or "").split())

    if not name:
        raise ValueError("Item name cannot be empty.")
    if len(name) > MAX_NAME_CHARS:
        raise ValueError(f"Item name is too long (maximum {MAX_NAME_CHARS} characters).")
    if not category:
        raise ValueError("Please choose a category, or type a name for a new one.")
    if len(category) > MAX_CATEGORY_CHARS:
        raise ValueError(f"Category name is too long (maximum {MAX_CATEGORY_CHARS} characters).")

    try:
        amount = Decimal(str(price)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise ValueError("Price must be a number.") from None
    if amount <= 0:
        raise ValueError("Price must be more than 0.")
    if amount > MAX_PRICE:
        raise ValueError("Price is too high. Please check it.")
    return name, category, float(amount)


def _validate(name, category, price, exclude_id=None) -> tuple:
    name, category, price = clean_fields(name, category, price)
    products = list_products()
    category = _canonical_category(category, [p["category"] for p in products])
    for other in products:
        if other["id"] != exclude_id and same_text(other["name"]) == same_text(name):
            raise ValueError(f"There is already an item called “{other['name']}”.")
    return name, category, price


def add_product(name: str, category: str, price) -> int:
    """Add a new item (enabled). Returns its id."""
    name, category, price = _validate(name, category, price)
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO products (name, category, price, active) VALUES (?, ?, ?, 1)",
            (name, category, price),
        )
        product_id = cur.lastrowid
    logger.info("Menu: added %r (%s) at %.2f", name, category, price)
    return product_id


def update_product(product_id: int, name: str, category: str, price) -> bool:
    """
    Change an item's name, category and/or price. Returns True if anything
    changed. Applies to future orders only — see the module docstring.
    """
    name, category, price = _validate(name, category, price, exclude_id=product_id)
    with get_connection() as conn:
        row = conn.execute(
            "SELECT name, category, price FROM products WHERE id = ?", (product_id,)
        ).fetchone()
        if row is None:
            raise ValueError("That item no longer exists.")
        if (row[0], row[1], round(float(row[2]), 2)) == (name, category, price):
            return False
        conn.execute(
            "UPDATE products SET name = ?, category = ?, price = ? WHERE id = ?",
            (name, category, price, product_id),
        )
    logger.info("Menu: updated #%s %r -> %r (%s) %.2f", product_id, row[0], name, category, price)
    return True


def set_active(product_id: int, active: bool) -> None:
    """Enable or disable an item. Disabled items disappear from the counter screen."""
    with get_connection() as conn:
        cur = conn.execute(
            "UPDATE products SET active = ? WHERE id = ?", (1 if active else 0, product_id)
        )
        if cur.rowcount == 0:
            raise ValueError("That item no longer exists.")
    logger.info("Menu: #%s %s", product_id, "enabled" if active else "disabled")
