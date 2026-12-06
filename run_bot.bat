@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Please run install.bat first.
    pause
    exit /b 1
)
if not exist ".env" (
    echo No .env file found.
    echo Copy .env.example to .env and fill in your Telegram bot token.
    pause
    exit /b 1
)
.venv\Scripts\python.exe telegram_bot.py
echo.
echo The bot has stopped. Check bot.log for the reason.
pause
