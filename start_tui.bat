@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "BOOTSTRAP_PY="
if exist ".venv\Scripts\python.exe" set "BOOTSTRAP_PY=.venv\Scripts\python.exe"
if not defined BOOTSTRAP_PY (
  for %%P in (py python python3) do (
    if not defined BOOTSTRAP_PY (
      where %%P >nul 2>&1 && set "BOOTSTRAP_PY=%%P"
    )
  )
)

if not defined BOOTSTRAP_PY (
  echo Python 3 was not found. Install Python and add it to PATH.
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  %BOOTSTRAP_PY% -m venv .venv || exit /b 1
)

set "PY_CMD=.venv\Scripts\python.exe"

"%PY_CMD%" -m pip install --upgrade pip >nul || exit /b 1
"%PY_CMD%" -m pip install -r requirements.txt || exit /b 1
"%PY_CMD%" -m playwright install chromium || exit /b 1

set "BACKEND_LOG=backend\backend_tui.log"
set "BACKEND_ERR=backend\backend_tui.err.log"
"%PY_CMD%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).read()" >nul 2>&1
if not errorlevel 1 (
  echo Backend already running on http://127.0.0.1:8000
  echo Reusing existing backend for TUI.
  goto launch_tui
)

start "Attendance Backend" /B "%PY_CMD%" -m uvicorn backend.app:app --host 0.0.0.0 --port 8000 1>"%BACKEND_LOG%" 2>"%BACKEND_ERR%"
set /a WAIT_TRIES=0
:wait_backend
"%PY_CMD%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).read()" >nul 2>&1
if not errorlevel 1 goto backend_ready
set /a WAIT_TRIES+=1
if %WAIT_TRIES% GEQ 30 goto backend_timeout
ping -n 2 127.0.0.1 >nul
goto wait_backend

:backend_ready
echo Backend ready.
goto launch_tui

:backend_timeout
echo Backend did not respond on http://127.0.0.1:8000/health within timeout.
echo Check logs:
echo   %~dp0%BACKEND_LOG%
echo   %~dp0%BACKEND_ERR%
echo Launching TUI anyway...

:launch_tui
"%PY_CMD%" backend\tui.py
