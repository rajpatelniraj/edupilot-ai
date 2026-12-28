@echo off
setlocal
cd /d "%~dp0"
title EduPilot AI - Local setup
if not exist "frontend\templates\desk.html" goto missing
if not exist "backend\manage.py" goto missing
set "PRODUCTION=0"
set "DATABASE_URL="
set "ENABLE_LIVE_PAYMENTS=0"
set "PY=%CD%\.venv\Scripts\python.exe"
if exist "%PY%" goto deps
echo [1/4] Preparing Python 3.12 environment...
py -3.12 -m venv .venv 2>nul && goto deps
python -c "import sys; sys.exit(sys.version_info[:2] != (3,12))" || goto pythonerror
python -m venv .venv || goto fail
:deps
echo [2/4] Checking dependencies...
"%PY%" -m pip install --disable-pip-version-check -r backend\requirements.txt || goto fail
cd backend
echo [3/4] Updating the local database...
"%PY%" manage.py migrate --noinput || goto fail
"%PY%" manage.py check || goto fail
echo [4/4] Starting EduPilot AI. Keep this window open. Stop with Ctrl+C.
echo http://127.0.0.1:8000/
"%PY%" launch.py || goto fail
exit /b 0
:missing
echo Extract the entire project before running Setup.bat. Keep frontend and backend together.
goto fail
:pythonerror
echo Install Python 3.12 x64 with the Windows py launcher, then retry.
:fail
echo Setup stopped. Read the message above and see README.md for troubleshooting.
pause
exit /b 1
