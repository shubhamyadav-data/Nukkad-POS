"""
Business details printed on bills: name, address, GSTIN and logo.

Until the owner changes something in Settings, every value comes from
config.py exactly as before, so an untouched install behaves the same.

Why old bills can never change:
  * Each bill's PDF is written to disk once, when the bill is created, and is
    only ever *read* afterwards (Settings > Bills opens / reprints that file).
  * billing.save_order() also attaches the profile that was in force to the
    order it returns, so even the download button shown right after billing
    reproduces that bill, not whatever the settings say a minute later.
  * A new logo is saved as a new file. The original is never overwritten.
"""

import logging
import re
from datetime import datetime
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import app_settings
from config import BASE_DIR, DEFAULT_CGST_RATE, DEFAULT_SGST_RATE, GSTIN, LOGO_PATH, SHOP_ADDRESS_LINES, SHOP_NAME
from db import get_connection

logger = logging.getLogger(__name__)

LOGO_DIR = BASE_DIR / "assets" / "logos"
MAX_LOGO_UPLOAD_BYTES = 1 * 1024 * 1024
MAX_LOGO_SIDE_PX = 1200

MAX_NAME_CHARS = 60
MAX_ADDRESS_LINES = 5
MAX_ADDRESS_LINE_CHARS = 80

# 2-digit state code, 5 letters, 4 digits, 1 letter, 1 entity code, "Z", 1 check character
GSTIN_PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

K_NAME = "business_name"
K_ADDRESS = "business_address"
K_GSTIN = "business_gstin"
K_LOGO = "business_logo"  # path relative to the app folder; empty = original logo
K_SHOW_NAME = "receipt_show_name"


def _resolve_logo(stored_value: str) -> tuple:
    """Return (path, is_default). Falls back to the original logo if the file is gone."""
    if stored_value:
        path = Path(stored_value)
        if not path.is_absolute():
            path = BASE_DIR / path
        if path.is_file():
            return path, False
        logger.warning("Saved logo %s is missing; using the original logo", path)
    return Path(LOGO_PATH), True


def get_business_profile() -> dict:
    """
    Current business details. Plain, JSON-friendly values so the dict can be
    stored on an order as a snapshot.
    """
    try:
        stored = app_settings.get_all()
    except Exception:
        # e.g. a script that never ran init_db(). Bills must still work.
        logger.warning("Could not read business settings; using config.py defaults", exc_info=True)
        stored = {}

    address = stored.get(K_ADDRESS, "\n".join(SHOP_ADDRESS_LINES))
    logo_path, logo_is_default = _resolve_logo(stored.get(K_LOGO, ""))
    return {
        "name": stored.get(K_NAME, SHOP_NAME),
        "address": address,
        "address_lines": [line.strip() for line in address.splitlines() if line.strip()],
        "gstin": stored.get(K_GSTIN, GSTIN),
        "logo_path": str(logo_path),
        "logo_is_default": logo_is_default,
        "show_name_on_receipt": stored.get(K_SHOW_NAME, "0") == "1",
    }


def normalise_gstin(value: str) -> str:
    return re.sub(r"\s+", "", value or "").upper()


def _clean_address(value: str) -> str:
    return "\n".join(line.strip() for line in (value or "").splitlines() if line.strip())


def _prepare_logo(data: bytes) -> Image.Image:
    """Validate an uploaded logo and return it as a size-limited RGBA image."""
    if len(data) > MAX_LOGO_UPLOAD_BYTES:
        raise ValueError("That logo file is too large. Please use one under 1 MB.")
    try:
        image = Image.open(BytesIO(data))
        if image.format not in ("PNG", "JPEG"):
            raise ValueError("Please upload a PNG or JPG image.")
        image.load()
        image = ImageOps.exif_transpose(image).convert("RGBA")
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("That file could not be read as an image. Please upload a PNG or JPG.") from exc
    image.thumbnail((MAX_LOGO_SIDE_PX, MAX_LOGO_SIDE_PX), Image.LANCZOS)
    return image


