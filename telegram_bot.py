"""
Corner Cup Cafe Telegram sales bot.

Run it with run_bot.bat (or: python telegram_bot.py) from the project folder.
It reads the same pos.db as the POS through reports.py and never
writes to it.

Settings (put them in a .env file next to this one - see .env.example):
  TELEGRAM_BOT_TOKEN         from @BotFather            (required)
  TELEGRAM_ALLOWED_USER_IDS  comma-separated numeric IDs allowed to use it
  DAILY_REPORT_TIME          24-hour HH:MM in IST, default 22:00
"""

import calendar
import logging
import os
import re
import sys
from datetime import date, datetime, timedelta

from dotenv import load_dotenv

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from reports import (
    get_date_summary,
    get_month_summary,
    get_range_summary,
    get_order_items,
    get_orders,
)
from business import get_business_profile
from config import BASE_DIR, SHOP_NAME as DEFAULT_SHOP_NAME


# ============================================================
# CONFIGURATION
# ============================================================

load_dotenv()

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

ALLOWED_USER_IDS = {
    int(user_id.strip())
    for user_id in os.getenv(
        "TELEGRAM_ALLOWED_USER_IDS",
        ""
    ).split(",")
    if user_id.strip().isdigit()
}


# ============================================================
# LOGGING AND SETTINGS HELPERS
# ============================================================
# The token is checked in main(), not at import time, so the helper
# functions in this file can be imported and tested without a token.

logger = logging.getLogger("pos.telegram")

DEFAULT_REPORT_TIME = "22:00"


