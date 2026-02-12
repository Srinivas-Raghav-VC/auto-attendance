$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Resolve-PythonCommand {
  if (Test-Path ".\.venv\Scripts\python.exe") {
    return (Resolve-Path ".\.venv\Scripts\python.exe").Path
  }
  foreach ($candidate in @("py", "python", "python3")) {
    $cmd = Get-Command $candidate -ErrorAction SilentlyContinue
    if ($cmd) {
      return $candidate
    }
  }
  throw "Python 3 not found. Install Python and ensure python.exe is on PATH."
}

$pythonCmd = Resolve-PythonCommand
if (-not (Test-Path ".\.venv\Scripts\python.exe")) {
  & $pythonCmd -m venv .venv
}
$pythonCmd = (Resolve-Path ".\.venv\Scripts\python.exe").Path

& $pythonCmd -m pip install --upgrade pip | Out-Null
& $pythonCmd -m pip install -r requirements.txt
& $pythonCmd -m playwright install chromium

try {
  $null = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
  Write-Host "Backend already running on http://127.0.0.1:8000"
  Write-Host "Reusing existing backend."
  Start-Process "http://127.0.0.1:8000/"
  exit 0
} catch {
}

Write-Host "Starting backend + built-in web dashboard..."
Write-Host "Open: http://127.0.0.1:8000/"
& $pythonCmd -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
