from dataclasses import asdict, fields, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from apscheduler.job import Job
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from backend.browser import LMSAutomationConfig, config_from_env, join_online_class
from backend.db import RunLogStore, ScheduleStore

VALID_WEEKDAYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}


def _to_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _parse_utc_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


class SchedulerService:
    def __init__(self, run_store: RunLogStore, schedule_store: ScheduleStore) -> None:
        self.run_store = run_store
        self.schedule_store = schedule_store
        self.scheduler = BackgroundScheduler(timezone=timezone.utc)
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self.scheduler.start()
        self._started = True
        self._register_all_from_db()

    def stop(self) -> None:
        if not self._started:
            return
        self.scheduler.shutdown(wait=False)
        self._started = False

    def _job_id(self, schedule_id: int) -> str:
        return f"schedule-{schedule_id}"

    def _exception_job_id(self, exception_id: int) -> str:
        return f"schedule-exception-{exception_id}"

    def _build_config(self, payload: Dict[str, Any]) -> LMSAutomationConfig:
        base = config_from_env()
        allowed = {meta.name for meta in fields(LMSAutomationConfig)}
        updates = {key: value for key, value in payload.items() if key in allowed}
        return replace(base, **updates)

    def _build_trigger(self, schedule: Dict[str, Any]):
        schedule_type = schedule["schedule_type"]
        timezone_name = schedule.get("timezone") or "UTC"
        tz = ZoneInfo(timezone_name)
        early = int(schedule.get("early_join_minutes") or 0)

        if schedule_type == "once":
            run_at = schedule.get("run_at_utc")
            if not run_at:
                raise ValueError("Missing run_at_utc for once schedule")
            run_at_dt = _parse_utc_datetime(run_at)
            if early > 0:
                run_at_dt = run_at_dt - timedelta(minutes=early)
            return DateTrigger(run_date=run_at_dt)

        if schedule_type == "daily":
            daily_time = (schedule.get("daily_time") or "").strip()
            if ":" not in daily_time:
                raise ValueError("daily_time must be HH:MM")
            hour_str, minute_str = daily_time.split(":", maxsplit=1)
            hour = int(hour_str)
            minute = int(minute_str)
            if early > 0:
                total = hour * 60 + minute - early
                if total < 0:
                    total += 24 * 60
                hour = total // 60
                minute = total % 60
            return CronTrigger(hour=hour, minute=minute, timezone=tz)

        if schedule_type == "weekly":
            daily_time = (schedule.get("daily_time") or "").strip()
            if ":" not in daily_time:
                raise ValueError("daily_time must be HH:MM")
            weekdays: List[str] = [
                item.strip().lower()
                for item in (schedule.get("weekdays") or [])
                if str(item).strip()
            ]
            weekdays = [item for item in weekdays if item in VALID_WEEKDAYS]
            if not weekdays:
                raise ValueError("weekdays must include at least one of mon,tue,wed,thu,fri,sat,sun")
            hour_str, minute_str = daily_time.split(":", maxsplit=1)
            hour = int(hour_str)
            minute = int(minute_str)
            if early > 0:
                total = hour * 60 + minute - early
                if total < 0:
                    total += 24 * 60
                hour = total // 60
                minute = total % 60
            return CronTrigger(
                day_of_week=",".join(weekdays),
                hour=hour,
                minute=minute,
                timezone=tz,
            )

        if schedule_type == "interval":
            minutes = int(schedule.get("interval_minutes") or 0)
            if minutes <= 0:
                raise ValueError("interval_minutes must be > 0")
            return IntervalTrigger(minutes=minutes, timezone=tz)

        raise ValueError(f"Unsupported schedule_type: {schedule_type}")

    def _register_schedule(self, schedule: Dict[str, Any]) -> None:
        if not schedule.get("enabled", False):
            return
        trigger = self._build_trigger(schedule)
        self.scheduler.add_job(
            self._execute_schedule_job,
            trigger=trigger,
            id=self._job_id(schedule["id"]),
            args=[schedule["id"]],
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
        self._register_exceptions_for_schedule(schedule["id"])

    def _register_exception_job(self, item: Dict[str, Any]) -> None:
        if item.get("change_type") != "move":
            return
        if not item.get("active", False):
            return
        if item.get("executed", False):
            return
        run_at = item.get("new_run_at_utc")
        if not run_at:
            return
        run_at_dt = _parse_utc_datetime(run_at)
        self.scheduler.add_job(
            self._execute_schedule_exception_job,
            trigger=DateTrigger(run_date=run_at_dt),
            id=self._exception_job_id(item["id"]),
            args=[item["id"]],
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )

    def _register_exceptions_for_schedule(self, schedule_id: int) -> None:
        items = self.schedule_store.list_schedule_exceptions(
            schedule_id=schedule_id,
            only_active=True,
        )
        for item in items:
            try:
                self._register_exception_job(item)
            except Exception:
                continue

    def _remove_exception_jobs_for_schedule(self, schedule_id: int) -> None:
        items = self.schedule_store.list_schedule_exceptions(
            schedule_id=schedule_id,
            only_active=False,
        )
        for item in items:
            try:
                self.scheduler.remove_job(self._exception_job_id(item["id"]))
            except Exception:
                continue

    def _register_all_from_db(self) -> None:
        schedules = self.schedule_store.list_schedules(only_enabled=True)
        for schedule in schedules:
            try:
                self._register_schedule(schedule)
            except Exception as exc:
                self.schedule_store.record_schedule_run(
                    schedule["id"],
                    status="failed",
                    error=f"Scheduler registration failed: {exc}",
                )

    def _schedule_today_local_date(self, schedule: Dict[str, Any]) -> str:
        timezone_name = schedule.get("timezone") or "UTC"
        tz = ZoneInfo(timezone_name)
        return datetime.now(tz).date().isoformat()

    def _execute_schedule_job(self, schedule_id: int) -> None:
        try:
            schedule = self.schedule_store.get_schedule(schedule_id)
        except KeyError:
            return

        if not schedule.get("enabled", False):
            return

        today_local = self._schedule_today_local_date(schedule)
        exception = self.schedule_store.find_active_exception_for_date(
            schedule_id=schedule_id,
            original_local_date=today_local,
        )
        if exception:
            change_type = str(exception.get("change_type") or "").strip().lower()
            if change_type == "cancel":
                self.schedule_store.record_schedule_run(
                    schedule_id,
                    status="skipped_cancelled",
                    error=exception.get("note"),
                )
                return
            if change_type == "move":
                self.schedule_store.record_schedule_run(
                    schedule_id,
                    status="skipped_moved",
                    error=(
                        f"Moved to {exception.get('new_run_at_utc')}"
                        if exception.get("new_run_at_utc")
                        else "Moved by exception"
                    ),
                )
                return

        payload = schedule.get("payload", {})
        config = self._build_config(payload)
        run_label = schedule.get("name") or config.class_url or config.course_url or config.course_name or "scheduled_run"
        run_id = self.run_store.start_run(base_url=config.base_url, course_name=run_label)

        try:
            result = join_online_class(config)
            self.run_store.finish_run(run_id, status="success", final_url=result.get("final_url"))
            self.schedule_store.record_schedule_run(schedule_id, status="success")
        except Exception as exc:
            self.run_store.finish_run(run_id, status="failed", error=str(exc))
            self.schedule_store.record_schedule_run(schedule_id, status="failed", error=str(exc))
        finally:
            if schedule["schedule_type"] == "once":
                self.schedule_store.set_enabled(schedule_id, enabled=False)
                try:
                    self.scheduler.remove_job(self._job_id(schedule_id))
                except Exception:
                    pass

    def _execute_schedule_exception_job(self, exception_id: int) -> None:
        try:
            item = self.schedule_store.get_schedule_exception(exception_id)
        except KeyError:
            return
        if not item.get("active", False) or item.get("executed", False):
            return
        if str(item.get("change_type") or "").strip().lower() != "move":
            return

        schedule_id = int(item.get("schedule_id"))
        try:
            schedule = self.schedule_store.get_schedule(schedule_id)
        except KeyError:
            self.schedule_store.mark_schedule_exception_executed(exception_id)
            return

        if not schedule.get("enabled", False):
            self.schedule_store.mark_schedule_exception_executed(exception_id)
            return

        payload = schedule.get("payload", {})
        config = self._build_config(payload)
        run_label = (
            (schedule.get("name") or config.class_url or config.course_url or config.course_name or "scheduled_run")
            + " [moved]"
        )
        run_id = self.run_store.start_run(base_url=config.base_url, course_name=run_label)

        try:
            result = join_online_class(config)
            self.run_store.finish_run(run_id, status="success", final_url=result.get("final_url"))
            self.schedule_store.record_schedule_run(
                schedule_id,
                status="success_moved",
                error=f"Moved from {item.get('original_local_date')}",
            )
        except Exception as exc:
            self.run_store.finish_run(run_id, status="failed", error=str(exc))
            self.schedule_store.record_schedule_run(schedule_id, status="failed_moved", error=str(exc))
        finally:
            self.schedule_store.mark_schedule_exception_executed(exception_id)

    def create_schedule(
        self,
        *,
        name: str,
        schedule_type: str,
        timezone_name: str,
        payload: Dict[str, Any],
        run_at_utc: Optional[str] = None,
        daily_time: Optional[str] = None,
        weekdays: Optional[List[str]] = None,
        interval_minutes: Optional[int] = None,
        early_join_minutes: int = 5,
    ) -> Dict[str, Any]:
        schedule = self.schedule_store.create_schedule(
            name=name,
            schedule_type=schedule_type,
            timezone=timezone_name,
            payload=payload,
            run_at_utc=run_at_utc,
            daily_time=daily_time,
            weekdays=weekdays,
            interval_minutes=interval_minutes,
            early_join_minutes=early_join_minutes,
            enabled=True,
        )
        self._register_schedule(schedule)
        return self._augment_with_runtime(schedule)

    def get_schedule(self, schedule_id: int) -> Dict[str, Any]:
        return self._augment_with_runtime(self.schedule_store.get_schedule(schedule_id))

    def list_schedule_exceptions(self, schedule_id: Optional[int] = None) -> List[Dict[str, Any]]:
        items = self.schedule_store.list_schedule_exceptions(
            schedule_id=schedule_id,
            only_active=False,
        )
        out: List[Dict[str, Any]] = []
        for item in items:
            job: Optional[Job] = self.scheduler.get_job(self._exception_job_id(item["id"]))
            next_run_at = None
            if job and job.next_run_time:
                next_run_at = _to_utc_iso(job.next_run_time)
            enriched = dict(item)
            enriched["next_run_at"] = next_run_at
            out.append(enriched)
        return out

    def create_schedule_exception(
        self,
        *,
        schedule_id: int,
        change_type: str,
        original_local_date: str,
        new_run_at_utc: Optional[str] = None,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        item = self.schedule_store.create_schedule_exception(
            schedule_id=schedule_id,
            change_type=change_type,
            original_local_date=original_local_date,
            new_run_at_utc=new_run_at_utc,
            note=note,
        )
        schedule = self.schedule_store.get_schedule(schedule_id)
        if schedule.get("enabled", False):
            self._register_exception_job(item)
        return item

    def delete_schedule_exception(self, exception_id: int) -> None:
        try:
            self.scheduler.remove_job(self._exception_job_id(exception_id))
        except Exception:
            pass
        self.schedule_store.delete_schedule_exception(exception_id)

    def set_schedule_exception_active(self, exception_id: int, active: bool) -> Dict[str, Any]:
        self.schedule_store.set_schedule_exception_active(exception_id, active=active)
        item = self.schedule_store.get_schedule_exception(exception_id)
        if active:
            try:
                schedule = self.schedule_store.get_schedule(int(item["schedule_id"]))
            except KeyError:
                return item
            if schedule.get("enabled", False):
                self._register_exception_job(item)
        else:
            try:
                self.scheduler.remove_job(self._exception_job_id(exception_id))
            except Exception:
                pass
        return self.schedule_store.get_schedule_exception(exception_id)

    def delete_schedule(self, schedule_id: int) -> None:
        try:
            self.scheduler.remove_job(self._job_id(schedule_id))
        except Exception:
            pass
        self._remove_exception_jobs_for_schedule(schedule_id)
        self.schedule_store.delete_schedule(schedule_id)

    def set_enabled(self, schedule_id: int, enabled: bool) -> Dict[str, Any]:
        self.schedule_store.set_enabled(schedule_id, enabled=enabled)
        if enabled:
            schedule = self.schedule_store.get_schedule(schedule_id)
            self._register_schedule(schedule)
        else:
            try:
                self.scheduler.remove_job(self._job_id(schedule_id))
            except Exception:
                pass
            self._remove_exception_jobs_for_schedule(schedule_id)
        return self._augment_with_runtime(self.schedule_store.get_schedule(schedule_id))

    def _augment_with_runtime(self, schedule: Dict[str, Any]) -> Dict[str, Any]:
        job: Optional[Job] = self.scheduler.get_job(self._job_id(schedule["id"]))
        next_run_at = None
        if job and job.next_run_time:
            next_run_at = _to_utc_iso(job.next_run_time)
        enriched = dict(schedule)
        enriched["next_run_at"] = next_run_at
        return enriched

    def list_schedules(self) -> List[Dict[str, Any]]:
        schedules = self.schedule_store.list_schedules(only_enabled=False)
        return [self._augment_with_runtime(schedule) for schedule in schedules]

    def status(self) -> Dict[str, Any]:
        jobs = self.scheduler.get_jobs() if self._started else []
        return {
            "started": self._started,
            "jobs_in_memory": len(jobs),
        }

    def default_payload_example(self) -> Dict[str, Any]:
        cfg = config_from_env()
        data = asdict(cfg)
        data.pop("password", None)
        return data
