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
  echo "Reusing existing backend."
  echo "Open: http://127.0.0.1:8000/"
  exit 0
fi

echo "Open: http://127.0.0.1:8000/"
exec python -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
