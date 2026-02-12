from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import os
from pathlib import Path
import re
from typing import Any, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.browser import (
    DEFAULT_AUDIO_MODE,
    DEFAULT_BASE_URL,
    DEFAULT_JOIN_TEXT,
    LMSAutomationConfig,
    calibrate_audio_source_threshold,
    config_from_env,
    join_online_class,
    list_audio_input_devices,
    test_audio_input_source,
    run_network_diagnostics,
)
from backend.db import RunLogStore, ScheduleStore
from backend.scheduler import SchedulerService

app = FastAPI(
    title="Attendance Automation API",
    description=(
        "Automates LMS login, course selection, BigBlueButton join, "
        "attendance assist, network diagnostics, and scheduled runs."
    ),
    version="0.4.0",
)

run_store = RunLogStore()
schedule_store = ScheduleStore()
scheduler_service = SchedulerService(run_store, schedule_store)

allowed_origins_raw = os.getenv("LMS_ALLOWED_ORIGINS", "*").strip()
allowed_origins = (
    ["*"]
    if allowed_origins_raw == "*"
    else [origin.strip() for origin in allowed_origins_raw.split(",") if origin.strip()]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

WEB_DIR = Path(__file__).resolve().parent / "web"
if WEB_DIR.exists():
    app.mount("/web", StaticFiles(directory=str(WEB_DIR)), name="web")


def _clean_str(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _to_utc_iso_from_input(value: str, timezone_name: str) -> str:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=ZoneInfo(timezone_name))
    return parsed.astimezone(timezone.utc).isoformat()


class JoinClassRequest(BaseModel):
    course_name: Optional[str] = Field(
        default=None,
        description="Course card text shown on LMS dashboard.",
    )
    course_url: Optional[str] = Field(
        default=None,
        description="Direct LMS course URL (e.g. /course/view.php?id=494).",
    )
    class_url: Optional[str] = Field(
        default=None,
        description="Direct BBB activity URL (e.g. /mod/bigbluebuttonbn/view.php?id=14908).",
    )
    base_url: Optional[str] = Field(None, description=f"Default: {DEFAULT_BASE_URL}")
    username: Optional[str] = None
    password: Optional[str] = None
    join_text: Optional[str] = Field(None, description=f"Default: {DEFAULT_JOIN_TEXT}")
    audio_mode: Optional[str] = Field(
        default=None,
        description=f"listen-only | microphone | none. Default: {DEFAULT_AUDIO_MODE}",
    )
    headless: Optional[bool] = None
    timeout_ms: Optional[int] = Field(None, ge=1000, le=180000)
    slow_mo_ms: Optional[int] = Field(None, ge=0, le=5000)
    debug_dir: Optional[str] = None
    low_resource_mode: Optional[bool] = None
    storage_state_path: Optional[str] = None
    cookies_file: Optional[str] = None
    force_login: Optional[bool] = None
    network_check: Optional[bool] = None
    network_timeout_sec: Optional[int] = Field(None, ge=2, le=30)
    network_retries: Optional[int] = Field(None, ge=0, le=5)
    attendance_assist: Optional[bool] = None
    attendance_keywords: Optional[List[str]] = None
    attendance_auto_respond: Optional[bool] = None
    attendance_response: Optional[str] = None
    attendance_watch_minutes: Optional[int] = Field(None, ge=1, le=360)
    attendance_poll_sec: Optional[int] = Field(None, ge=3, le=120)
    attendance_cooldown_sec: Optional[int] = Field(None, ge=15, le=3600)
    whisper_assist: Optional[bool] = None
    whisper_model: Optional[str] = None
    whisper_language: Optional[str] = None
    whisper_audio_source: Optional[str] = None
    whisper_chunk_sec: Optional[int] = Field(None, ge=3, le=30)
    whisper_sample_rate: Optional[int] = Field(None, ge=8000, le=48000)
    whisper_min_peak: Optional[float] = Field(None, ge=0.0, le=1.0)
    whisper_device: Optional[str] = None
    whisper_compute_type: Optional[str] = None
    whisper_notify_only: Optional[bool] = None
    notify_desktop: Optional[bool] = None
    notify_email_to: Optional[str] = None
    notify_subject_prefix: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = Field(None, ge=1, le=65535)
    smtp_username: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_from: Optional[str] = None
    smtp_starttls: Optional[bool] = None
    smtp_ssl: Optional[bool] = None


class ScheduleCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    schedule_type: Literal["once", "daily", "weekly", "interval"]
    timezone: str = Field(default="Asia/Kolkata")
    run_at: Optional[str] = Field(
        default=None,
        description="ISO datetime. If timezone offset omitted, `timezone` is used.",
    )
    daily_time: Optional[str] = Field(
        default=None,
        description="HH:MM in schedule timezone.",
    )
    weekdays: Optional[List[str]] = Field(
        default=None,
        description="For weekly schedule: list like ['mon', 'wed', 'fri']",
    )
    interval_minutes: Optional[int] = Field(default=None, ge=1, le=1440)
    early_join_minutes: int = Field(default=5, ge=0, le=30)
    payload: JoinClassRequest


class ScheduleToggleRequest(BaseModel):
    enabled: bool


class ScheduleExceptionCreateRequest(BaseModel):
    change_type: Literal["cancel", "move"]
    original_local_date: str = Field(
        ...,
        description="Date in schedule timezone, format YYYY-MM-DD.",
    )
    new_run_at: Optional[str] = Field(
        default=None,
        description="For move: new class datetime in schedule timezone (ISO).",
    )
    note: Optional[str] = Field(default=None, max_length=240)


class ScheduleExceptionToggleRequest(BaseModel):
    active: bool


class AudioSourceTestRequest(BaseModel):
    source: str = Field(default="loopback", description="Audio source name/index/alias.")
    duration_sec: int = Field(default=3, ge=1, le=20)
    sample_rate: int = Field(default=16000, ge=8000, le=48000)
    min_peak: float = Field(default=0.003, ge=0.0, le=1.0)


class AudioCalibrateRequest(BaseModel):
    source: str = Field(default="loopback", description="Audio source name/index/alias.")
    duration_sec: int = Field(default=6, ge=2, le=30)
    sample_rate: int = Field(default=16000, ge=8000, le=48000)


def _build_config(payload: JoinClassRequest) -> LMSAutomationConfig:
    env_config = config_from_env()
    attendance_keywords = (
        [kw.strip() for kw in payload.attendance_keywords if kw and kw.strip()]
        if payload.attendance_keywords is not None
        else env_config.attendance_keywords
    )

    return replace(
        env_config,
        base_url=(payload.base_url or env_config.base_url).strip(),
        course_name=(payload.course_name or env_config.course_name or "").strip(),
        course_url=_clean_str(payload.course_url) or env_config.course_url,
        class_url=_clean_str(payload.class_url) or env_config.class_url,
        username=payload.username or env_config.username,
        password=payload.password or env_config.password,
        join_text=(payload.join_text or env_config.join_text).strip(),
        audio_mode=(payload.audio_mode or env_config.audio_mode).strip(),
        headless=payload.headless if payload.headless is not None else env_config.headless,
        timeout_ms=payload.timeout_ms if payload.timeout_ms is not None else env_config.timeout_ms,
        slow_mo_ms=payload.slow_mo_ms if payload.slow_mo_ms is not None else env_config.slow_mo_ms,
        debug_dir=(payload.debug_dir or env_config.debug_dir).strip(),
        low_resource_mode=(
            payload.low_resource_mode
            if payload.low_resource_mode is not None
            else env_config.low_resource_mode
        ),
        storage_state_path=(
            payload.storage_state_path or env_config.storage_state_path
        ).strip(),
        cookies_file=_clean_str(payload.cookies_file) or env_config.cookies_file,
        force_login=payload.force_login if payload.force_login is not None else env_config.force_login,
        network_check=payload.network_check if payload.network_check is not None else env_config.network_check,
        network_timeout_sec=(
            payload.network_timeout_sec
            if payload.network_timeout_sec is not None
            else env_config.network_timeout_sec
        ),
        network_retries=(
            payload.network_retries
            if payload.network_retries is not None
            else env_config.network_retries
        ),
        attendance_assist=(
            payload.attendance_assist
            if payload.attendance_assist is not None
            else env_config.attendance_assist
        ),
        attendance_keywords=attendance_keywords,
        attendance_auto_respond=(
            payload.attendance_auto_respond
            if payload.attendance_auto_respond is not None
            else env_config.attendance_auto_respond
        ),
        attendance_response=(
            payload.attendance_response or env_config.attendance_response
        ).strip(),
        attendance_watch_minutes=(
            payload.attendance_watch_minutes
            if payload.attendance_watch_minutes is not None
            else env_config.attendance_watch_minutes
        ),
        attendance_poll_sec=(
            payload.attendance_poll_sec
            if payload.attendance_poll_sec is not None
            else env_config.attendance_poll_sec
        ),
        attendance_cooldown_sec=(
            payload.attendance_cooldown_sec
            if payload.attendance_cooldown_sec is not None
            else env_config.attendance_cooldown_sec
        ),
        whisper_assist=(
            payload.whisper_assist
            if payload.whisper_assist is not None
            else env_config.whisper_assist
        ),
        whisper_model=(payload.whisper_model or env_config.whisper_model).strip(),
        whisper_language=(payload.whisper_language or env_config.whisper_language).strip(),
        whisper_audio_source=(
            payload.whisper_audio_source or env_config.whisper_audio_source
        ).strip(),
        whisper_chunk_sec=(
            payload.whisper_chunk_sec
            if payload.whisper_chunk_sec is not None
            else env_config.whisper_chunk_sec
        ),
        whisper_sample_rate=(
            payload.whisper_sample_rate
            if payload.whisper_sample_rate is not None
            else env_config.whisper_sample_rate
        ),
        whisper_min_peak=(
            payload.whisper_min_peak
            if payload.whisper_min_peak is not None
            else env_config.whisper_min_peak
        ),
        whisper_device=(payload.whisper_device or env_config.whisper_device).strip(),
        whisper_compute_type=(
            payload.whisper_compute_type or env_config.whisper_compute_type
        ).strip(),
        whisper_notify_only=(
            payload.whisper_notify_only
            if payload.whisper_notify_only is not None
            else env_config.whisper_notify_only
        ),
        notify_desktop=(
            payload.notify_desktop
            if payload.notify_desktop is not None
            else env_config.notify_desktop
        ),
        notify_email_to=_clean_str(payload.notify_email_to) or env_config.notify_email_to,
        notify_subject_prefix=(
            payload.notify_subject_prefix or env_config.notify_subject_prefix
        ).strip(),
        smtp_host=_clean_str(payload.smtp_host) or env_config.smtp_host,
        smtp_port=payload.smtp_port if payload.smtp_port is not None else env_config.smtp_port,
        smtp_username=payload.smtp_username or env_config.smtp_username,
        smtp_password=payload.smtp_password or env_config.smtp_password,
        smtp_from=_clean_str(payload.smtp_from) or env_config.smtp_from,
        smtp_starttls=(
            payload.smtp_starttls if payload.smtp_starttls is not None else env_config.smtp_starttls
        ),
        smtp_ssl=payload.smtp_ssl if payload.smtp_ssl is not None else env_config.smtp_ssl,
    )


def _require_target(config: LMSAutomationConfig) -> None:
    if not any([config.class_url, config.course_url, config.course_name]):
        raise HTTPException(
            status_code=400,
            detail="Provide at least one target: class_url, course_url, or course_name.",
        )


@app.on_event("startup")
def _startup() -> None:
    scheduler_service.start()


@app.on_event("shutdown")
def _shutdown() -> None:
    scheduler_service.stop()


@app.get("/", include_in_schema=False)
def root_dashboard() -> Any:
    index_file = WEB_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return HTMLResponse(
        "<h3>Backend is running.</h3><p>Open <code>/docs</code> for API docs.</p>"
    )


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "scheduler": scheduler_service.status()}


