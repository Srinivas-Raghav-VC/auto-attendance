# IIIT Kottayam LMS Automation

This project now supports:
- Smart login (saved session + optional cookie import + fallback credential login)
- Reliable BBB join flow (with stricter detection and explicit failure when client does not open)
- Network diagnostics (preflight and error hints)
- Background execution (`/join-class-async`)
- Class scheduling (once/daily/weekly/interval)
- Per-date class exceptions for recurring schedules (`cancel` and `move` for prepone/postpone)
- Built-in web dashboard served by backend (`/`)
- Rich TUI (`backend/tui.py`)
- Attendance alerts (desktop popups + optional SMTP email)
- Desktop app mode (`backend/desktop_app.py`) as a lightweight alternative to Electron
- Optional Whisper live listening mode for attendance keyword cues

## Quick Start (Windows)

### Web users (backend + frontend in one command)
```bat
cd /d D:\attendance
start_web.bat
```
Open `http://127.0.0.1:8000/`

### TUI users (single command)
```bat
cd /d D:\attendance
start_tui.bat
```

### Desktop app users (single command)
```bat
cd /d D:\attendance
start_desktop.bat
```

## Quick Start (macOS / Linux)

### Web
```bash
cd /path/to/attendance
./start_web.sh
```

### TUI
```bash
cd /path/to/attendance
./start_tui.sh
```

### Desktop app
```bash
cd /path/to/attendance
./start_desktop.sh
```

## Quick Start (PowerShell on Windows)

```powershell
cd D:\attendance
.\start_web.ps1
# or
.\start_tui.ps1
# or
.\start_desktop.ps1
```

## Your exact class URL run

```bat
cd /d D:\attendance
.\.venv\Scripts\activate
python backend\browser.py --class-url "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908" --username "YOUR_USERNAME" --password "YOUR_PASSWORD" --audio-mode "listen-only" --headless --low-resource
```

For debug with visible browser:
```bat
python backend\browser.py --class-url "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908" --username "YOUR_USERNAME" --password "YOUR_PASSWORD" --audio-mode "listen-only" --headful --low-resource
```

If Windows says `'source' is not recognized`, use:
```bat
.\.venv\Scripts\activate
```

## Cookie Import

Export cookies via Cookie-Editor JSON and run:

```bat
python backend\browser.py --class-url "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908" --cookies-file "D:\attendance\cookies.json" --audio-mode "listen-only" --headless
```

## API Endpoints

- `GET /health`
- `GET /runs?limit=20`
- `POST /network-check`
- `GET /audio-devices` (enumerate input devices + loopback recommendation)
- `POST /audio-test` (capture a short chunk and report peak/rms)
- `POST /audio-calibrate` (sample audio and suggest `whisper_min_peak`)
- `POST /join-class` (waits for completion)
- `POST /join-class-async` (returns immediately, background run)
- `GET /schedules`
- `POST /schedules`
- `PATCH /schedules/{id}` with `{ "enabled": true|false }`
- `DELETE /schedules/{id}`
- `GET /schedule-exceptions?schedule_id=<id>`
- `POST /schedules/{id}/exceptions` (`cancel` or `move`)
- `PATCH /schedule-exceptions/{id}` with `{ "active": true|false }`
- `DELETE /schedule-exceptions/{id}`

## Scheduling Examples

### Once at a datetime
```json
{
  "name": "MLOps One-time",
  "schedule_type": "once",
  "timezone": "Asia/Kolkata",
  "run_at": "2026-02-12T09:30:00",
  "payload": {
    "class_url": "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908",
    "audio_mode": "listen-only",
    "headless": true
  }
}
```

### Daily
```json
{
  "name": "Daily MLOps",
  "schedule_type": "daily",
  "timezone": "Asia/Kolkata",
  "daily_time": "09:00",
  "payload": {
    "class_url": "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908",
    "audio_mode": "listen-only",
    "headless": true
  }
}
```

### Weekly (example: Mon/Wed/Fri)
```json
{
  "name": "MLOps Weekly",
  "schedule_type": "weekly",
  "timezone": "Asia/Kolkata",
  "daily_time": "09:00",
  "weekdays": ["mon", "wed", "fri"],
  "payload": {
    "class_url": "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908",
    "audio_mode": "listen-only",
    "headless": true,
    "attendance_assist": true,
    "attendance_auto_respond": false
  }
}
```

