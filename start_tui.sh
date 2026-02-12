#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m playwright install chromium

if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).read()" >/dev/null 2>&1; then
  echo "Backend already running on http://127.0.0.1:8000"
  echo "Reusing existing backend for TUI."
  python backend/tui.py
  exit 0
fi

python -m uvicorn backend.app:app --host 0.0.0.0 --port 8000 >/tmp/attendance_backend.log 2>&1 &
BACKEND_PID=$!

backend_ready=0
for _ in $(seq 1 30); do
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).read()" >/dev/null 2>&1; then
    backend_ready=1
    break
  fi
  sleep 1
done
if [ "$backend_ready" -eq 1 ]; then
  echo "Backend ready."
else
  echo "Backend did not respond on http://127.0.0.1:8000/health within timeout."
  echo "Check /tmp/attendance_backend.log for startup errors."
fi

cleanup() {
  kill "$BACKEND_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT

python backend/tui.py