@app.get("/runs")
def list_runs(limit: int = Query(default=20, ge=1, le=100)) -> dict:
    return {"runs": run_store.list_recent(limit=limit)}


@app.post("/network-check")
def network_check(payload: JoinClassRequest) -> dict:
    config = _build_config(payload)
    report = run_network_diagnostics(config)
    return {"network": report}


@app.get("/audio-devices")
def audio_devices() -> dict:
    data = list_audio_input_devices()
    if not data.get("ok", False):
        raise HTTPException(status_code=500, detail=data.get("error") or "Audio device listing failed")
    return {"audio": data}


@app.post("/audio-test")
def audio_test(payload: AudioSourceTestRequest) -> dict:
    report = test_audio_input_source(
        payload.source,
        duration_sec=payload.duration_sec,
        sample_rate=payload.sample_rate,
        min_peak=payload.min_peak,
    )
    if not report.get("ok", False):
        raise HTTPException(status_code=400, detail=report.get("error") or "Audio source test failed")
    return {"audio_test": report}


@app.post("/audio-calibrate")
def audio_calibrate(payload: AudioCalibrateRequest) -> dict:
    report = calibrate_audio_source_threshold(
        payload.source,
        duration_sec=payload.duration_sec,
        sample_rate=payload.sample_rate,
    )
    if not report.get("ok", False):
        raise HTTPException(status_code=400, detail=report.get("error") or "Audio calibration failed")
    return {"audio_calibration": report}


