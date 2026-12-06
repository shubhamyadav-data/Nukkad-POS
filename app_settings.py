"""
Tiny key/value store for text settings, kept in the local pos.db.

Used by the Settings screen for business details and printer choice.
(The older `settings` table stores numbers — GST rates — so it is left alone.)
"""

from db import get_connection


def get_all() -> dict:
    with get_connection() as conn:
        return dict(conn.execute("SELECT key, value FROM app_settings").fetchall())


def get(key: str, default=None):
    return get_all().get(key, default)


def set_many(values: dict) -> None:
    """Save several settings in one transaction — all of them or none."""
    with get_connection() as conn:
        conn.executemany(
            """
            INSERT INTO app_settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            [(key, str(value)) for key, value in values.items()],
        )
