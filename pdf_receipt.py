"""Compact receipt PDF generation for completed POS bills."""

from functools import lru_cache
from io import BytesIO

from pathlib import Path

from PIL import Image

from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from business import get_business_profile
from config import BASE_DIR, LOGO_PATH

EBILL_DIR = BASE_DIR / "monthly_sales" / "e-bill"

# The logo is printed about 58 mm tall, so 800 px on its long side is already
# ~350 dpi - far more than a thermal printer (203 dpi) or a phone can show.
# Embedding the original 1024x1536 file made every bill PDF ~800 KB; at 100
# bills a day that is roughly 28 GB a year. Resized, a bill is ~100 KB.
LOGO_EMBED_MAX_PX = 800


@lru_cache(maxsize=8)
def _resized_logo_png(path: str, modified_ns: int) -> bytes:
    """PNG bytes of the logo, shrunk (never enlarged) to LOGO_EMBED_MAX_PX."""
    with Image.open(path) as image:
        image = image.convert("RGBA")
        image.thumbnail((LOGO_EMBED_MAX_PX, LOGO_EMBED_MAX_PX), Image.LANCZOS)
        output = BytesIO()
        image.save(output, "PNG", optimize=True)
        return output.getvalue()


def _logo_reader(logo_path):
    """An ImageReader for the logo; falls back to the original file if it cannot be resized."""
    path = Path(logo_path)
    try:
        return ImageReader(BytesIO(_resized_logo_png(str(path), path.stat().st_mtime_ns)))
    except (OSError, ValueError):
        return ImageReader(str(path))

# ReportLab's built-in Helvetica has no ₹ glyph — it either prints a
# black square or (as here) gets worked around with "Rs " text. Bundling
# DejaVu Sans fixes that properly. Put DejaVuSans.ttf and
# DejaVuSans-Bold.ttf in a "fonts" folder next to this file.
FONT_DIR = BASE_DIR / "fonts"
FONT_REGULAR, FONT_BOLD, FONT_OBLIQUE = "Helvetica", "Helvetica-Bold", "Helvetica-Oblique"
RUPEE_SUPPORTED = False
FONT_SETS = [
    (FONT_DIR, "DejaVuSans", "DejaVuSans-Bold", "DejaVuSans-Oblique"),
    (BASE_DIR / "C:\\Windows\\Fonts", "arial", "arialbd", "ariali"),
]
for font_dir, regular_name, bold_name, oblique_name in FONT_SETS:
    try:
        pdfmetrics.registerFont(TTFont(regular_name, str(font_dir / f"{regular_name}.ttf")))
        pdfmetrics.registerFont(TTFont(bold_name, str(font_dir / f"{bold_name}.ttf")))
        pdfmetrics.registerFont(TTFont(oblique_name, str(font_dir / f"{oblique_name}.ttf")))
        FONT_REGULAR, FONT_BOLD, FONT_OBLIQUE = regular_name, bold_name, oblique_name
        RUPEE_SUPPORTED = True
        break
    except Exception:
        continue


def money(value) -> str:
    return f"₹{float(value):.2f}" if RUPEE_SUPPORTED else f"Rs {float(value):.2f}"


# The page height used to be a rough guess ("141 + items*9" mm) that
# badly underestimated how much this layout actually needs — tracing
# every draw call below shows a single-item receipt needs ~201mm, not
# the ~150mm the old formula gave it. Anything from SUBTOTAL down was
# being drawn below the bottom edge of the page and simply never
# appeared. These constants match what the function below actually
# draws, plus a small safety margin.
BASE_HEIGHT_MM = 208
PER_ITEM_HEIGHT_MM = 9  # matches the 7mm row spacing below + margin


def receipt_pdf_path(invoice: str) -> Path:
    """Where a bill's e-bill PDF lives. One rule, used for saving and for finding it again."""
    return EBILL_DIR / f"{invoice.replace('/', '-')}.pdf"


