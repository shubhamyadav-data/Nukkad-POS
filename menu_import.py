"""
Bring a whole menu in from a CSV file, with a preview first.

    python menu_import.py new_menu.csv                  # preview only, changes nothing
    python menu_import.py new_menu.csv --apply          # make the changes
    python menu_import.py new_menu.csv --apply --hide-missing

CSV columns: category, name, price (UTF-8, header row required). Categories and
items appear on the counter in the order they are listed here.

Rules that keep the shop safe
  * The default is a preview. Nothing changes unless you add --apply.
  * Items are matched by name ignoring capitals, accents and curly quotes, so
    "Cafe Latte" in the file finds "Café Latte" instead of creating a second one.
    An item that already exists keeps the spelling it has.
  * Items are never deleted. Items that are not in the file are left alone unless
    you add --hide-missing, which only hides them (the same as Manage Menu).
  * Old bills are never touched: every bill line keeps its own name and price.
  * Before applying, a backup of the database is saved in the "backups" folder,
    and all changes are made together or not at all.
"""
from __future__ import annotations

import argparse
import csv
import logging
import sqlite3
import sys
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import config
import db
import menu_admin
from menu_admin import same_text

logger = logging.getLogger(__name__)

BACKUP_DIR = config.BASE_DIR / "backups"


class MenuImportError(ValueError):
    """The file has problems. The message lists every one, with its line number."""


@dataclass
class Row:
    line: int
    category: str
    name: str
    price: float


@dataclass
class Action:
    kind: str                  # add | unchanged | price | category | both | reactivate | hide
    name: str
    category: str
    price: float
    product_id: int | None = None
    old_price: float | None = None
    old_category: str | None = None
    note: str = ""


def read_menu_csv(path) -> list[Row]:
    """Read and check the file. Raises MenuImportError listing every problem found."""
    problems, rows, seen = [], [], {}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        header = [h.strip().casefold() for h in (reader.fieldnames or [])]
        if header != ["category", "name", "price"]:
            raise MenuImportError(
                "The first line of the file must be exactly: category,name,price "
                f"(found: {','.join(reader.fieldnames or []) or 'an empty file'})")
        for number, record in enumerate(reader, start=2):      # line 1 is the header
            values = {k.strip().casefold(): (v or "").strip() for k, v in record.items() if k}
            if not any(values.values()):
                continue                                        # a blank line is fine
            try:
                name, category, price = menu_admin.clean_fields(
                    values["name"], values["category"], values["price"])
            except ValueError as error:
                problems.append(f"line {number}: {error}")
                continue
            key = same_text(name)
            if key in seen:
                problems.append(f"line {number}: “{name}” is already on line {seen[key]}")
                continue
            seen[key] = number
            rows.append(Row(number, category, name, price))
    if problems:
        raise MenuImportError("\n".join(problems))
    if not rows:
        raise MenuImportError("The file has no items.")
    return rows


def plan_import(rows: list[Row], hide_missing: bool = False) -> list[Action]:
    """Work out, without changing anything, what importing these rows would do."""
    products = menu_admin.list_products()
    by_key: dict[str, list[dict]] = {}
    for product in products:
        by_key.setdefault(same_text(product["name"]), []).append(product)
    clashes = [group for group in by_key.values() if len(group) > 1]
    if clashes:
        names = "; ".join(" / ".join(p["name"] for p in group) for group in clashes)
        raise MenuImportError(f"The menu already has items that differ only by accents or capitals: {names}. "
                              "Fix those in Settings > Manage Menu first.")

    categories = [p["category"] for p in products]
    actions, matched_ids = [], set()
    for row in rows:
        category = menu_admin._canonical_category(row.category, categories)
        if category not in categories:
            categories.append(category)
        existing = (by_key.get(same_text(row.name)) or [None])[0]
        if existing is None:
            actions.append(Action("add", row.name, category, row.price))
            continue
        matched_ids.add(existing["id"])
        price_differs = Decimal(str(existing["price"])) != Decimal(str(row.price))
        category_differs = same_text(existing["category"]) != same_text(category)
        note = "" if existing["name"] == row.name else f"keeps its name “{existing['name']}”"
        if not existing["active"]:
            kind = "reactivate"
        elif price_differs and category_differs:
            kind = "both"
        elif price_differs:
            kind = "price"
        elif category_differs:
            kind = "category"
        else:
            kind = "unchanged"
        actions.append(Action(kind, existing["name"], category if category_differs else existing["category"],
                              row.price, existing["id"], existing["price"], existing["category"], note))

    for product in products:
        if product["id"] not in matched_ids and product["active"]:
            actions.append(Action("hide" if hide_missing else "unchanged", product["name"], product["category"],
                                  product["price"], product["id"],
                                  note="not on the new list " + ("(will be hidden)" if hide_missing else "(left as it is)")))
    return actions


