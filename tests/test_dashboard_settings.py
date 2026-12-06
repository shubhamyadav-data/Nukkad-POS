import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import dotenv_values

from dashboard_settings import is_valid_dashboard_password, read_settings, save_settings


ENV_KEYS = (
    "DASHBOARD_PASSWORD",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_ALLOWED_USER_IDS",
    "DAILY_REPORT_TIME",
)


class DashboardSettingsTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {key: "" for key in ENV_KEYS})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.env_path = Path(self.temp_dir.name) / ".env"

    def test_saves_password_bot_settings_and_report_time(self):
        changed = save_settings(
            self.env_path,
            new_password="ExamplePass9",
            new_bot_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_123456789",
            remove_bot_token=False,
            allowed_user_ids="123456789, 987654321",
            daily_report_time="21:30",
        )

        self.assertTrue(changed)
        values = dotenv_values(self.env_path)
        self.assertEqual(values["DASHBOARD_PASSWORD"], "ExamplePass9")
        self.assertEqual(values["TELEGRAM_BOT_TOKEN"], "123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ_123456789")
        self.assertEqual(values["TELEGRAM_ALLOWED_USER_IDS"], "123456789, 987654321")
        self.assertEqual(values["DAILY_REPORT_TIME"], "21:30")
        for key in ENV_KEYS:
            os.environ.pop(key, None)
        self.assertTrue(read_settings(self.env_path)["telegram_token_configured"])

    def test_password_setup_is_optional_on_first_launch_but_validated_when_set(self):
        self.assertFalse(read_settings(self.env_path)["password_configured"])
        self.assertFalse(is_valid_dashboard_password(""))
        self.assertFalse(is_valid_dashboard_password("short1"))
        self.assertTrue(is_valid_dashboard_password("ExamplePass9"))

    def test_rejects_invalid_values_without_creating_env_file(self):
        valid = {
            "new_password": "",
            "new_bot_token": "",
            "remove_bot_token": False,
            "allowed_user_ids": "123456789",
            "daily_report_time": "22:00",
        }
        invalid_values = (
            {"new_password": "short1"},
            {"new_bot_token": "not-a-token"},
            {"allowed_user_ids": "not-a-number"},
            {"daily_report_time": "25:00"},
        )
        for invalid in invalid_values:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                save_settings(self.env_path, **(valid | invalid))
        self.assertFalse(self.env_path.exists())

    def test_removes_saved_bot_token(self):
        self.env_path.write_text("TELEGRAM_BOT_TOKEN='123456:ABCdef_123'\n", encoding="utf-8")

        changed = save_settings(
            self.env_path,
            new_password="",
            new_bot_token="",
            remove_bot_token=True,
            allowed_user_ids="123456789",
            daily_report_time="22:00",
        )

        self.assertTrue(changed)
        self.assertEqual(dotenv_values(self.env_path)["TELEGRAM_BOT_TOKEN"], "")


if __name__ == "__main__":
    unittest.main()