@app.post("/join-class")
async def join_class(payload: JoinClassRequest) -> dict:
    config = _build_config(payload)
    _require_target(config)

    run_label = config.course_name or config.class_url or config.course_url or "unknown_target"
    run_id = run_store.start_run(base_url=config.base_url, course_name=run_label)

    try:
        result = await run_in_threadpool(join_online_class, config)
        run_store.finish_run(run_id, status="success", final_url=result.get("final_url"))
        return {"run_id": run_id, "result": result}
    except Exception as exc:
        run_store.finish_run(run_id, status="failed", error=str(exc))
        raise HTTPException(status_code=500, detail=str(exc))


def _execute_join_job(run_id: int, config: LMSAutomationConfig) -> None:
    try:
        result = join_online_class(config)
        run_store.finish_run(run_id, status="success", final_url=result.get("final_url"))
    except Exception as exc:
        run_store.finish_run(run_id, status="failed", error=str(exc))


@app.post("/join-class-async")
def join_class_async(payload: JoinClassRequest, background_tasks: BackgroundTasks) -> dict:
    config = _build_config(payload)
    _require_target(config)

    run_label = config.course_name or config.class_url or config.course_url or "unknown_target"
    run_id = run_store.start_run(base_url=config.base_url, course_name=run_label)
    background_tasks.add_task(_execute_join_job, run_id, config)
    return {"run_id": run_id, "status": "queued"}


