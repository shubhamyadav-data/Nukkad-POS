"""Excel export of completed POS orders - one workbook per calendar year."""

from datetime import datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from config import BASE_DIR

EXPORT_DIR = BASE_DIR / "monthly_sales"
ORDER_HEADERS = [
    "Invoice No.", "Date", "Order Type", "Taxable Value", "CGST", "SGST", "Total", "Payment"
]
ITEM_HEADERS = ["Invoice No.", "Product", "Quantity", "Unit Price", "Item Total"]


def _format_sheet(sheet, headers):
    header_fill = PatternFill("solid", fgColor="19312A")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for index, header in enumerate(headers, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = max(len(header) + 2, 15)


def export_order(order):
    """Append one saved order to the workbook for the year it was sold in.

    Returns the workbook path. Existing invoice numbers are skipped so a
    rerun or recovery operation cannot duplicate a bill.

    The file name comes from the order's own date (sales_2026.xlsx,
    sales_2027.xlsx, ...). It used to be hard-coded to sales_2026.xlsx, so
    every order from 2027 onward would have been filed under 2026.
    """
    order_date = datetime.strptime(order["date"], "%Y-%m-%d %H:%M:%S")
    EXPORT_DIR.mkdir(exist_ok=True)
    workbook_path = EXPORT_DIR / f"sales_{order_date.year}.xlsx"

    if workbook_path.exists():
        workbook = load_workbook(workbook_path)
    else:
        workbook = Workbook()
        workbook.active.title = "Orders"
        workbook.create_sheet("Order Items")
        workbook["Orders"].append(ORDER_HEADERS)
        workbook["Order Items"].append(ITEM_HEADERS)

    orders_sheet = workbook["Orders"]
    items_sheet = workbook["Order Items"]
    for index, header in enumerate(ORDER_HEADERS, start=1):
        orders_sheet.cell(row=1, column=index, value=header)
    for index, header in enumerate(ITEM_HEADERS, start=1):
        items_sheet.cell(row=1, column=index, value=header)
    existing_invoices = {row[0].value for row in orders_sheet.iter_rows(min_row=2)}

    if order["invoice"] not in existing_invoices:
        orders_sheet.append([
            order["invoice"], order["date"], order["order_type"],
            float(order["subtotal"]), float(order["cgst"]),
            float(order["sgst"]), float(order["total"]), order["payment"],
        ])
        for item in order["items"]:
            items_sheet.append([
                order["invoice"], item["product_name"], item["quantity"],
                float(item["price"]), float(item["total"]),
            ])

    _format_sheet(orders_sheet, ORDER_HEADERS)
    _format_sheet(items_sheet, ITEM_HEADERS)
    for sheet in (orders_sheet, items_sheet):
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, (int, float)):
                    cell.number_format = '₹#,##0.00'

    workbook.save(workbook_path)
    return workbook_path
