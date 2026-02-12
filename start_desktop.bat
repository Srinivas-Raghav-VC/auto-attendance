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

echo Starting LMS desktop app...
"%PY_CMD%" backend\desktop_app.py