@app.get("/schedules")
def list_schedules() -> dict:
    return {"schedules": scheduler_service.list_schedules()}


@app.get("/schedules/example")
def schedule_example() -> dict:
    return {"payload": scheduler_service.default_payload_example()}


@app.post("/schedules")
def create_schedule(payload: ScheduleCreateRequest) -> dict:
    config = _build_config(payload.payload)
    _require_target(config)

    timezone_name = payload.timezone.strip() or "Asia/Kolkata"
    try:
        ZoneInfo(timezone_name)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid timezone '{timezone_name}'") from exc

    run_at_utc = None
    daily_time = None
    weekdays = None
    interval_minutes = None

    if payload.schedule_type == "once":
        if not payload.run_at:
            raise HTTPException(status_code=400, detail="run_at is required for schedule_type='once'")
        try:
            run_at_utc = _to_utc_iso_from_input(payload.run_at, timezone_name)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid run_at format: {payload.run_at}") from exc

    if payload.schedule_type == "daily":
        if not payload.daily_time:
            raise HTTPException(status_code=400, detail="daily_time is required for schedule_type='daily'")
        if re.fullmatch(r"\d{2}:\d{2}", payload.daily_time.strip()) is None:
            raise HTTPException(status_code=400, detail="daily_time must be HH:MM")
        daily_time = payload.daily_time.strip()

    if payload.schedule_type == "weekly":
        if not payload.daily_time:
            raise HTTPException(status_code=400, detail="daily_time is required for schedule_type='weekly'")
        if re.fullmatch(r"\d{2}:\d{2}", payload.daily_time.strip()) is None:
            raise HTTPException(status_code=400, detail="daily_time must be HH:MM")
        daily_time = payload.daily_time.strip()
        values = [item.strip().lower() for item in (payload.weekdays or []) if item and item.strip()]
        allowed = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}
        weekdays = [item for item in values if item in allowed]
        if not weekdays:
            raise HTTPException(
                status_code=400,
                detail="weekdays is required for schedule_type='weekly' (use mon,tue,wed,thu,fri,sat,sun).",
            )

    if payload.schedule_type == "interval":
        if payload.interval_minutes is None:
            raise HTTPException(
                status_code=400,
                detail="interval_minutes is required for schedule_type='interval'",
            )
        interval_minutes = int(payload.interval_minutes)

    config_payload: Dict[str, Any] = payload.payload.model_dump(exclude_none=True)
    schedule = scheduler_service.create_schedule(
        name=payload.name.strip(),
        schedule_type=payload.schedule_type,
        timezone_name=timezone_name,
        payload=config_payload,
        run_at_utc=run_at_utc,
        daily_time=daily_time,
        weekdays=weekdays,
        interval_minutes=interval_minutes,
        early_join_minutes=payload.early_join_minutes,
    )
    return {"schedule": schedule}


