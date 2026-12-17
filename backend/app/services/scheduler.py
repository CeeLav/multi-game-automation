"""Lightweight background cron scheduler for automated daily/weekly game Flows."""

from __future__ import annotations

import threading
import time
from datetime import datetime

from app.core.storage import storage, utc_now_iso
from app.services.run_service import run_service


class SchedulerService:
    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._triggered_keys: set[str] = set()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(15.0):
            try:
                self._tick()
            except Exception:
                pass

    def _tick(self) -> None:
        now = datetime.now()
        hhmm = now.strftime("%H:%M")
        weekday = now.isoweekday()  # 1=Mon .. 7=Sun
        minute_key = now.strftime("%Y%m%d%H%M")

        # Keep memory bounded
        if len(self._triggered_keys) > 200:
            self._triggered_keys = {k for k in self._triggered_keys if k.endswith(minute_key)}

        for sched in storage.list_schedules():
            if not sched.get("enabled"):
                continue
            if sched.get("time_of_day") != hhmm:
                continue
            if weekday not in (sched.get("days_of_week") or []):
                continue
            dedup = f"{sched['id']}@{minute_key}"
            if dedup in self._triggered_keys:
                continue
            if run_service.active_run_id is not None:
                continue
            self._triggered_keys.add(dedup)
            try:
                run = run_service.start_flow_run(
                    flow_id=sched["flow_id"],
                    trigger=f"schedule:{sched['name']}",
                    after_action=sched.get("after_action", "keep"),
                )
                storage.upsert_schedule(
                    {
                        **sched,
                        "last_run_at": utc_now_iso(),
                        "last_run_id": run["id"],
                    }
                )
            except Exception:
                pass


scheduler_service = SchedulerService()