def _store_logo(image: Image.Image) -> str:
    """Write the logo as a NEW file (never overwrites) and return its app-relative path."""
    LOGO_DIR.mkdir(parents=True, exist_ok=True)
    path = LOGO_DIR / f"logo_{datetime.now():%Y%m%d_%H%M%S_%f}.png"
    image.save(path, format="PNG", optimize=True)
    return path.relative_to(BASE_DIR).as_posix()


def save_business_profile(name: str, address: str, gstin: str,
                          show_name_on_receipt: bool, logo_bytes: bytes = None) -> None:
    """
    Validate and save. Raises ValueError with a message meant for the cashier.
    Nothing is written unless every field is valid.
    """
    name = (name or "").strip()
    address = _clean_address(address)
    gstin = normalise_gstin(gstin)

    if not name:
        raise ValueError("Business name cannot be empty.")
    if len(name) > MAX_NAME_CHARS:
        raise ValueError(f"Business name is too long (maximum {MAX_NAME_CHARS} characters).")
    address_lines = address.splitlines()
    if len(address_lines) > MAX_ADDRESS_LINES:
        raise ValueError(f"Address can have at most {MAX_ADDRESS_LINES} lines.")
    if any(len(line) > MAX_ADDRESS_LINE_CHARS for line in address_lines):
        raise ValueError(f"Each address line can be at most {MAX_ADDRESS_LINE_CHARS} characters.")
    if gstin and not GSTIN_PATTERN.match(gstin):
        raise ValueError(
            "Enter a valid 15-character GSTIN. "
            "Leave it blank if you do not want it printed."
        )

    values = {
        K_NAME: name,
        K_ADDRESS: address,
        K_GSTIN: gstin,
        K_SHOW_NAME: "1" if show_name_on_receipt else "0",
    }
    if logo_bytes:
        values[K_LOGO] = _store_logo(_prepare_logo(logo_bytes))

    app_settings.set_many(values)
    logger.info("Business settings updated (applies to future bills only)")


def reset_logo_to_original() -> None:
    app_settings.set_many({K_LOGO: ""})
    logger.info("Business logo reset to the original")


# ---------------------------------------------------------------------------
# GST rates
#
# These live in the `settings` table (numeric values), not `app_settings`
# (text) — it's the same table billing.get_gst_rates() reads at the moment
# each bill is priced, so this is the one true place the rate is edited.
# Changing it here changes tomorrow's bills; every bill already made keeps
# the rate that was live when it was billed, baked into its stored PDF.
# ---------------------------------------------------------------------------

GST_MIN = Decimal("0")
GST_MAX = Decimal("20")  # generous upper bound; typical India GST slabs split to 0-14% each side


def get_gst_rates() -> dict:
    with get_connection() as conn:
        stored = dict(conn.execute(
            "SELECT key, value FROM settings WHERE key IN ('CGST_RATE', 'SGST_RATE')"
        ).fetchall())
    return {
        "cgst": float(stored.get("CGST_RATE", DEFAULT_CGST_RATE)),
        "sgst": float(stored.get("SGST_RATE", DEFAULT_SGST_RATE)),
    }


def _clean_rate(value, label: str) -> Decimal:
    try:
        rate = Decimal(str(value)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{label} must be a number.") from None
    if rate < GST_MIN or rate > GST_MAX:
        raise ValueError(f"{label} should be between {GST_MIN}% and {GST_MAX}%. Check the rate and try again.")
    return rate


def save_gst_rates(cgst, sgst) -> None:
    cgst_rate = _clean_rate(cgst, "CGST")
    sgst_rate = _clean_rate(sgst, "SGST")
    with get_connection() as conn:
        conn.executemany(
            "UPDATE settings SET value = ? WHERE key = ?",
            [(float(cgst_rate), "CGST_RATE"), (float(sgst_rate), "SGST_RATE")],
        )
    logger.info("GST rates updated to CGST %s%% / SGST %s%% (future bills only)", cgst_rate, sgst_rate)
