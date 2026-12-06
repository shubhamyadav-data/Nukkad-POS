@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Please run install.bat first.
    pause
    exit /b 1
)
if exist ".env" (
    .venv\Scripts\python.exe -c "from dotenv import load_dotenv; import os; load_dotenv(); raise SystemExit(0 if os.getenv('TELEGRAM_BOT_TOKEN') and any(x.strip().isdigit() for x in os.getenv('TELEGRAM_ALLOWED_USER_IDS', '').split(',')) else 1)"
    if not errorlevel 1 (
        set "POS_STARTED=1"
        start "Corner Cup Cafe Telegram Bot" /min ".venv\Scripts\python.exe" "telegram_bot.py"
        set "POS_STARTED="
    ) else (
        echo Telegram bot not configured. The POS will start without it.
    )
) else (
    echo Telegram bot not configured. Copy .env.example to .env and fill in the bot settings.
)
.venv\Scripts\python.exe -m streamlit run pos_app.py --server.address localhost --server.port 8502