def backup_database(directory: Path | None = None) -> Path:
    """Save a consistent copy of the database (safe while the POS is open) and return its path."""
    directory = Path(directory or BACKUP_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"pos-before-menu-import-{datetime.now():%Y%m%d-%H%M%S}.db"
    source = sqlite3.connect(db.DATABASE_PATH)
    try:
        copy = sqlite3.connect(target)
        try:
            source.backup(copy)
        finally:
            copy.close()
    finally:
        source.close()
    return target


def _apply_action(conn, action: Action) -> None:
    if action.kind == "add":
        conn.execute("INSERT INTO products (name, category, price, active) VALUES (?, ?, ?, 1)",
                     (action.name, action.category, action.price))
    elif action.kind in ("price", "category", "both"):
        conn.execute("UPDATE products SET category = ?, price = ? WHERE id = ?",
                     (action.category, action.price, action.product_id))
    elif action.kind == "reactivate":
        conn.execute("UPDATE products SET category = ?, price = ?, active = 1 WHERE id = ?",
                     (action.category, action.price, action.product_id))
    elif action.kind == "hide":
        conn.execute("UPDATE products SET active = 0 WHERE id = ?", (action.product_id,))


CHANGING = {"add", "price", "category", "both", "reactivate", "hide"}


def apply_plan(actions: list[Action], backup: bool = True) -> dict:
    """Make the changes together (all or nothing). Returns counts and the backup path."""
    todo = [a for a in actions if a.kind in CHANGING]
    backup_path = backup_database() if backup and todo else None
    with db.get_connection() as conn:      # rolled back automatically if anything fails
        for action in todo:
            _apply_action(conn, action)
            logger.info("Menu import: %s %r (%s) %.2f", action.kind, action.name, action.category, action.price)
    counts: dict[str, int] = {}
    for action in actions:
        counts[action.kind] = counts.get(action.kind, 0) + 1
    return {"counts": counts, "backup": backup_path}


# ---------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------

_LABEL = {"add": "ADD", "unchanged": "same", "price": "PRICE", "category": "MOVE", "both": "PRICE+MOVE",
          "reactivate": "SHOW AGAIN", "hide": "HIDE"}


def describe(action: Action) -> str:
    text = f"{_LABEL[action.kind]:<10} {action.category} / {action.name}   INR {action.price:g}"
    if action.kind in ("price", "both"):
        text += f"   (was INR {action.old_price:g})"
    if action.kind in ("category", "both"):
        text += f"   (was in {action.old_category})"
    return text + (f"   [{action.note}]" if action.note else "")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Import a menu from a CSV file (preview unless --apply).")
    parser.add_argument("csv_file")
    parser.add_argument("--apply", action="store_true", help="make the changes (default: preview only)")
    parser.add_argument("--hide-missing", action="store_true",
                        help="hide items that are not in the file (never deletes them)")
    parser.add_argument("--no-backup", action="store_true", help="skip the database backup (not recommended)")
    args = parser.parse_args(argv)

    try:
        db.init_db()
        actions = plan_import(read_menu_csv(args.csv_file), args.hide_missing)
    except (MenuImportError, OSError) as error:
        print(f"Cannot import:\n{error}")
        return 1

    for action in actions:
        if action.kind != "unchanged" or action.note:
            print(describe(action))
    changes = sum(1 for a in actions if a.kind in CHANGING)
    print(f"\n{changes} change(s), {len(actions) - changes} item(s) already correct.")

    if not args.apply:
        print("Nothing was changed. Run again with --apply to make these changes.")
        return 0
    result = apply_plan(actions, backup=not args.no_backup)
    if result["backup"]:
        print(f"Backup saved: {result['backup']}")
    print("Done. Refresh the counter screen to see the new menu.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
