"""Read and safely update the owner's local dashboard settings file."""

import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path

from dotenv import dotenv_values, set_key


def is_valid_dashboard_password(password: str) -> bool:
    return (
        len(password) >= 8
        and any(character.isalpha() for character in password)
        and any(character.isdigit() for character in password)
    )


def _read_values(env_path: Path) -> dict:
    return dotenv_values(env_path) if env_path.is_file() else {}


def _current_value(key: str, values: dict, default: str = "") -> str:
    if key in os.environ:
        return os.environ[key]
    value = values.get(key)
    return default if value is None else value


def read_settings(env_path: Path) -> dict:
    values = _read_values(Path(env_path))
    return {
        "password_configured": is_valid_dashboard_password(
            _current_value("DASHBOARD_PASSWORD", values)
        ),
        "telegram_token_configured": bool(_current_value("TELEGRAM_BOT_TOKEN", values)),
        "allowed_user_ids": _current_value("TELEGRAM_ALLOWED_USER_IDS", values),
        "daily_report_time": _current_value("DAILY_REPORT_TIME", values, "22:00") or "22:00",
    }


def _normalise_user_ids(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    parts = [part.strip() for part in value.split(",")]
    if any(not part.isdigit() or int(part) <= 0 for part in parts):
        raise ValueError("Telegram user IDs must be positive numbers separated by commas.")
    return ", ".join(parts)


def save_settings(
    env_path: Path,
    *,
    new_password: str,
    new_bot_token: str,
    remove_bot_token: bool,
    allowed_user_ids: str,
    daily_report_time: str,
) -> bool:
    env_path = Path(env_path)
    values = _read_values(env_path)
    new_password = new_password.strip()
    new_bot_token = new_bot_token.strip()
    allowed_user_ids = _normalise_user_ids(allowed_user_ids)
    daily_report_time = daily_report_time.strip()

    if new_password and (
        not is_valid_dashboard_password(new_password)
        or "\n" in new_password
        or "\r" in new_password
    ):
        raise ValueError("Use a dashboard password with at least 8 characters, including a letter and a number.")
    if new_bot_token and not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", new_bot_token):
        raise ValueError("Enter the Telegram token exactly as BotFather provided it.")
    if remove_bot_token and new_bot_token:
        raise ValueError("Leave the new token field blank when removing the saved Telegram token.")
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", daily_report_time):
        raise ValueError("Enter the daily report time as 24-hour HH:MM, for example 22:00.")
    datetime.strptime(daily_report_time, "%H:%M")

    current_token = _current_value("TELEGRAM_BOT_TOKEN", values)
    current_ids = _current_value("TELEGRAM_ALLOWED_USER_IDS", values).strip()
    current_time = _current_value("DAILY_REPORT_TIME", values, "22:00") or "22:00"
    next_token = "" if remove_bot_token else new_bot_token or current_token
    telegram_changed = (
        next_token != current_token
        or allowed_user_ids != current_ids
        or daily_report_time != current_time
    )

    updates = {
        "TELEGRAM_ALLOWED_USER_IDS": allowed_user_ids,
        "DAILY_REPORT_TIME": daily_report_time,
    }
    if new_password:
        updates["DASHBOARD_PASSWORD"] = new_password
    if remove_bot_token or new_bot_token:
        updates["TELEGRAM_BOT_TOKEN"] = next_token

    file_descriptor, temporary_name = tempfile.mkstemp(
        prefix=".env.",
        suffix=".tmp",
        dir=env_path.parent,
    )
    os.close(file_descriptor)
    temporary_path = Path(temporary_name)
    try:
        if env_path.is_file():
            shutil.copyfile(env_path, temporary_path)
        for key, value in updates.items():
            success, _, _ = set_key(str(temporary_path), key, value, quote_mode="always")
            if not success:
                raise OSError(f"Could not write {key} to the settings file.")
        os.replace(temporary_path, env_path)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()

    return telegram_changed
