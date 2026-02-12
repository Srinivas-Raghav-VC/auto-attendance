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

"%PY_CMD%" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).read()" >nul 2>&1
if not errorlevel 1 (
  echo Backend already running on http://127.0.0.1:8000
  echo Reusing existing backend. Open: http://127.0.0.1:8000/
  start "" "http://127.0.0.1:8000/"
  exit /b 0
)

echo Starting backend + built-in web dashboard...
echo Open: http://127.0.0.1:8000/
"%PY_CMD%" -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
