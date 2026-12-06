"""
Default configuration for the Corner Cup Cafe starter POS.

Every other file imports DATABASE_PATH from here instead of hardcoding
"pos.db". That one change fixes the most common Streamlit bug:
if you ever launch `streamlit run` from a different folder, a relative
path silently creates a *second, empty* database next to it and your
orders seem to disappear. This path always points at the folder this
file lives in, no matter where you run python from.
"""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATABASE_PATH = str(BASE_DIR / "pos.db")
LOG_PATH = str(BASE_DIR / "pos_errors.log")
LOGO_PATH = BASE_DIR / "assets" / "default_logo.png"

SHOP_NAME = "CORNER CUP CAFE"
RECEIPT_NAME = SHOP_NAME
SHOP_ADDRESS_LINES = []
GSTIN = ""

# Used only if the `settings` table is ever empty — normal operation
# always reads the live rates out of the database, not these.
DEFAULT_CGST_RATE = 2.5
DEFAULT_SGST_RATE = 2.5

INVOICE_PREFIX = "CC"