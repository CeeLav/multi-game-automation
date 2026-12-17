"""SQLite persistence for runs, schedules, settings, and tool jobs."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

from app.core.paths import PLATFORM_DB, ensure_dirs

DEFAULT_SETTINGS: dict[str, Any] = {
    "proxy_mode": "system",  # system | custom | direct
    "proxy_url": "http://127.0.0.1:7890",
    "ap_exe_path": r"D:\AzurPromilia\AzurPromilia_Game\AzurPromilia.exe",
    "sp_game_path": "",  # 白银之城 Shipping.exe 或游戏根目录；留空自动查找
    "dingtalk_webhook": "",
    "default_stream_quality": "balanced",
    "auto_start_twin_on_run": True,
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class Storage:
    def __init__(self) -> None:
        ensure_dirs()
        self._lock = threading.RLock()
        self._init_db()

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(PLATFORM_DB), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    flow_id TEXT,
                    flow_name TEXT NOT NULL,
                    trigger TEXT NOT NULL DEFAULT 'manual',
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    log_dir TEXT,
                    steps_json TEXT NOT NULL DEFAULT '[]',
                    plan_json TEXT NOT NULL DEFAULT '{}',
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS schedules (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    flow_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    time_of_day TEXT NOT NULL,
                    days_of_week TEXT NOT NULL DEFAULT '[1,2,3,4,5,6,7]',
                    auto_start_twin INTEGER NOT NULL DEFAULT 1,
                    after_action TEXT NOT NULL DEFAULT 'keep',
                    last_run_at TEXT,
                    last_run_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tool_jobs (
                    id TEXT PRIMARY KEY,
                    tool_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target_version TEXT,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT '',
                    progress REAL NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    error TEXT
                );
                """
            )
            conn.execute(
                "UPDATE runs SET status='failed', finished_at=?, error='服务重启导致任务中断' WHERE status IN ('running','queued')",
                (utc_now_iso(),),
            )
            conn.commit()

    # ---------- Settings ----------
    def get_settings(self) -> dict[str, Any]:
        result = dict(DEFAULT_SETTINGS)
        with self._lock, self._conn() as conn:
            for row in conn.execute("SELECT key, value FROM settings"):
                try:
                    result[row["key"]] = json.loads(row["value"])
                except json.JSONDecodeError:
                    result[row["key"]] = row["value"]
        return result

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._conn() as conn:
            for k, v in patch.items():
                conn.execute(
                    "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (k, json.dumps(v, ensure_ascii=False)),
                )
            conn.commit()
        return self.get_settings()

    # ---------- Runs ----------
    def create_run(
        self,
        run_id: str,
        flow_id: str | None,
        flow_name: str,
        trigger: str,
        log_dir: str,
        plan: dict[str, Any],
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock, self._conn() as conn:
            conn.execute(
                """INSERT INTO runs(id, flow_id, flow_name, trigger, status, started_at, log_dir, steps_json, plan_json)
                   VALUES (?, ?, ?, ?, 'running', ?, ?, '[]', ?)""",
                (run_id, flow_id, flow_name, trigger, now, log_dir, json.dumps(plan, ensure_ascii=False)),
            )
            conn.commit()
        return self.get_run(run_id)  # type: ignore[return-value]

    def update_run(
        self,
        run_id: str,
        *,
        status: str | None = None,
        steps: list[dict[str, Any]] | None = None,
        finished_at: str | None = None,
        error: str | None = None,
    ) -> dict[str, Any] | None:
        fields = []
        values: list[Any] = []
        if status is not None:
            fields.append("status=?")
            values.append(status)
        if steps is not None:
            fields.append("steps_json=?")
            values.append(json.dumps(steps, ensure_ascii=False))
        if finished_at is not None:
            fields.append("finished_at=?")
            values.append(finished_at)
        if error is not None:
            fields.append("error=?")
            values.append(error)
        if not fields:
            return self.get_run(run_id)
        values.append(run_id)
        with self._lock, self._conn() as conn:
            conn.execute(f"UPDATE runs SET {', '.join(fields)} WHERE id=?", values)
            conn.commit()
        return self.get_run(run_id)

    def _row_to_run(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "flow_id": row["flow_id"],
            "flow_name": row["flow_name"],
            "trigger": row["trigger"],
            "status": row["status"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "log_dir": row["log_dir"],
            "steps": json.loads(row["steps_json"] or "[]"),
            "plan": json.loads(row["plan_json"] or "{}"),
            "error": row["error"],
        }

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            return self._row_to_run(row) if row else None

    def list_runs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_run(r) for r in rows]

    # ---------- Schedules ----------
    def _row_to_schedule(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "name": row["name"],
            "flow_id": row["flow_id"],
            "enabled": bool(row["enabled"]),
            "time_of_day": row["time_of_day"],
            "days_of_week": json.loads(row["days_of_week"] or "[1,2,3,4,5,6,7]"),
            "auto_start_twin": bool(row["auto_start_twin"]),
            "after_action": row["after_action"],
            "last_run_at": row["last_run_at"],
            "last_run_id": row["last_run_id"],
            "created_at": row["created_at"],
        }

    def list_schedules(self) -> list[dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM schedules ORDER BY time_of_day ASC, created_at ASC"
            ).fetchall()
            return [self._row_to_schedule(r) for r in rows]

    def get_schedule(self, sid: str) -> dict[str, Any] | None:
        with self._lock, self._conn() as conn:
            row = conn.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone()
            return self._row_to_schedule(row) if row else None

    def upsert_schedule(self, data: dict[str, Any]) -> dict[str, Any]:
        now = data.get("created_at") or utc_now_iso()
        with self._lock, self._conn() as conn:
            conn.execute(
                """INSERT INTO schedules(id, name, flow_id, enabled, time_of_day, days_of_week, auto_start_twin, after_action, last_run_at, last_run_id, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     name=excluded.name, flow_id=excluded.flow_id, enabled=excluded.enabled,
                     time_of_day=excluded.time_of_day, days_of_week=excluded.days_of_week,
                     auto_start_twin=excluded.auto_start_twin, after_action=excluded.after_action,
                     last_run_at=COALESCE(excluded.last_run_at, schedules.last_run_at),
                     last_run_id=COALESCE(excluded.last_run_id, schedules.last_run_id)
                """,
                (
                    data["id"],
                    data["name"],
                    data["flow_id"],
                    1 if data.get("enabled", True) else 0,
                    data["time_of_day"],
                    json.dumps(data.get("days_of_week", [1, 2, 3, 4, 5, 6, 7])),
                    1 if data.get("auto_start_twin", True) else 0,
                    data.get("after_action", "keep"),
                    data.get("last_run_at"),
                    data.get("last_run_id"),
                    now,
                ),
            )
            conn.commit()
        return self.get_schedule(data["id"])  # type: ignore[return-value]

    def delete_schedule(self, sid: str) -> None:
        with self._lock, self._conn() as conn:
            conn.execute("DELETE FROM schedules WHERE id=?", (sid,))
            conn.commit()

    # ---------- Tool Jobs ----------
    def save_tool_job(self, job: dict[str, Any]) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """INSERT INTO tool_jobs(id, tool_id, action, target_version, status, stage, progress, message, started_at, finished_at, error)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     status=excluded.status, stage=excluded.stage, progress=excluded.progress,
                     message=excluded.message, finished_at=excluded.finished_at, error=excluded.error
                """,
                (
                    job["id"],
                    job["tool_id"],
                    job["action"],
                    job.get("target_version"),
                    job["status"],
                    job.get("stage", ""),
                    float(job.get("progress", 0)),
                    job.get("message", ""),
                    job["started_at"],
                    job.get("finished_at"),
                    job.get("error"),
                ),
            )
            conn.commit()

    def list_tool_jobs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM tool_jobs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]


storage = Storage()
