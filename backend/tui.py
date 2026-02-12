import asyncio
import json
import os
from typing import Any, Dict, List

import httpx
from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical
from textual.widgets import Button, Checkbox, DataTable, Footer, Header, Input, Label, Log, Select, Static, TabPane, TabbedContent


DEFAULT_API_BASE = os.getenv("LMS_API_BASE", "http://127.0.0.1:8000")


class LMSTUI(App):
    CSS = """
    Screen {
      background: #0c1017;
      color: #e8eef7;
    }
    #root {
      padding: 1 3;
    }
    .panel {
      border: round #1e2d3d;
      padding: 1 2;
      margin-bottom: 1;
      background: #141b24;
    }
    .title {
      color: #60a5fa;
      text-style: bold;
      margin-bottom: 0;
    }
    .hint {
      color: #8b9ab5;
      margin-bottom: 1;
    }
    Label {
      color: #8b9ab5;
      margin-top: 1;
      margin-bottom: 0;
    }
    Input, Select {
      margin-bottom: 1;
      min-width: 24;
    }
    #status_line {
      color: #8b9ab5;
      margin-bottom: 1;
    }
    #log {
      height: 16;
      border: round #1e2d3d;
      background: #0e1319;
    }
    DataTable {
      height: 1fr;
      margin-bottom: 1;
    }
    Horizontal {
      height: auto;
    }
    Button {
      margin-right: 1;
      margin-bottom: 1;
    }
    """

    BINDINGS = [
        ("r", "refresh", "Refresh"),
        ("q", "quit", "Quit"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.api_base = DEFAULT_API_BASE
        self.client = httpx.AsyncClient(timeout=30.0)

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        with Container(id="root"):
            yield Static(f"API: {self.api_base}", id="status_line")
            with TabbedContent():
                with TabPane("Join Now"):
                    with Vertical(classes="panel"):
                        yield Static("Join Class", classes="title")
                        yield Static(
                            "Use class URL directly for fastest and most reliable join.",
                            classes="hint",
                        )
                        yield Label("Class URL")
                        yield Input(
                            "",
                            placeholder="https://lms.example.edu/mod/bigbluebuttonbn/view.php?id=...",
                            id="class_url",
                        )
                        with Horizontal():
                            with Vertical():
                                yield Label("Course URL (optional)")
                                yield Input("", placeholder="https://.../course/view.php?id=...", id="course_url")
                            with Vertical():
                                yield Label("Course Name (optional)")
                                yield Input("", placeholder="Course card name", id="course_name")

                        yield Static("Credentials", classes="title")
                        yield Static(
                            "Leave empty to reuse saved LMS session/cookies.",
                            classes="hint",
                        )
                        with Horizontal():
                            with Vertical():
                                yield Label("Username")
                                yield Input("", placeholder="LMS username", id="username")
                            with Vertical():
                                yield Label("Password")
                                yield Input("", placeholder="LMS password", password=True, id="password")

                        yield Static("Join Behavior", classes="title")
                        with Horizontal():
                            with Vertical():
                                yield Label("Audio Mode")
                                yield Select(
                                    options=[
                                        ("listen-only", "listen-only"),
                                        ("microphone", "microphone"),
                                        ("none", "none"),
                                    ],
                                    value="listen-only",
                                    id="audio_mode",
                                )
                            with Vertical():
                                yield Label("Browser Mode")
                                yield Select(
                                    options=[
                                        ("Background (headless)", "headless"),
                                        ("Visible Chromium (headful)", "headful"),
                                    ],
                                    value="headless",
                                    id="browser_mode",
                                )

                        yield Label("Notify Email (optional)")
                        yield Input("", placeholder="you@example.com", id="notify_email_to")
                        yield Label("Notify Subject Prefix")
                        yield Input("[LMS Automation]", placeholder="Subject prefix", id="notify_subject_prefix")

                        yield Static("Attendance + Whisper", classes="title")
                        yield Static(
                            "Recommended: start with notify-only, then test audio source before enabling auto actions.",
                            classes="hint",
                        )
                        with Horizontal():
                            with Vertical():
                                yield Label("Whisper Model")
                                yield Input("tiny", placeholder="tiny | base | small", id="whisper_model")
                            with Vertical():
                                yield Label("Whisper Language")
                                yield Input("en", placeholder="en", id="whisper_language")
                        with Horizontal():
                            with Vertical():
                                yield Label("Whisper Audio Source")
                                yield Input(
                                    "loopback",
                                    placeholder="loopback | device index | device name",
                                    id="whisper_audio_source",
                                )
                            with Vertical():
                                yield Label("Whisper Chunk Seconds")
                                yield Input("8", placeholder="8", id="whisper_chunk_sec")
                            with Vertical():
                                yield Label("Whisper Min Peak")
                                yield Input("0.0030", placeholder="0.0030", id="whisper_min_peak")
                        with Horizontal():
                            yield Checkbox("Attendance Assist", value=False, id="attendance_assist")
                            yield Checkbox("Attendance Auto Reply", value=True, id="attendance_auto_respond")
                            yield Checkbox("Whisper Listen", value=False, id="whisper_assist")
                            yield Checkbox("Whisper Notify-only", value=True, id="whisper_notify_only")
                        with Horizontal():
                            yield Checkbox("Low Resource Mode", value=True, id="low_resource_mode")
                            yield Checkbox("Force Fresh Login", value=False, id="force_login")
                            yield Checkbox("Desktop Notifications", value=True, id="notify_desktop")

                        with Horizontal():
                            yield Button("Run In Background", id="run_async", variant="success")
                            yield Button("Run And Wait", id="run_sync", variant="primary")
                            yield Button("Network Check", id="network_check", variant="warning")
                        with Horizontal():
                            yield Button("List Audio Devices", id="audio_devices", variant="default")
                            yield Button("Test Audio Source", id="audio_test", variant="warning")
                            yield Button("Auto Calibrate Threshold", id="audio_calibrate", variant="warning")
                            yield Button("Refresh Runs", id="refresh_runs", variant="default")

                    with Vertical(classes="panel"):
                        yield Static("Quick Help", classes="title")
                        yield Static(
                            "1) Set class URL and browser mode. "
                            "2) Run Network Check if login/join is slow. "
                            "3) Use List/Test/Calibrate for whisper audio before enabling whisper listen.",
                            classes="hint",
                        )
                        yield Static("Result / Logs", classes="title")
                        yield Log(id="log")
                with TabPane("Schedules"):
                    with Vertical(classes="panel"):
                        yield Static("Create Schedule", classes="title")
                        yield Static(
                            "Use weekly + exceptions for normal classes with cancellations/postponements.",
                            classes="hint",
                        )
                        yield Label("Schedule Name")
                        yield Input("", placeholder="e.g. Morning Data Structures", id="sch_name")
                        yield Label("Schedule Type")
                        yield Select(
                            options=[
                                ("once", "once"),
                                ("daily", "daily"),
                                ("weekly", "weekly"),
                                ("interval", "interval"),
                            ],
                            value="daily",
                            id="sch_type",
                        )
                        with Horizontal():
                            with Vertical():
                                yield Label("Timezone")
                                yield Input("Asia/Kolkata", placeholder="Timezone", id="sch_timezone")
                            with Vertical():
                                yield Label("Run At ISO (for once)")
                                yield Input("", placeholder="2026-02-12T09:30:00", id="sch_run_at")
                        with Horizontal():
                            with Vertical():
                                yield Label("Daily Time HH:MM")
                                yield Input("09:00", placeholder="09:00", id="sch_daily_time")
                            with Vertical():
                                yield Label("Weekdays (for weekly)")
                                yield Input("mon,tue,wed,thu,fri", placeholder="mon,wed,fri", id="sch_weekdays")
                            with Vertical():
                                yield Label("Interval Minutes")
                                yield Input("60", placeholder="60", id="sch_interval")
                            with Vertical():
                                yield Label("Early Join (min)")
                                yield Input("5", placeholder="5", id="sch_early_join")
                        with Horizontal():
                            yield Button("Create", id="sch_create", variant="success")
                            yield Button("Refresh", id="sch_refresh", variant="default")
                        with Horizontal():
                            yield Input("", placeholder="Schedule ID", id="sch_id")
                            yield Button("Enable", id="sch_enable", variant="primary")
                            yield Button("Disable", id="sch_disable", variant="warning")
                            yield Button("Delete", id="sch_delete", variant="error")
                        yield Static("Class Changes (Cancel / Prepone / Postpone)", classes="title")
                        with Horizontal():
                            with Vertical():
                                yield Label("Schedule ID")
                                yield Input("", placeholder="3", id="exc_schedule_id")
                            with Vertical():
                                yield Label("Class Date YYYY-MM-DD")
                                yield Input("", placeholder="2026-02-20", id="exc_date")
                        with Horizontal():
                            with Vertical():
                                yield Label("New Run ISO (for move)")
                                yield Input("", placeholder="2026-02-21T11:30:00", id="exc_run_at")
                            with Vertical():
                                yield Label("Note")
                                yield Input("", placeholder="Faculty moved class", id="exc_note")
                        with Horizontal():
                            yield Button("Cancel Date", id="exc_cancel", variant="warning")
                            yield Button("Move Date", id="exc_move", variant="primary")
                            yield Button("Refresh Changes", id="exc_refresh", variant="default")
                        with Horizontal():
                            with Vertical():
                                yield Label("Exception ID")
                                yield Input("", placeholder="17", id="exc_id")
                            yield Button("Enable Change", id="exc_enable", variant="primary")
                            yield Button("Disable Change", id="exc_disable", variant="warning")
                            yield Button("Delete Change", id="exc_delete", variant="error")
                    with Vertical(classes="panel"):
                        yield Static("Schedules", classes="title")
                        table = DataTable(id="schedules_table")
                        table.add_columns(
                            "ID",
                            "Name",
                            "Type",
                            "When",
                            "Early",
                            "Target",
                            "Browser",
                            "Assist",
                            "Enabled",
                            "Next Run",
                            "Last",
                        )
                        yield table
                        yield Static("Schedule Changes", classes="title")
                        exc_table = DataTable(id="exceptions_table")
                        exc_table.add_columns(
                            "ID",
                            "Schedule",
                            "Type",
                            "Class Date",
                            "Moved To (UTC)",
                            "Active",
                            "Executed",
                            "Next Run",
                            "Note",
                        )
                        yield exc_table
                with TabPane("Runs"):
                    with Vertical(classes="panel"):
                        yield Static("Recent Runs", classes="title")
                        run_table = DataTable(id="runs_table")
                        run_table.add_columns("ID", "Status", "Target", "Started", "Finished")
                        yield run_table
                        yield Button("Refresh Runs", id="refresh_runs_2", variant="default")
        yield Footer()

    async def on_mount(self) -> None:
        self.set_interval(10, self._auto_refresh)
        is_healthy = await self.refresh_all()
        if not is_healthy:
            await self._append_log(
                f"Backend API not reachable at {self.api_base}. "
                "Start backend with start_web/start_tui script, then press 'r' to refresh."
            )

    async def on_unmount(self) -> None:
        await self.client.aclose()

    async def action_refresh(self) -> None:
        await self.refresh_all()

    def _payload(self) -> Dict[str, Any]:
        def iv(id_: str) -> str:
            return self.query_one(f"#{id_}", Input).value.strip()

        def cv(id_: str) -> bool:
            return self.query_one(f"#{id_}", Checkbox).value

        payload: Dict[str, Any] = {
            "class_url": iv("class_url") or None,
            "course_url": iv("course_url") or None,
            "course_name": iv("course_name") or None,
            "username": iv("username") or None,
            "password": self.query_one("#password", Input).value or None,
            "audio_mode": str(self.query_one("#audio_mode", Select).value),
            "headless": str(self.query_one("#browser_mode", Select).value) == "headless",
            "low_resource_mode": cv("low_resource_mode"),
            "force_login": cv("force_login"),
            "attendance_assist": cv("attendance_assist"),
            "attendance_auto_respond": cv("attendance_auto_respond"),
            "whisper_assist": cv("whisper_assist"),
            "whisper_notify_only": cv("whisper_notify_only"),
            "whisper_model": iv("whisper_model") or "tiny",
            "whisper_language": iv("whisper_language") or "en",
            "whisper_audio_source": iv("whisper_audio_source") or "loopback",
            "whisper_chunk_sec": int(iv("whisper_chunk_sec") or "8"),
            "whisper_min_peak": float(iv("whisper_min_peak") or "0.003"),
            "notify_desktop": cv("notify_desktop"),
            "notify_email_to": iv("notify_email_to") or None,
            "notify_subject_prefix": iv("notify_subject_prefix") or None,
        }
        return payload

    async def _request(self, method: str, path: str, body: Dict[str, Any] | None = None) -> Dict[str, Any]:
        url = f"{self.api_base}{path}"
        response = await self.client.request(method, url, json=body)
        data: Dict[str, Any] = {}
        try:
            data = response.json()
        except Exception:
            pass
        if response.status_code >= 400:
            detail = data.get("detail") if isinstance(data, dict) else None
            raise RuntimeError(detail or f"HTTP {response.status_code}")
        return data

    async def _append_log(self, text: str) -> None:
        self.query_one("#log", Log).write_line(text)

    async def _run_join(self, async_mode: bool) -> None:
        payload = self._payload()
        if not payload.get("class_url") and not payload.get("course_url") and not payload.get("course_name"):
            await self._append_log("Set class_url or course_url or course_name.")
            return
        endpoint = "/join-class-async" if async_mode else "/join-class"
        data = await self._request("POST", endpoint, payload)
        await self._append_log(json.dumps(data, indent=2))
        await self.refresh_runs()

    async def _run_network_check(self) -> None:
        payload = self._payload()
        data = await self._request("POST", "/network-check", payload)
        await self._append_log(json.dumps(data, indent=2))

    async def _list_audio_devices(self) -> None:
        data = await self._request("GET", "/audio-devices")
        await self._append_log(json.dumps(data, indent=2))
        recommendation = data.get("audio", {}).get("recommended_loopback")
        if recommendation and isinstance(recommendation, dict):
            rec_name = str(recommendation.get("name", "")).strip()
            if rec_name:
                self.query_one("#whisper_audio_source", Input).value = rec_name
                await self._append_log(f"Set whisper audio source to recommended device: {rec_name}")

    async def _test_audio_source(self) -> None:
        source = self.query_one("#whisper_audio_source", Input).value.strip() or "loopback"
        chunk_sec_raw = self.query_one("#whisper_chunk_sec", Input).value.strip() or "8"
        min_peak_raw = self.query_one("#whisper_min_peak", Input).value.strip() or "0.003"
        try:
            chunk_sec = int(chunk_sec_raw)
        except ValueError:
            chunk_sec = 8
        try:
            min_peak = float(min_peak_raw)
        except ValueError:
            min_peak = 0.003
        req = {
            "source": source,
            "duration_sec": max(1, min(20, chunk_sec)),
            "sample_rate": 16000,
            "min_peak": min_peak,
        }
        data = await self._request("POST", "/audio-test", req)
        await self._append_log(json.dumps(data, indent=2))
        report = data.get("audio_test", {})
        if isinstance(report, dict):
            signal = report.get("signal_detected", False)
            peak = report.get("peak")
            await self._append_log(
                f"Audio test result: signal_detected={signal}, peak={peak}, device={report.get('device')}"
            )

    async def _calibrate_audio_source(self) -> None:
        source = self.query_one("#whisper_audio_source", Input).value.strip() or "loopback"
        chunk_sec_raw = self.query_one("#whisper_chunk_sec", Input).value.strip() or "8"
        try:
            chunk_sec = int(chunk_sec_raw)
        except ValueError:
            chunk_sec = 8
        req = {
            "source": source,
            "duration_sec": max(3, min(30, chunk_sec)),
            "sample_rate": 16000,
        }
        data = await self._request("POST", "/audio-calibrate", req)
        await self._append_log(json.dumps(data, indent=2))
        report = data.get("audio_calibration", {})
        if isinstance(report, dict):
            suggested = report.get("recommended_min_peak")
            if isinstance(suggested, (int, float)):
                self.query_one("#whisper_min_peak", Input).value = f"{float(suggested):.4f}"
                await self._append_log(f"Applied calibrated whisper_min_peak={float(suggested):.4f}")

    async def refresh_runs(self) -> None:
        data = await self._request("GET", "/runs?limit=20")
        table = self.query_one("#runs_table", DataTable)
        table.clear()
        for row in data.get("runs", []):
            table.add_row(
                str(row.get("id", "")),
                str(row.get("status", "")),
                str(row.get("course_name", "")),
                str(row.get("created_at", "")),
                str(row.get("finished_at", "")),
            )

    async def refresh_schedules(self) -> None:
        data = await self._request("GET", "/schedules")
        table = self.query_one("#schedules_table", DataTable)
        table.clear()
        for row in data.get("schedules", []):
            payload = row.get("payload") or {}
            target = str(payload.get("class_url") or payload.get("course_url") or payload.get("course_name") or "-")
            browser_mode = "headless" if payload.get("headless", True) else "headful"
            assist_mode = "on" if payload.get("attendance_assist", False) else "off"
            if payload.get("attendance_assist", False) and not payload.get("attendance_auto_respond", True):
                assist_mode = "notify-only"
            when = "-"
            if row.get("schedule_type") == "once":
                when = str(row.get("run_at_utc") or "-")
            elif row.get("schedule_type") == "daily":
                when = str(row.get("daily_time") or "-")
            elif row.get("schedule_type") == "weekly":
                days = ",".join(row.get("weekdays") or [])
                when = f"{row.get('daily_time') or '-'} [{days}]"
            elif row.get("schedule_type") == "interval":
                when = f"every {row.get('interval_minutes') or '-'} min"
            table.add_row(
                str(row.get("id", "")),
                str(row.get("name", "")),
                str(row.get("schedule_type", "")),
                when,
                str(row.get("early_join_minutes", "5")),
                target,
                browser_mode,
                assist_mode,
                str(row.get("enabled", "")),
                str(row.get("next_run_at", "")),
                str(row.get("last_status", "")),
            )

    async def refresh_health(self) -> bool:
        try:
            health = await self._request("GET", "/health")
        except Exception as exc:
            self.query_one("#status_line", Static).update(
                f"API: {self.api_base} | Health: unreachable ({exc})"
            )
            return False
        started = health.get("scheduler", {}).get("started", False)
        jobs = health.get("scheduler", {}).get("jobs_in_memory", 0)
        self.query_one("#status_line", Static).update(
            f"API: {self.api_base} | Health: {health.get('status')} | Scheduler: {'on' if started else 'off'} ({jobs} job(s))"
        )
        return True

    async def refresh_all(self) -> bool:
        is_healthy = await self.refresh_health()
        if not is_healthy:
            return False
        await self.refresh_runs()
        await self.refresh_schedules()
        await self.refresh_schedule_exceptions()
        return True

    async def _auto_refresh(self) -> None:
        try:
            await self.refresh_all()
        except Exception:
            pass

    async def refresh_schedule_exceptions(self) -> None:
        raw_id = self.query_one("#exc_schedule_id", Input).value.strip()
        path = "/schedule-exceptions"
        if raw_id:
            path = f"/schedule-exceptions?schedule_id={int(raw_id)}"
        data = await self._request("GET", path)
        table = self.query_one("#exceptions_table", DataTable)
        table.clear()
        for item in data.get("exceptions", []):
            table.add_row(
                str(item.get("id", "")),
                str(item.get("schedule_id", "")),
                str(item.get("change_type", "")),
                str(item.get("original_local_date", "")),
                str(item.get("new_run_at_utc", "")),
                str(item.get("active", "")),
                str(item.get("executed", "")),
                str(item.get("next_run_at", "")),
                str(item.get("note", "")),
            )

    async def _create_schedule(self) -> None:
        payload = self._payload()
        req = {
            "name": self.query_one("#sch_name", Input).value.strip() or "Class schedule",
            "schedule_type": str(self.query_one("#sch_type", Select).value),
            "timezone": self.query_one("#sch_timezone", Input).value.strip() or "Asia/Kolkata",
            "run_at": self.query_one("#sch_run_at", Input).value.strip() or None,
            "daily_time": self.query_one("#sch_daily_time", Input).value.strip() or None,
            "weekdays": [
                item.strip().lower()
                for item in self.query_one("#sch_weekdays", Input).value.strip().split(",")
                if item.strip()
            ],
            "interval_minutes": int(self.query_one("#sch_interval", Input).value.strip() or "0") or None,
            "early_join_minutes": int(self.query_one("#sch_early_join", Input).value.strip() or "5"),
            "payload": payload,
        }
        data = await self._request("POST", "/schedules", req)
        await self._append_log(json.dumps(data, indent=2))
        await self.refresh_schedules()

    async def _create_exception(self, change_type: str) -> None:
        raw_schedule_id = self.query_one("#exc_schedule_id", Input).value.strip()
        if not raw_schedule_id:
            await self._append_log("Enter exception Schedule ID first.")
            return
        schedule_id = int(raw_schedule_id)
        class_date = self.query_one("#exc_date", Input).value.strip()
        if not class_date:
            await self._append_log("Enter class date as YYYY-MM-DD.")
            return
        req = {
            "change_type": change_type,
            "original_local_date": class_date,
            "new_run_at": self.query_one("#exc_run_at", Input).value.strip() or None,
            "note": self.query_one("#exc_note", Input).value.strip() or None,
        }
        data = await self._request("POST", f"/schedules/{schedule_id}/exceptions", req)
        await self._append_log(json.dumps(data, indent=2))
        await self.refresh_schedule_exceptions()

    async def _toggle_exception(self, active: bool) -> None:
        raw_exc_id = self.query_one("#exc_id", Input).value.strip()
        if not raw_exc_id:
            await self._append_log("Enter Exception ID first.")
            return
        exc_id = int(raw_exc_id)
        data = await self._request("PATCH", f"/schedule-exceptions/{exc_id}", {"active": active})
        await self._append_log(json.dumps(data, indent=2))
        await self.refresh_schedule_exceptions()

    async def _delete_exception(self) -> None:
        raw_exc_id = self.query_one("#exc_id", Input).value.strip()
        if not raw_exc_id:
            await self._append_log("Enter Exception ID first.")
            return
        exc_id = int(raw_exc_id)
        data = await self._request("DELETE", f"/schedule-exceptions/{exc_id}")
        await self._append_log(json.dumps(data, indent=2))
        await self.refresh_schedule_exceptions()

    async def on_button_pressed(self, event: Button.Pressed) -> None:
        try:
            if event.button.id == "run_async":
                await self._run_join(async_mode=True)
            elif event.button.id == "run_sync":
                await self._run_join(async_mode=False)
            elif event.button.id == "network_check":
                await self._run_network_check()
            elif event.button.id == "audio_devices":
                await self._list_audio_devices()
            elif event.button.id == "audio_test":
                await self._test_audio_source()
            elif event.button.id == "audio_calibrate":
                await self._calibrate_audio_source()
            elif event.button.id in {"refresh_runs", "refresh_runs_2"}:
                await self.refresh_runs()
            elif event.button.id == "sch_create":
                await self._create_schedule()
            elif event.button.id == "sch_refresh":
                await self.refresh_schedules()
            elif event.button.id == "sch_enable":
                await self._toggle_schedule(True)
            elif event.button.id == "sch_disable":
                await self._toggle_schedule(False)
            elif event.button.id == "sch_delete":
                await self._delete_schedule()
            elif event.button.id == "exc_cancel":
                await self._create_exception("cancel")
            elif event.button.id == "exc_move":
                await self._create_exception("move")
            elif event.button.id == "exc_refresh":
                await self.refresh_schedule_exceptions()
            elif event.button.id == "exc_enable":
                await self._toggle_exception(True)
            elif event.button.id == "exc_disable":
                await self._toggle_exception(False)
            elif event.button.id == "exc_delete":
                await self._delete_exception()
        except Exception as exc:
            await self._append_log(f"ERROR: {exc}")

    async def _toggle_schedule(self, enabled: bool) -> None:
        raw_id = self.query_one("#sch_id", Input).value.strip()
        if not raw_id:
            await self._append_log("Enter Schedule ID first.")
            return
        schedule_id = int(raw_id)
        data = await self._request("PATCH", f"/schedules/{schedule_id}", {"enabled": enabled})
        await self._append_log(json.dumps(data, indent=2))
        await self.refresh_schedules()

    async def _delete_schedule(self) -> None:
        raw_id = self.query_one("#sch_id", Input).value.strip()
        if not raw_id:
            await self._append_log("Enter Schedule ID first.")
            return
        schedule_id = int(raw_id)
        data = await self._request("DELETE", f"/schedules/{schedule_id}")
        await self._append_log(json.dumps(data, indent=2))
        await self.refresh_schedules()


def main() -> None:
    app = LMSTUI()
    app.run()


if __name__ == "__main__":
    main()
