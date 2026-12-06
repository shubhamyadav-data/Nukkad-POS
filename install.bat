@echo off
setlocal
cd /d "%~dp0"

echo Installing Corner Cup Cafe POS...
where python >nul 2>&1
if errorlevel 1 (
    echo Python 3 was not found. Install Python 3.11 or newer from https://www.python.org/downloads/
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv
    if errorlevel 1 goto :failed
)

.venv\Scripts\python.exe -m pip install --upgrade pip
if errorlevel 1 goto :failed
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 goto :failed
.venv\Scripts\python.exe db.py
if errorlevel 1 goto :failed

echo.
echo Installation complete.
echo Double-click run_pos.bat for the billing screen.
echo Double-click run_dashboard.bat for the owner dashboard.
echo Telegram sales bot: copy .env.example to .env and fill it in. It starts with run_pos.bat.
echo You can also start it separately with run_bot.bat.
pause
exit /b 0

:failed
echo.
echo Installation failed. Check the message above and try again.
pause
exit /b 1