def configure_logging():
    """Write to bot.log as well as the console, so errors survive a closed window."""
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
        handlers=[
            logging.FileHandler(BASE_DIR / "bot.log", encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )


def shop_name() -> str:
    return get_business_profile()["name"] or DEFAULT_SHOP_NAME


def parse_report_time(value):
    """Parse a 24-hour 'HH:MM' string into (hour, minute)."""

    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", value or "")

    if not match:
        raise ValueError(
            f"Invalid DAILY_REPORT_TIME {value!r}; use HH:MM, for example 22:00"
        )

    hour, minute = int(match.group(1)), int(match.group(2))

    if hour > 23 or minute > 59:
        raise ValueError(
            f"Invalid DAILY_REPORT_TIME {value!r}; hour must be 0-23 and minute 0-59"
        )

    return hour, minute


# ============================================================
# SECURITY
# ============================================================

def is_authorized(update: Update) -> bool:
    """Check whether the Telegram user is authorized."""

    if not update.effective_user:
        return False

    return update.effective_user.id in ALLOWED_USER_IDS


async def security_check(update: Update) -> bool:
    """Block unauthorized users."""

    if not is_authorized(update):

        if update.message:
            await update.message.reply_text(
                "🚫 Access denied.\n\n"
                "You are not authorized to use the "
                f"{shop_name()} sales bot."
            )

        return False

    return True


# ============================================================
# HELPER FUNCTIONS
# ============================================================

def money(value):
    """Format Indian Rupee amount."""

    return f"₹{float(value):,.2f}"


def format_items(
    report_date=None,
    start_date=None,
    end_date=None,
):
    """
    Return product-wise item sales.

    Items are sorted by quantity sold from highest to lowest.
    """

    df = get_order_items(
        order_date=report_date,
        start_date=start_date,
        end_date=end_date,
    )

    if df.empty:
        return "📦 ITEMS SOLD\n\nNo items sold."

    lines = [
        "📦 ITEMS SOLD",
        "",
    ]

    for _, row in df.iterrows():

        product = row["product_name"]
        quantity = int(row["quantity_sold"])

        lines.append(
            f"• {product} × {quantity}"
        )

    return "\n".join(lines)


def build_period_report(
    title,
    summary,
    report_date=None,
    start_date=None,
    end_date=None,
):
    """Build standard sales report."""

    message = (
        f"☕ {shop_name()}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"{title}\n\n"

        f"🧾 Bills: {summary['bills']}\n"
        f"💰 Sales: {money(summary['sales'])}\n"
        f"🧮 GST: {money(summary['tax'])}\n"
        f"📈 Avg Bill: {money(summary['average_bill'])}\n\n"
    )

    message += format_items(
        report_date=report_date,
        start_date=start_date,
        end_date=end_date,
    )

    return message


def parse_date_text(text):
    """Parse DD/MM/YY or DD/MM/YYYY."""

    parts = text.strip().split("/")

    if len(parts) != 3:
        raise ValueError("Invalid date")

    day = int(parts[0])
    month = int(parts[1])
    year = int(parts[2])

    if year < 100:
        year += 2000

    return date(
        year,
        month,
        day,
    )


async def report_failure(update, error):
    """
    Log the real error locally and tell the user something short and safe.
    (Raw exception text used to be sent to the chat, which can expose
    internal details and is no help to the person reading it.)
    """

    logger.error("Command failed", exc_info=error)

    await update.message.reply_text(
        "⚠️ Sorry, that report could not be generated.\n"
        "The details were saved to bot.log on the billing PC."
    )


# ============================================================
# /START
# ============================================================

async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    message = (
        f"☕ {shop_name()}\n\n"

        "Hello there 👋\n\n"

        f"Welcome to {shop_name()}\n"
        "Sales & Reports Bot.\n\n"

        "You can use this bot to check your cafe "
        "sales, payments, GST and order reports anytime.\n\n"

        "📊 SALES\n"
        "/today - Today's sales\n"
        "/yesterday - Yesterday's sales\n"
        "/weekly - This week's sales\n"
        "/lastweek - Last week's sales\n"
        "/monthly - This month's sales\n\n"

        "📅 CUSTOM REPORTS\n"
        "/date DD/MM/YY - Specific date\n"
        "/month MM/YYYY - Specific month\n"
        "/range DD/MM/YY to DD/MM/YY - Date range\n"
        "/summary - Current month summary\n"
        "/summary October - Selected month summary\n\n"

        "💳 OTHER\n"
        "/payments - Today's payments\n"
        "/top - Top 5 items\n"
        "/orders - Recent orders\n"
        "/gst - GST summary\n\n"

        "🔒 Your sales data is available only to authorized users."
    )

    await update.message.reply_text(message)


# ============================================================
# /TODAY
# ============================================================

async def today(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        summary = get_date_summary(
            today_date
        )

        message = build_period_report(
            f"📅 TODAY — {today_date.strftime('%d/%m/%Y')}",
            summary,
            report_date=today_date,
        )

        await update.message.reply_text(message)

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /YESTERDAY
# ============================================================

async def yesterday(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        report_date = (
            date.today() -
            timedelta(days=1)
        )

        summary = get_date_summary(
            report_date
        )

        if summary["bills"] == 0:

            await update.message.reply_text(
                f"☕ {shop_name()}\n\n"
                f"📅 Yesterday — "
                f"{report_date.strftime('%d/%m/%Y')}\n\n"
                "No sales recorded yesterday."
            )

            return

        message = build_period_report(
            (
                f"📅 YESTERDAY — "
                f"{report_date.strftime('%d/%m/%Y')}"
            ),
            summary,
            report_date=report_date,
        )

        await update.message.reply_text(message)

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /WEEKLY
# CURRENT SUNDAY → TODAY
# ============================================================

async def weekly(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        days_since_sunday = (
            today_date.weekday() + 1
        ) % 7

        start_date = (
            today_date -
            timedelta(days=days_since_sunday)
        )

        end_date = today_date

        summary = get_range_summary(
            start_date,
            end_date,
        )

        message = build_period_report(
            (
                "📊 THIS WEEK\n"
                f"{start_date.strftime('%d/%m/%Y')} → "
                f"{end_date.strftime('%d/%m/%Y')}"
            ),
            summary,
            start_date=start_date,
            end_date=end_date,
        )

        await update.message.reply_text(message)

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /LASTWEEK
# PREVIOUS COMPLETE SUNDAY → SATURDAY
# ============================================================

async def lastweek(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        days_since_sunday = (
            today_date.weekday() + 1
        ) % 7

        current_week_start = (
            today_date -
            timedelta(days=days_since_sunday)
        )

        last_week_end = (
            current_week_start -
            timedelta(days=1)
        )

        last_week_start = (
            last_week_end -
            timedelta(days=6)
        )

        summary = get_range_summary(
            last_week_start,
            last_week_end,
        )

        message = build_period_report(
            (
                "📊 LAST WEEK\n"
                f"{last_week_start.strftime('%d/%m/%Y')} → "
                f"{last_week_end.strftime('%d/%m/%Y')}"
            ),
            summary,
            start_date=last_week_start,
            end_date=last_week_end,
        )

        await update.message.reply_text(message)

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /MONTHLY
# CURRENT MONTH
# ============================================================

async def monthly(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        summary = get_month_summary(
            today_date.year,
            today_date.month,
        )

        start_date = date(
            today_date.year,
            today_date.month,
            1,
        )

        end_date = today_date

        month_name = today_date.strftime(
            "%B %Y"
        )

        message = build_period_report(
            f"📅 {month_name.upper()}",
            summary,
            start_date=start_date,
            end_date=end_date,
        )

        await update.message.reply_text(message)

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /DATE DD/MM/YY
# ============================================================

async def date_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    if not context.args:

        await update.message.reply_text(
            "Usage:\n"
            "/date DD/MM/YY\n\n"
            "Example:\n"
            "/date 20/09/26"
        )

        return

    try:

        report_date = parse_date_text(
            context.args[0]
        )

        summary = get_date_summary(
            report_date
        )

        if summary["bills"] == 0:

            await update.message.reply_text(
                f"☕ {shop_name()}\n\n"
                f"📅 {report_date.strftime('%d/%m/%Y')}\n\n"
                "No sales recorded for this date."
            )

            return

        message = build_period_report(
            f"📅 {report_date.strftime('%d/%m/%Y')}",
            summary,
            report_date=report_date,
        )

        await update.message.reply_text(message)

    except ValueError:

        await update.message.reply_text(
            "❌ Invalid date.\n\n"
            "Use:\n"
            "/date DD/MM/YY\n\n"
            "Example:\n"
            "/date 20/09/26"
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /MONTH MM/YYYY
# ============================================================

async def month_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    if not context.args:

        await update.message.reply_text(
            "Usage:\n"
            "/month MM/YYYY\n\n"
            "Example:\n"
            "/month 09/2026"
        )

        return

    try:

        value = context.args[0]

        parts = value.split("/")

        if len(parts) != 2:
            raise ValueError

        month = int(parts[0])
        year = int(parts[1])

        if month < 1 or month > 12:
            raise ValueError

        summary = get_month_summary(
            year,
            month,
        )

        start_date = date(
            year,
            month,
            1,
        )

        if month == 12:

            next_month = date(
                year + 1,
                1,
                1,
            )

        else:

            next_month = date(
                year,
                month + 1,
                1,
            )

        end_date = (
            next_month -
            timedelta(days=1)
        )

        # Don't include future dates
        today_date = date.today()

        if (
            year == today_date.year
            and month == today_date.month
        ):
            end_date = today_date

        message = build_period_report(
            (
                f"📅 "
                f"{start_date.strftime('%B %Y').upper()}"
            ),
            summary,
            start_date=start_date,
            end_date=end_date,
        )

        await update.message.reply_text(message)

    except ValueError:

        await update.message.reply_text(
            "❌ Invalid month.\n\n"
            "Use:\n"
            "/month MM/YYYY\n\n"
            "Example:\n"
            "/month 09/2026"
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /RANGE
# ============================================================

async def range_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    if not context.args:

        await update.message.reply_text(
            "Usage:\n"
            "/range DD/MM/YY to DD/MM/YY\n\n"
            "Example:\n"
            "/range 01/09/26 to 20/09/26"
        )

        return

    try:

        text = " ".join(
            context.args
        )

        match = re.match(
            r"^(\d{1,2}/\d{1,2}/\d{2,4})"
            r"\s+to\s+"
            r"(\d{1,2}/\d{1,2}/\d{2,4})$",
            text,
            re.IGNORECASE,
        )

        if not match:
            raise ValueError

        start_date = parse_date_text(
            match.group(1)
        )

        end_date = parse_date_text(
            match.group(2)
        )

        if start_date > end_date:
            raise ValueError

        summary = get_range_summary(
            start_date,
            end_date,
        )

        message = build_period_report(
            (
                "📅 CUSTOM RANGE\n"
                f"{start_date.strftime('%d/%m/%Y')} → "
                f"{end_date.strftime('%d/%m/%Y')}"
            ),
            summary,
            start_date=start_date,
            end_date=end_date,
        )

        await update.message.reply_text(message)

    except ValueError:

        await update.message.reply_text(
            "❌ Invalid range.\n\n"
            "Use:\n"
            "/range DD/MM/YY to DD/MM/YY\n\n"
            "Example:\n"
            "/range 01/09/26 to 20/09/26"
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /SUMMARY
# CURRENT MONTH OR SPECIFIC MONTH
# ============================================================

async def summary_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        # --------------------------------------------
        # Current month
        # --------------------------------------------

        if not context.args:

            year = today_date.year
            month = today_date.month

        else:

            value = " ".join(
                context.args
            ).strip()

            # ----------------------------------------
            # Try month name
            # ----------------------------------------

            month_number = None

            for month_index in range(1, 13):

                month_name = calendar.month_name[
                    month_index
                ]

                abbreviated_name = calendar.month_abbr[
                    month_index
                ]

                if value.lower() in (
                    month_name.lower(),
                    abbreviated_name.lower(),
                ):

                    month_number = month_index
                    break

            if month_number is not None:

                year = today_date.year
                month = month_number

            else:

                # ------------------------------------
                # Try MM/YYYY
                # ------------------------------------

                parts = value.split("/")

                if len(parts) != 2:
                    raise ValueError

                month = int(parts[0])
                year = int(parts[1])

                if month < 1 or month > 12:
                    raise ValueError

        summary = get_month_summary(
            year,
            month,
        )

        start_date = date(
            year,
            month,
            1,
        )

        if month == 12:

            next_month = date(
                year + 1,
                1,
                1,
            )

        else:

            next_month = date(
                year,
                month + 1,
                1,
            )

        if (
            year == today_date.year
            and month == today_date.month
        ):

            end_date = today_date

        else:

            end_date = (
                next_month -
                timedelta(days=1)
            )

        month_name = start_date.strftime(
            "%B %Y"
        )

        message = build_period_report(
            f"📅 {month_name.upper()} SUMMARY",
            summary,
            start_date=start_date,
            end_date=end_date,
        )

        await update.message.reply_text(message)

    except ValueError:

        await update.message.reply_text(
            "❌ Invalid month.\n\n"
            "Examples:\n"
            "/summary\n"
            "/summary October\n"
            "/summary September\n"
            "/summary 9/2026"
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /PAYMENTS
# TODAY'S PAYMENT BREAKDOWN
# ============================================================

async def payments(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        orders_df = get_orders()

        if orders_df.empty:

            await update.message.reply_text(
                f"☕ {shop_name()}\n\n"
                "💳 PAYMENTS TODAY\n\n"
                "No sales recorded today."
            )

            return

        orders_df["order_date"] = (
            orders_df["order_date"]
            .astype(str)
        )

        today_orders = orders_df[
            orders_df["order_date"].str.startswith(
                today_date.isoformat()
            )
        ]

        if today_orders.empty:

            await update.message.reply_text(
                f"☕ {shop_name()}\n\n"
                f"💳 PAYMENTS — "
                f"{today_date.strftime('%d/%m/%Y')}\n\n"
                "No sales recorded today."
            )

            return

        payment_series = (
            today_orders["payment_method"]
            .fillna("")
            .astype(str)
            .str.upper()
        )

        cash = today_orders[
            payment_series == "CASH"
        ]["total"].sum()

        upi = today_orders[
            payment_series == "UPI"
        ]["total"].sum()

        card = today_orders[
            payment_series == "CARD"
        ]["total"].sum()

        total = (
            cash +
            upi +
            card
        )

        message = (
            f"☕ {shop_name()}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"💳 PAYMENTS — "
            f"{today_date.strftime('%d/%m/%Y')}\n\n"

            f"💵 Cash: {money(cash)}\n"
            f"📱 UPI: {money(upi)}\n"
            f"💳 Card: {money(card)}\n\n"

            f"💰 TOTAL: {money(total)}"
        )

        await update.message.reply_text(
            message
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /TOP
# TOP 5 ITEMS — CURRENT MONTH
# ============================================================

async def top(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        start_date = date(
            today_date.year,
            today_date.month,
            1,
        )

        end_date = today_date

        df = get_order_items(
            start_date=start_date,
            end_date=end_date,
        )

        if df.empty:

            await update.message.reply_text(
                f"☕ {shop_name()}\n\n"
                "🏆 TOP ITEMS\n\n"
                "No sales recorded this month."
            )

            return

        df = df.sort_values(
            by="quantity_sold",
            ascending=False,
        ).head(5)

        medals = [
            "🥇",
            "🥈",
            "🥉",
            "4️⃣",
            "5️⃣",
        ]

        lines = [
            f"☕ {shop_name()}",
            "━━━━━━━━━━━━━━━━━━",
            (
                f"🏆 TOP 5 ITEMS — "
                f"{today_date.strftime('%B %Y')}"
            ),
            "",
        ]

        for index, (_, row) in enumerate(
            df.iterrows()
        ):

            lines.append(
                f"{medals[index]} "
                f"{row['product_name']}\n"
                f"   Sold: "
                f"{int(row['quantity_sold'])} "
                f"• Revenue: "
                f"{money(row['revenue'])}"
            )

        await update.message.reply_text(
            "\n".join(lines)
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /ORDERS
# RECENT 10 ORDERS
# ============================================================

async def orders(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        df = get_orders()

        if df.empty:

            await update.message.reply_text(
                f"☕ {shop_name()}\n\n"
                "🧾 RECENT ORDERS\n\n"
                "No orders found."
            )

            return

        df = df.head(10)

        lines = [
            f"☕ {shop_name()}",
            "━━━━━━━━━━━━━━━━━━",
            "🧾 RECENT ORDERS",
            "",
        ]

        for _, row in df.iterrows():

            invoice = row["invoice_number"]

            order_date = str(
                row["order_date"]
            )

            if len(order_date) >= 16:
                order_date = order_date[:16]

            payment = row[
                "payment_method"
            ]

            total = row["total"]

            lines.append(
                f"🧾 {invoice}\n"
                f"   {order_date}\n"
                f"   {payment} • {money(total)}\n"
            )

        await update.message.reply_text(
            "\n".join(lines)
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# /GST
# CURRENT MONTH GST
# ============================================================

async def gst(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not await security_check(update):
        return

    try:

        today_date = date.today()

        summary = get_month_summary(
            today_date.year,
            today_date.month,
        )

        cgst = summary.get(
            "cgst",
            0,
        )

        sgst = summary.get(
            "sgst",
            0,
        )

        tax = summary.get(
            "tax",
            0,
        )

        message = (
            f"☕ {shop_name()}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"🧮 GST — "
            f"{today_date.strftime('%B %Y')}\n\n"

            f"🧾 Bills: {summary['bills']}\n"
            f"💰 Sales: {money(summary['sales'])}\n\n"

            f"CGST 2.5%: {money(cgst)}\n"
            f"SGST 2.5%: {money(sgst)}\n"
            "━━━━━━━━━━━━━━━━━━\n"
            f"🧮 Total GST: {money(tax)}"
        )

        await update.message.reply_text(
            message
        )

    except Exception as e:
        await report_failure(update, e)


# ============================================================
# AUTOMATIC DAILY REPORT
# ============================================================

async def send_daily_report(application):
    """
    Automatically send today's sales report
    to every authorized Telegram user.
    """

    try:

        today_date = date.today()

        summary = get_date_summary(
            today_date
        )

        message = build_period_report(
            (
                "🌙 DAILY SALES REPORT\n"
                f"📅 {today_date.strftime('%d/%m/%Y')}"
            ),
            summary,
            report_date=today_date,
        )

        for user_id in ALLOWED_USER_IDS:

            try:

                await application.bot.send_message(
                    chat_id=user_id,
                    text=message,
                )

                logger.info("Daily report sent to Telegram ID %s", user_id)

            except Exception as e:

                logger.error("Failed to send daily report to %s: %s", user_id, e)

    except Exception:

        logger.exception("Daily report failed")


async def send_pos_started_notice(application):
    """Notify authorized Telegram users that the POS launcher was started."""

    if not ALLOWED_USER_IDS:
        logger.error("POS-start notice not sent: no authorized Telegram IDs are configured.")
        return

    started_at = datetime.now().strftime("%d/%m/%Y %I:%M:%S %p")
    message = (
        "☕ POS app started on this PC\n"
        f"🕒 {started_at} (local time)"
    )

    for user_id in ALLOWED_USER_IDS:
        try:
            await application.bot.send_message(
                chat_id=user_id,
                text=message,
            )
            logger.info("POS-start notice sent to Telegram ID %s", user_id)
        except Exception:
            logger.exception("Failed to send POS-start notice to Telegram ID %s", user_id)


# ============================================================
# SCHEDULER SETUP
# ============================================================

async def post_init(
    application: Application
):
    """
    Start the APScheduler after Telegram's
    asyncio event loop has started.
    """

    scheduler = AsyncIOScheduler(
        timezone="Asia/Kolkata"
    )

    configured_time = os.getenv("DAILY_REPORT_TIME", DEFAULT_REPORT_TIME)

    try:
        hour, minute = parse_report_time(configured_time)
    except ValueError as error:
        logger.error("%s - using %s instead", error, DEFAULT_REPORT_TIME)
        hour, minute = parse_report_time(DEFAULT_REPORT_TIME)

    scheduler.add_job(
        send_daily_report,
        CronTrigger(
            hour=hour,
            minute=minute,
            timezone="Asia/Kolkata",
        ),
        args=[application],
        id="daily_report",
        replace_existing=True,
        # APScheduler's default grace period is 1 second, so a slightly
        # late wake-up would silently skip the report for the day.
        misfire_grace_time=3600,
        coalesce=True,
    )

    scheduler.start()

    # Keep a reference so the scheduler stays alive.
    application.bot_data["daily_report_scheduler"] = (
        scheduler
    )

    logger.info("Daily report scheduled for %02d:%02d IST.", hour, minute)

    if os.getenv("POS_STARTED") == "1":
        await send_pos_started_notice(application)


# ============================================================
# ERROR HANDLER
# ============================================================

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE
):

    logger.error("Telegram bot error", exc_info=context.error)


# ============================================================
# MAIN
# ============================================================

def main():

    configure_logging()

    if not BOT_TOKEN:
        sys.exit(
            "TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env "
            "and fill it in."
        )

    print("================================")
    print(f"{shop_name()} Telegram Bot")
    print("================================")

    print(
        f"Authorized Telegram IDs: "
        f"{len(ALLOWED_USER_IDS)}"
    )

    if not ALLOWED_USER_IDS:

        print(
            "WARNING: No authorized Telegram IDs configured."
        )

    print("Bot is starting...")

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    # --------------------------------------------------------
    # COMMAND HANDLERS
    # --------------------------------------------------------

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("today", today)
    )

    application.add_handler(
        CommandHandler("yesterday", yesterday)
    )

    application.add_handler(
        CommandHandler("weekly", weekly)
    )

    application.add_handler(
        CommandHandler("lastweek", lastweek)
    )

    application.add_handler(
        CommandHandler("monthly", monthly)
    )

    application.add_handler(
        CommandHandler("date", date_command)
    )

    application.add_handler(
        CommandHandler("month", month_command)
    )

    application.add_handler(
        CommandHandler("range", range_command)
    )

    application.add_handler(
        CommandHandler("summary", summary_command)
    )

    application.add_handler(
        CommandHandler("payments", payments)
    )

    application.add_handler(
        CommandHandler("top", top)
    )

    application.add_handler(
        CommandHandler("orders", orders)
    )

    application.add_handler(
        CommandHandler("gst", gst)
    )

    # --------------------------------------------------------
    # ERROR HANDLER
    # --------------------------------------------------------

    application.add_error_handler(
        error_handler
    )

    print("Starting Telegram polling...")

    # --------------------------------------------------------
    # START BOT
    # --------------------------------------------------------

    application.run_polling(
        drop_pending_updates=True
    )


# ============================================================
# START PROGRAM
# ============================================================

if __name__ == "__main__":
    main()