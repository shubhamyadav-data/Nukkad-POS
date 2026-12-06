"""
Printer support for Settings: list Windows printers, remember the chosen
printer and paper, print a test page, and reprint an existing bill PDF.

How printing works
------------------
The receipt PDF is drawn to an image at the printer's own resolution
(pypdfium2) and sent to the chosen printer through the normal Windows print
system (pywin32). That works with any installed printer driver and needs no
extra programs. The Windows-only parts are imported inside the functions that
use them, so this module — and billing — load fine on any computer.

The printer's own paper setting (Windows > Printer preferences) still decides
the physical paper. The "paper size" chosen here decides how wide the receipt
is drawn on it.
"""

import logging
import threading
from datetime import datetime
from io import BytesIO

from PIL import ImageOps

import app_settings

logger = logging.getLogger(__name__)

RECEIPT_WIDTH_MM = 80.0  # width of the receipt PDF made by pdf_receipt.py

# label -> how wide the receipt is printed, and whether blank paper at the
# bottom is trimmed (roll printers: yes — saves paper; sheets: no).
PAPER_SIZES = {
    "80 mm receipt roll": {"print_width_mm": 72.0, "trim": True},
    "58 mm receipt roll (small print)": {"print_width_mm": 48.0, "trim": True},
    "A4 sheet (receipt centred at top)": {"print_width_mm": RECEIPT_WIDTH_MM, "trim": False},
}
DEFAULT_PAPER = "80 mm receipt roll"

K_PRINTER = "printer_name"
K_PAPER = "printer_paper"

WINDOWS_ONLY_HINT = (
    "Printing works on the Windows billing computer. If this is that computer, "
    "double-click install.bat once more to install the printing components."
)


class PrinterError(RuntimeError):
    """A problem that can be shown to the cashier as-is."""


# ---------------------------------------------------------------------------
# Saved settings
# ---------------------------------------------------------------------------

def get_printer_settings() -> dict:
    stored = app_settings.get_all()
    paper = stored.get(K_PAPER, DEFAULT_PAPER)
    return {
        "printer": stored.get(K_PRINTER, ""),
        "paper": paper if paper in PAPER_SIZES else DEFAULT_PAPER,
    }


def save_printer_settings(printer: str, paper: str) -> None:
    if not printer:
        raise ValueError("Please choose a printer first.")
    if paper not in PAPER_SIZES:
        raise ValueError("Please choose a paper size.")
    app_settings.set_many({K_PRINTER: printer, K_PAPER: paper})
    logger.info("Printer settings saved: %s / %s", printer, paper)


# ---------------------------------------------------------------------------
# Listing printers
# ---------------------------------------------------------------------------

def list_printers() -> tuple:
    """([{"name", "is_default"}, ...], error_message_or_None)"""
    try:
        import win32print
    except ImportError:
        return [], WINDOWS_ONLY_HINT
    try:
        flags = win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS
        names = sorted({row[2] for row in win32print.EnumPrinters(flags, None, 1)}, key=str.casefold)
        try:
            default = win32print.GetDefaultPrinter()
        except Exception:
            default = None
    except Exception as exc:
        logger.exception("Could not list printers")
        return [], f"Could not read the printer list: {exc}"
    return [{"name": name, "is_default": name == default} for name in names], None


# ---------------------------------------------------------------------------
# Is the printer connected?
# ---------------------------------------------------------------------------

# Printer status flags from Windows (winspool.h)
_PAUSED = 0x1
_ERROR = 0x2
_PAPER_JAM = 0x8
_PAPER_OUT = 0x10
_PAPER_PROBLEM = 0x40
_OFFLINE = 0x80
_NOT_AVAILABLE = 0x1000
_USER_INTERVENTION = 0x100000
_DOOR_OPEN = 0x400000
_ATTRIBUTE_WORK_OFFLINE = 0x400

_ATTENTION_FLAGS = [
    (_PAPER_OUT, "is out of paper"),
    (_PAPER_JAM, "has a paper jam"),
    (_PAPER_PROBLEM, "has a paper problem"),
    (_DOOR_OPEN, "has its cover open"),
    (_USER_INTERVENTION, "needs attention"),
    (_ERROR, "reports an error"),
    (_PAUSED, "is paused"),
]


def _status(level: str, title: str, detail: str = "") -> dict:
    """level: ok (green) | warn (orange) | bad (red) | off (grey)"""
    return {"level": level, "title": title, "detail": detail}


