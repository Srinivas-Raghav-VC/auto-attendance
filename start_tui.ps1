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

$backendOut = Join-Path $PSScriptRoot "backend\backend_tui.log"
$backendErr = Join-Path $PSScriptRoot "backend\backend_tui.err.log"
try {
  $null = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
  Write-Host "Backend already running on http://127.0.0.1:8000"
  Write-Host "Reusing existing backend for TUI."
} catch {
  Start-Process `
    -FilePath $pythonCmd `
    -ArgumentList @("-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000") `
    -WorkingDirectory $PSScriptRoot `
    -WindowStyle Hidden `
    -RedirectStandardOutput $backendOut `
    -RedirectStandardError $backendErr
  $backendReady = $false
  for ($i = 0; $i -lt 30; $i++) {
    try {
      $null = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
      $backendReady = $true
      break
    } catch {
      Start-Sleep -Seconds 1
    }
  }
  if ($backendReady) {
    Write-Host "Backend ready."
  } else {
    Write-Warning "Backend did not respond on http://127.0.0.1:8000/health within timeout."
    Write-Warning "Check logs:"
    Write-Warning "  $backendOut"
    Write-Warning "  $backendErr"
  }
}

& $pythonCmd backend\tui.py