def _draw_logo(receipt, center, top, logo_path, use_original_layout):
    """
    Draw the logo with its top edge at `top`. Returns how far down to move
    before the next line of text.

    The default logo keeps its exact original placement (a 58mm box; the
    artwork has empty space at the bottom, so the text below
    tucks into it). Any other logo is scaled to fit a 58 x 51mm box and the
    text follows the logo's real height, so it can never overlap the text.
    """
    if not Path(logo_path).is_file():
        logo_path, use_original_layout = LOGO_PATH, True
    reader = _logo_reader(logo_path)
    if use_original_layout:
        logo_size = 58 * mm
        receipt.drawImage(
            reader,
            center - logo_size / 2,
            top - 58 * mm,
            width=logo_size,
            height=logo_size,
            preserveAspectRatio=True,
            mask="auto",
        )
        return 55 * mm

    image_w, image_h = reader.getSize()
    scale = min(58 * mm / image_w, 51 * mm / image_h)
    logo_w, logo_h = image_w * scale, image_h * scale
    receipt.drawImage(reader, center - logo_w / 2, top - logo_h,
                      width=logo_w, height=logo_h, mask="auto")
    return logo_h + 5 * mm


def create_receipt_pdf(order: dict) -> bytes:
    """Return a restaurant-style receipt PDF suitable for thermal printing."""
    width = 80 * mm

    # Business details are read now, at the moment the bill is made, so a
    # change in Settings reaches new bills. save_order() attaches the profile
    # it used to the order, so re-creating that same bill later (e.g. the
    # download button right after billing) gives the same result.
    profile = order.get("business") or get_business_profile()
    text_width = width - 8 * mm
    address_lines = [
        wrapped
        for line in profile["address_lines"]
        for wrapped in simpleSplit(line, FONT_REGULAR, 8, text_width)
    ]
    name_lines = (
        simpleSplit(profile["name"], FONT_BOLD, 10, text_width)
        if profile["show_name_on_receipt"] else []
    )
    # BASE_HEIGHT_MM was measured for two address lines and no name line;
    # anything beyond that needs extra page height or it is cut off.
    extra_mm = max(0, len(address_lines) - 2) * 4.5
    extra_mm += len(name_lines) * 5 + (1 if name_lines else 0)
    height = (BASE_HEIGHT_MM + len(order["items"]) * PER_ITEM_HEIGHT_MM + extra_mm) * mm
    output = BytesIO()
    receipt = canvas.Canvas(output, pagesize=(width, height))
    center = width / 2
    y = height - 9 * mm

    y -= _draw_logo(receipt, center, y, profile["logo_path"],
                    profile.get("logo_is_default", True))
    receipt.setFillColorRGB(0.02, 0.02, 0.02)
    if name_lines:
        receipt.setFont(FONT_BOLD, 10)
        for name_line in name_lines:
            receipt.drawCentredString(center, y, name_line)
            y -= 5 * mm
        y -= 1 * mm
    receipt.setFont(FONT_REGULAR, 8)
    for address_line in address_lines:
        receipt.drawCentredString(center, y, address_line)
        y -= 4.5 * mm
    y -= 2 * mm
    if profile["gstin"]:
        receipt.setFont(FONT_BOLD, 7.5)
        receipt.drawCentredString(center, y, f"GSTIN: {profile['gstin']}")
        y -= 6 * mm
    receipt.setDash(1, 2)
    receipt.line(3 * mm, y, width - 3 * mm, y)
    receipt.setDash()
    y -= 6 * mm

    receipt.setFont(FONT_BOLD, 7.5)
    receipt.drawString(3 * mm, y, "Bill No.")
    receipt.drawString(25 * mm, y, ":")
    receipt.drawRightString(width - 3 * mm, y, order["invoice"])
    y -= 4.5 * mm
    receipt.drawString(3 * mm, y, "Date")
    receipt.drawString(25 * mm, y, ":")
    receipt.drawRightString(width - 3 * mm, y, order["date"][:10])
    y -= 4.5 * mm
    receipt.drawString(3 * mm, y, "Time")
    receipt.drawString(25 * mm, y, ":")
    receipt.drawRightString(width - 3 * mm, y, order["date"][11:])
    y -= 4.5 * mm
    receipt.drawString(3 * mm, y, "Order Type")
    receipt.drawString(25 * mm, y, ":")
    receipt.drawRightString(width - 3 * mm, y, order["order_type"])
    y -= 6 * mm
    receipt.setDash(1, 2)
    receipt.line(3 * mm, y, width - 3 * mm, y)
    receipt.setDash()
    y -= 6 * mm

    receipt.setFont(FONT_BOLD, 7.5)
    receipt.drawString(3 * mm, y, "ITEM")
    receipt.drawRightString(48 * mm, y, "QTY")
    receipt.drawRightString(62 * mm, y, "UNIT")
    receipt.drawRightString(width - 3 * mm, y, "TOTAL")
    y -= 3 * mm
    receipt.setDash(1, 2)
    receipt.line(3 * mm, y, width - 3 * mm, y)
    receipt.setDash()
    y -= 5 * mm
    receipt.setFont(FONT_BOLD, 7.5)
    for item in order["items"]:
        receipt.drawString(3 * mm, y, item["product_name"][:20])
        receipt.drawRightString(48 * mm, y, str(item["quantity"]))
        receipt.drawRightString(62 * mm, y, money(item['price']))
        receipt.drawRightString(width - 3 * mm, y, money(item['total']))
        y -= 7 * mm

    receipt.setDash(1, 2)
    receipt.line(3 * mm, y, width - 3 * mm, y)
    receipt.setDash()
    y -= 5 * mm
    gst_inclusive = order.get("gst_inclusive", False)
    if gst_inclusive:
        receipt.drawString(3 * mm, y, "Menu prices include GST")
        y -= 4 * mm
    receipt.drawString(3 * mm, y, "TAXABLE VALUE" if gst_inclusive else "SUBTOTAL")
    receipt.drawRightString(width - 3 * mm, y, money(order['subtotal']))
    y -= 4 * mm
    receipt.drawString(3 * mm, y, f"CGST ({order['cgst_rate']}%)")
    receipt.drawRightString(width - 3 * mm, y, money(order['cgst']))
    y -= 4 * mm
    receipt.drawString(3 * mm, y, f"SGST ({order['sgst_rate']}%)")
    receipt.drawRightString(width - 3 * mm, y, money(order['sgst']))
    y -= 6 * mm
    receipt.setStrokeColorRGB(0.08, 0.08, 0.08)
    receipt.setLineWidth(1.4)
    receipt.line(3 * mm, y, width - 3 * mm, y)
    y -= 6 * mm
    receipt.setFillColorRGB(0.02, 0.02, 0.02)
    receipt.setFont(FONT_BOLD, 11)
    receipt.drawString(3 * mm, y, "GRAND TOTAL")
    receipt.drawRightString(width - 3 * mm, y, money(order['total']))
    y -= 6 * mm
    receipt.line(3 * mm, y, width - 3 * mm, y)
    y -= 7 * mm
    receipt.setFont(FONT_BOLD, 7.5)
    receipt.drawString(3 * mm, y, "Payment Mode")
    receipt.drawRightString(width - 3 * mm, y, order["payment"])
    y -= 8 * mm
    receipt.setStrokeColorRGB(0.08, 0.08, 0.08)
    receipt.setLineWidth(0.8)
    receipt.line(center - 19 * mm, y, center - 7 * mm, y)
    receipt.line(center + 7 * mm, y, center + 19 * mm, y)
    receipt.drawCentredString(center, y - 1 * mm, "*")
    y -= 7 * mm
    receipt.setFont(FONT_BOLD, 11)
    receipt.drawCentredString(center, y, "THANK YOU")
    y -= 5 * mm
    receipt.setFont(FONT_OBLIQUE, 10)
    receipt.drawCentredString(center, y, "Visit Again!")

    receipt.save()
    return output.getvalue()


def save_receipt_pdf(order: dict) -> str:
    """Save a completed bill as an e-bill and return its file path."""
    EBILL_DIR.mkdir(parents=True, exist_ok=True)
    file_path = receipt_pdf_path(order["invoice"])
    file_path.write_bytes(create_receipt_pdf(order))
    return str(file_path)
