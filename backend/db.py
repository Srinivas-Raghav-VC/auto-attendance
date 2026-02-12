import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "attendance_runs.sqlite3"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class RunLogStore:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._lock = Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL,
                    base_url TEXT NOT NULL,
                    course_name TEXT NOT NULL,
                    final_url TEXT,
                    error TEXT
                )
                """
            )
            conn.commit()

    def start_run(self, base_url: str, course_name: str) -> int:
        created_at = _utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO runs (created_at, status, base_url, course_name)
                    VALUES (?, ?, ?, ?)
                    """,
                    (created_at, "running", base_url, course_name),
                )
                conn.commit()
                return int(cursor.lastrowid)

    def finish_run(
        self,
        run_id: int,
        status: str,
        final_url: Optional[str] = None,
        error: Optional[str] = None,
    ) -> None:
        finished_at = _utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE runs
                    SET finished_at = ?, status = ?, final_url = ?, error = ?
                    WHERE id = ?
                    """,
                    (finished_at, status, final_url, error, run_id),
                )
                conn.commit()

    def list_recent(self, limit: int = 20) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(limit, 100))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, created_at, finished_at, status, base_url, course_name, final_url, error
                FROM runs
                ORDER BY id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()

        return [dict(row) for row in rows]


class ScheduleStore:
    def __init__(self, db_path: Path = DEFAULT_DB_PATH) -> None:
        self.db_path = db_path
        self._lock = Lock()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schedules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    name TEXT NOT NULL,
                    schedule_type TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    timezone TEXT NOT NULL,
                    run_at_utc TEXT,
                    daily_time TEXT,
                    weekdays TEXT,
                    interval_minutes INTEGER,
                    payload_json TEXT NOT NULL,
                    last_run_at TEXT,
                    last_status TEXT,
                    last_error TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS schedule_exceptions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    schedule_id INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    change_type TEXT NOT NULL,
                    original_local_date TEXT NOT NULL,
                    new_run_at_utc TEXT,
                    note TEXT,
                    active INTEGER NOT NULL DEFAULT 1,
                    executed INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            self._migrate_schema(conn)
            conn.commit()

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        rows = conn.execute("PRAGMA table_info(schedules)").fetchall()
        columns = {str(row["name"]) for row in rows}
        if "weekdays" not in columns:
            conn.execute("ALTER TABLE schedules ADD COLUMN weekdays TEXT")
        if "early_join_minutes" not in columns:
            conn.execute(
                "ALTER TABLE schedules ADD COLUMN early_join_minutes INTEGER NOT NULL DEFAULT 5"
            )

    def create_schedule(
        self,
        *,
        name: str,
        schedule_type: str,
        timezone: str,
        payload: Dict[str, Any],
        run_at_utc: Optional[str] = None,
        daily_time: Optional[str] = None,
        weekdays: Optional[List[str]] = None,
        interval_minutes: Optional[int] = None,
        early_join_minutes: int = 5,
        enabled: bool = True,
    ) -> Dict[str, Any]:
        created_at = _utc_now_iso()
        payload_json = json.dumps(payload)
        weekdays_text = ",".join([item.strip().lower() for item in (weekdays or []) if item and item.strip()])
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO schedules (
                        created_at, name, schedule_type, enabled, timezone,
                        run_at_utc, daily_time, weekdays, interval_minutes,
                        early_join_minutes, payload_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        created_at,
                        name,
                        schedule_type,
                        1 if enabled else 0,
                        timezone,
                        run_at_utc,
                        daily_time,
                        weekdays_text or None,
                        interval_minutes,
                        early_join_minutes,
                        payload_json,
                    ),
                )
                schedule_id = int(cursor.lastrowid)
                conn.commit()
        return self.get_schedule(schedule_id)

    def get_schedule(self, schedule_id: int) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    id, created_at, name, schedule_type, enabled, timezone,
                    run_at_utc, daily_time, weekdays, interval_minutes,
                    early_join_minutes, payload_json,
                    last_run_at, last_status, last_error
                FROM schedules
                WHERE id = ?
                """,
                (schedule_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Schedule {schedule_id} not found")
        data = dict(row)
        data["enabled"] = bool(data["enabled"])
        data["weekdays"] = [
            item.strip().lower()
            for item in str(data.get("weekdays") or "").split(",")
            if item.strip()
        ]
        try:
            data["payload"] = json.loads(data.pop("payload_json"))
        except Exception:
            data["payload"] = {}
        return data

    def list_schedules(self, only_enabled: bool = False) -> List[Dict[str, Any]]:
        clause = "WHERE enabled = 1" if only_enabled else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    id, created_at, name, schedule_type, enabled, timezone,
                    run_at_utc, daily_time, weekdays, interval_minutes,
                    early_join_minutes, payload_json,
                    last_run_at, last_status, last_error
                FROM schedules
                {clause}
                ORDER BY id DESC
                """
            ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["enabled"] = bool(item["enabled"])
            item["weekdays"] = [
                part.strip().lower()
                for part in str(item.get("weekdays") or "").split(",")
                if part.strip()
            ]
            try:
                item["payload"] = json.loads(item.pop("payload_json"))
            except Exception:
                item["payload"] = {}
            out.append(item)
        return out

    def delete_schedule(self, schedule_id: int) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute("DELETE FROM schedules WHERE id = ?", (schedule_id,))
                conn.execute(
                    "DELETE FROM schedule_exceptions WHERE schedule_id = ?",
                    (schedule_id,),
                )
                conn.commit()

    def set_enabled(self, schedule_id: int, enabled: bool) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE schedules SET enabled = ? WHERE id = ?",
                    (1 if enabled else 0, schedule_id),
                )
                conn.commit()

    def record_schedule_run(
        self,
        schedule_id: int,
        *,
        status: str,
        error: Optional[str] = None,
    ) -> None:
        now = _utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    """
                    UPDATE schedules
                    SET last_run_at = ?, last_status = ?, last_error = ?
                    WHERE id = ?
                    """,
                    (now, status, error, schedule_id),
                )
                conn.commit()

    def create_schedule_exception(
        self,
        *,
        schedule_id: int,
        change_type: str,
        original_local_date: str,
        new_run_at_utc: Optional[str] = None,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        created_at = _utc_now_iso()
        with self._lock:
            with self._connect() as conn:
                cursor = conn.execute(
                    """
                    INSERT INTO schedule_exceptions (
                        schedule_id, created_at, change_type, original_local_date,
                        new_run_at_utc, note, active, executed
                    )
                    VALUES (?, ?, ?, ?, ?, ?, 1, 0)
                    """,
                    (
                        schedule_id,
                        created_at,
                        change_type.strip().lower(),
                        original_local_date.strip(),
                        new_run_at_utc,
                        (note or "").strip() or None,
                    ),
                )
                exception_id = int(cursor.lastrowid)
                conn.commit()
        return self.get_schedule_exception(exception_id)

    def get_schedule_exception(self, exception_id: int) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    id, schedule_id, created_at, change_type, original_local_date,
                    new_run_at_utc, note, active, executed
                FROM schedule_exceptions
                WHERE id = ?
                """,
                (exception_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Schedule exception {exception_id} not found")
        data = dict(row)
        data["active"] = bool(data["active"])
        data["executed"] = bool(data["executed"])
        return data

    def list_schedule_exceptions(
        self,
        *,
        schedule_id: Optional[int] = None,
        only_active: bool = False,
    ) -> List[Dict[str, Any]]:
        clauses = []
        params: List[Any] = []
        if schedule_id is not None:
            clauses.append("schedule_id = ?")
            params.append(schedule_id)
        if only_active:
            clauses.append("active = 1")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self._connect() as conn:
            rows = conn.execute(
                f"""
                SELECT
                    id, schedule_id, created_at, change_type, original_local_date,
                    new_run_at_utc, note, active, executed
                FROM schedule_exceptions
                {where}
                ORDER BY id DESC
                """,
                params,
            ).fetchall()

        out: List[Dict[str, Any]] = []
        for row in rows:
            item = dict(row)
            item["active"] = bool(item["active"])
            item["executed"] = bool(item["executed"])
            out.append(item)
        return out

    def find_active_exception_for_date(
        self,
        *,
        schedule_id: int,
        original_local_date: str,
    ) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    id, schedule_id, created_at, change_type, original_local_date,
                    new_run_at_utc, note, active, executed
                FROM schedule_exceptions
                WHERE schedule_id = ?
                  AND original_local_date = ?
                  AND active = 1
                ORDER BY id DESC
                LIMIT 1
                """,
                (schedule_id, original_local_date),
            ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["active"] = bool(data["active"])
        data["executed"] = bool(data["executed"])
        return data

    def delete_schedule_exception(self, exception_id: int) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "DELETE FROM schedule_exceptions WHERE id = ?",
                    (exception_id,),
                )
                conn.commit()

    def set_schedule_exception_active(self, exception_id: int, active: bool) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE schedule_exceptions SET active = ? WHERE id = ?",
                    (1 if active else 0, exception_id),
                )
                conn.commit()

    def mark_schedule_exception_executed(self, exception_id: int) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.execute(
                    "UPDATE schedule_exceptions SET executed = 1, active = 0 WHERE id = ?",
                    (exception_id,),
                )
                conn.commit()