def _read_windows_status(printer: str) -> tuple:
    import win32print
    handle = win32print.OpenPrinter(printer)
    try:
        info = win32print.GetPrinter(handle, 2)
    finally:
        win32print.ClosePrinter(handle)
    return info["Status"], info["Attributes"]


def get_printer_status(printer: str, timeout: float = 2.0) -> dict:
    """
    What Windows says about the printer, as {"level", "title", "detail"}.

    The question is put to Windows in a background thread and given `timeout`
    seconds, so a network printer that is switched off can never freeze the
    billing screen.

    Windows only knows what the driver tells it. Some USB receipt printers keep
    saying "ready" after the cable is pulled, until something is printed.
    """
    if not printer:
        return _status("off", "No printer selected",
                       "Open Settings, then Printer Settings, to choose one.")
    try:
        import win32print  # noqa: F401
    except ImportError:
        return _status("off", "Printing is not available here", WINDOWS_ONLY_HINT)

    result = {}

    def ask():
        try:
            result["status"] = _read_windows_status(printer)
        except Exception as exc:
            result["error"] = exc

    worker = threading.Thread(target=ask, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        return _status("off", "Could not check the printer",
                       "Windows did not answer in time. It may be switched off or unreachable.")
    if "error" in result:
        exc = result["error"]
        code = getattr(exc, "winerror", None) or (exc.args[0] if getattr(exc, "args", None) else None)
        if code == 1801:  # ERROR_INVALID_PRINTER_NAME
            return _status("bad", "Printer not found",
                           f"“{printer}” is not installed on this computer any more. "
                           "It may have been removed or renamed.")
        logger.warning("Printer status check failed for %s: %s", printer, exc)
        return _status("off", "Could not check the printer", str(exc))

    status, attributes = result["status"]
    if status & (_OFFLINE | _NOT_AVAILABLE) or attributes & _ATTRIBUTE_WORK_OFFLINE:
        return _status("bad", "Printer not connected",
                       "Windows says the printer is offline. Check that it is switched on "
                       "and the cable is connected.")
    problems = [text for flag, text in _ATTENTION_FLAGS if status & flag]
    if problems:
        return _status("warn", "Printer needs attention", "The printer " + " and ".join(problems) + ".")
    return _status("ok", "Printer connected", "Ready to print.")


# ---------------------------------------------------------------------------
# PDF -> image (also used for the on-screen bill preview)
# ---------------------------------------------------------------------------

def render_pdf_pages(source, width_px: int) -> list:
    """
    Render every page of a PDF (file path or bytes) so it is `width_px` wide.
    Raises PrinterError if the PDF cannot be read or pypdfium2 is missing.
    """
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:
        raise PrinterError(
            "The PDF viewer component is missing. Double-click install.bat once more."
        ) from exc
    if not isinstance(source, (bytes, bytearray)):
        source = str(source)
    try:
        document = pdfium.PdfDocument(source)
        try:
            pages = []
            for index in range(len(document)):
                page = document[index]
                scale = width_px / page.get_width()
                pages.append(page.render(scale=scale).to_pil().convert("RGB"))
            return pages
        finally:
            document.close()
    except PrinterError:
        raise
    except Exception as exc:
        logger.exception("Could not read PDF")
        raise PrinterError("That PDF could not be read.") from exc


def trim_bottom(image, margin_px: int):
    """Cut blank paper below the last printed row, keeping a small margin."""
    bounds = ImageOps.invert(image.convert("L")).getbbox()
    if bounds is None:
        return image
    return image.crop((0, 0, image.width, min(image.height, bounds[3] + margin_px)))


def split_rows(image, max_height: int) -> list:
    """Split a tall image into page-sized slices."""
    max_height = max(1, int(max_height))
    return [
        image.crop((0, top, image.width, min(top + max_height, image.height)))
        for top in range(0, image.height, max_height)
    ]


def layout_width(paper: str, printable_px: int, dpi_x: int) -> tuple:
    """(print width in pixels, left offset) — centred, never wider than the printer allows."""
    wanted = round(PAPER_SIZES[paper]["print_width_mm"] / 25.4 * dpi_x)
    if printable_px <= wanted * 1.03:
        # Within a few percent (e.g. 576 dots vs a computed 575): use it all,
        # so the image is drawn 1:1 and thermal text stays sharp.
        return max(1, printable_px), 0
    width = max(1, min(printable_px, wanted))
    return width, (printable_px - width) // 2


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

def print_pdf(source, printer: str, paper: str, job_name: str = "Corner Cup Cafe POS") -> None:
    """
    Print a PDF (file path or bytes) on the named Windows printer.
    Raises PrinterError with a readable message on any failure.
    """
    if not printer:
        raise PrinterError("No printer is selected. Choose one in Settings > Printer Settings.")
    if paper not in PAPER_SIZES:
        paper = DEFAULT_PAPER

    try:
        import win32con
        import win32ui
        from PIL import ImageWin
    except ImportError as exc:
        raise PrinterError(WINDOWS_ONLY_HINT) from exc

    dc = None
    document_started = False
    try:
        dc = win32ui.CreateDC()
        dc.CreatePrinterDC(printer)
        printable_w = dc.GetDeviceCaps(win32con.HORZRES)
        printable_h = dc.GetDeviceCaps(win32con.VERTRES)
        dpi_x = dc.GetDeviceCaps(win32con.LOGPIXELSX)

        width, left = layout_width(paper, printable_w, dpi_x)
        pages = render_pdf_pages(source, width)

        dc.StartDoc(job_name)
        document_started = True
        for page in pages:
            if PAPER_SIZES[paper]["trim"]:
                page = trim_bottom(page, margin_px=round(6 / 25.4 * dpi_x))
            for piece in split_rows(page, printable_h):
                dc.StartPage()
                ImageWin.Dib(piece).draw(dc.GetHandleOutput(), (left, 0, left + piece.width, piece.height))
                dc.EndPage()
        dc.EndDoc()
        document_started = False
        logger.info("Printed %r on %s (%s)", job_name, printer, paper)
    except PrinterError:
        raise
    except Exception as exc:
        logger.exception("Printing failed on %s", printer)
        raise PrinterError(
            f"Could not print on “{printer}”. Check that it is switched on, connected "
            f"and has paper. ({exc})"
        ) from exc
    finally:
        if dc is not None:
            if document_started:
                try:
                    dc.AbortDoc()
                except Exception:
                    pass
            try:
                dc.DeleteDC()
            except Exception:
                pass


def build_test_pdf(printer: str, paper: str) -> bytes:
    """A short page for checking the printer, alignment and print width."""
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas

    from business import get_business_profile
    from pdf_receipt import FONT_BOLD, FONT_REGULAR

    width, height = 80 * mm, 80 * mm
    text_width = width - 8 * mm
    center = width / 2
    output = BytesIO()
    page = canvas.Canvas(output, pagesize=(width, height))

    y = height - 10 * mm
    page.setFont(FONT_BOLD, 10)
    for line in simpleSplit(get_business_profile()["name"], FONT_BOLD, 10, text_width):
        page.drawCentredString(center, y, line)
        y -= 5 * mm
    y -= 2 * mm
    page.setFont(FONT_BOLD, 15)
    page.drawCentredString(center, y, "TEST PRINT")
    y -= 8 * mm

    page.setFont(FONT_REGULAR, 8)
    for line in simpleSplit(f"Printer: {printer}", FONT_REGULAR, 8, text_width):
        page.drawCentredString(center, y, line)
        y -= 4 * mm
    page.drawCentredString(center, y, f"Paper: {paper}")
    y -= 4 * mm
    page.drawCentredString(center, y, datetime.now().strftime("%d %b %Y  %I:%M %p"))
    y -= 7 * mm

    # Width ruler: both end marks should be visible if nothing is cut off.
    page.setLineWidth(0.6)
    page.line(3 * mm, y, width - 3 * mm, y)
    page.line(3 * mm, y - 2 * mm, 3 * mm, y + 2 * mm)
    page.line(width - 3 * mm, y - 2 * mm, width - 3 * mm, y + 2 * mm)
    y -= 5 * mm
    page.drawCentredString(center, y, "|  edges should both be visible  |")
    y -= 7 * mm
    page.setFont(FONT_BOLD, 8)
    page.drawCentredString(center, y, "If you can read this,")
    y -= 4 * mm
    page.drawCentredString(center, y, "your printer is ready.")

    page.save()
    return output.getvalue()


def print_test_page(printer: str, paper: str) -> None:
    print_pdf(build_test_pdf(printer, paper), printer, paper, job_name="Corner Cup Cafe test print")