### Cancel one class date from recurring schedule
```json
{
  "change_type": "cancel",
  "original_local_date": "2026-02-20",
  "note": "Faculty on leave"
}
```

### Move one class date (prepone/postpone) from recurring schedule
```json
{
  "change_type": "move",
  "original_local_date": "2026-02-20",
  "new_run_at": "2026-02-21T11:30:00",
  "note": "Shifted due to exam"
}
```

### Every N minutes
```json
{
  "name": "Lab Auto-Join",
  "schedule_type": "interval",
  "timezone": "Asia/Kolkata",
  "interval_minutes": 60,
  "payload": {
    "class_url": "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908",
    "audio_mode": "listen-only",
    "headless": true
  }
}
```

## Attendance Assist (Best Practical Approach in 2026 for low resource)

For this project’s constraints, the most reliable low-resource method is:
- text/chat keyword monitoring
- cooldown-protected auto-response
- optional microphone mode for manual fallback

This avoids always-on local speech recognition load and keeps background runs lightweight.

Whisper status:
- Whisper-based live audio transcription is **available as an optional mode** (`whisper_assist=true`).
- Default remains text/chat monitoring for lowest resource usage.
- For silent listening, run headless + loopback input device:
  - Windows: WASAPI loopback / Stereo Mix / What-U-Hear
  - macOS: BlackHole virtual input
  - Linux: PulseAudio/PipeWire monitor input

Example (CLI):
```bat
python backend\browser.py --class-url "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908" --headless --low-resource --attendance-assist --whisper-assist --whisper-audio-source "loopback" --whisper-model "tiny" --whisper-notify-only --notify-desktop
```

If you explicitly want Whisper detections to trigger chat auto-response too:
```bat
python backend\browser.py --class-url "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908" --attendance-assist --whisper-assist --whisper-allow-auto-respond
```

Required packages for Whisper mode:
- `faster-whisper`
- `sounddevice`
- `ffmpeg` (system install)

Audio picker/test workflow:
1. Click `List Audio Devices` in Web/TUI and use the recommended loopback source.
2. Click `Test Audio Source` while any audio is playing from the class/system.
3. If signal is weak or noisy, click `Calibrate Threshold` to auto-set `whisper_min_peak`.
4. Re-run `Test Audio Source` and confirm `signal_detected=true` with a non-trivial `peak`.
5. Then enable `Whisper live listen` for actual attendance cue detection.

Per-course control:
- Keep attendance assist off globally, and enable it only in specific run/schedule payloads.
- In Web/TUI schedule table, each schedule now shows target, browser mode, and attendance mode (`off`, `on`, `notify-only`).

Recommended low-resource run with alerts only (no auto chat reply):
```bat
python backend\browser.py --class-url "https://lms.iiitkottayam.ac.in/mod/bigbluebuttonbn/view.php?id=14908" --audio-mode "listen-only" --headless --low-resource --attendance-assist --no-attendance-auto-respond --notify-desktop
```

To test it:
1. Run with `attendance_assist=true`
2. Send chat keyword from another account (`attendance`, `present`, `respond`)
3. Verify popup/email arrives and (if enabled) auto-response appears once per cooldown window.

SMTP env vars for email alerts:
- `LMS_NOTIFY_EMAIL_TO=you@example.com`
- `LMS_SMTP_HOST=smtp.gmail.com`
- `LMS_SMTP_PORT=587`
- `LMS_SMTP_USERNAME=you@example.com`
- `LMS_SMTP_PASSWORD=your_app_password`
- `LMS_SMTP_FROM=you@example.com`

## Network Diagnostics

`network_check` preflight probes LMS/target URLs before browser steps.
If network/DNS/timeout issues are detected, run fails fast with a clear hint.

## Notes

- `debug_artifacts/` stores screenshots from each stage.
- `backend/.lms_storage_state.json` stores reusable session state.
- Use `headless=true` for seamless background runs.
- Set `headful=true` only when you need visual debugging.
- Web/TUI now expose a clear browser mode selector: `Background (headless)` vs `Visible Chromium (headful)`.