@app.patch("/schedules/{schedule_id}")
def toggle_schedule(schedule_id: int, payload: ScheduleToggleRequest) -> dict:
    try:
        schedule = scheduler_service.set_enabled(schedule_id, enabled=payload.enabled)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"schedule": schedule}


@app.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: int) -> dict:
    scheduler_service.delete_schedule(schedule_id)
    return {"deleted": True, "schedule_id": schedule_id}


@app.get("/schedule-exceptions")
def list_schedule_exceptions(
    schedule_id: Optional[int] = Query(default=None, ge=1),
) -> dict:
    return {"exceptions": scheduler_service.list_schedule_exceptions(schedule_id=schedule_id)}


@app.post("/schedules/{schedule_id}/exceptions")
def create_schedule_exception(schedule_id: int, payload: ScheduleExceptionCreateRequest) -> dict:
    try:
        schedule = scheduler_service.get_schedule(schedule_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", payload.original_local_date.strip()) is None:
        raise HTTPException(status_code=400, detail="original_local_date must be YYYY-MM-DD")

    change_type = payload.change_type.strip().lower()
    timezone_name = str(schedule.get("timezone") or "UTC")
    new_run_at_utc = None

    if change_type == "move":
        if not payload.new_run_at:
            raise HTTPException(
                status_code=400,
                detail="new_run_at is required when change_type='move'",
            )
        try:
            new_run_at_utc = _to_utc_iso_from_input(payload.new_run_at, timezone_name)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid new_run_at: {payload.new_run_at}") from exc

    item = scheduler_service.create_schedule_exception(
        schedule_id=schedule_id,
        change_type=change_type,
        original_local_date=payload.original_local_date.strip(),
        new_run_at_utc=new_run_at_utc,
        note=_clean_str(payload.note),
    )
    return {"exception": item}


@app.patch("/schedule-exceptions/{exception_id}")
def toggle_schedule_exception(exception_id: int, payload: ScheduleExceptionToggleRequest) -> dict:
    try:
        item = scheduler_service.set_schedule_exception_active(
            exception_id,
            active=payload.active,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"exception": item}


@app.delete("/schedule-exceptions/{exception_id}")
def delete_schedule_exception(exception_id: int) -> dict:
    scheduler_service.delete_schedule_exception(exception_id)
    return {"deleted": True, "exception_id": exception_id}
