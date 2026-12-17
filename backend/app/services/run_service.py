"""Flow run orchestration, real-time progress polling, history/log/screenshot inspection, and DingTalk notifications."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

from app.core.events import event_bus
from app.core.paths import FLOW_RUNS_DIR, ensure_dirs
from app.core.storage import storage, utc_now_iso
from app.services.catalog_service import catalog_service
from app.services.flow_service import flow_service
from app.services.twin_controller import twin_controller


def _send_dingtalk(webhook: str, text: str) -> None:
    url = (webhook or "").strip()
    if not url:
        return
    try:
        with httpx.Client(timeout=10.0) as client:
            client.post(url, json={"msgtype": "text", "text": {"content": text}})
    except Exception:
        pass


class RunService:
    def __init__(self) -> None:
        ensure_dirs()
        self._lock = threading.Lock()
        self._active_run_id: str | None = None

    @property
    def active_run_id(self) -> str | None:
        return self._active_run_id

    def start_flow_run(
        self,
        *,
        flow_id: str | None = None,
        inline_flow: dict[str, Any] | None = None,
        single_step: dict[str, Any] | None = None,
        trigger: str = "manual",
        after_action: str = "keep",
    ) -> dict[str, Any]:
        with self._lock:
            if self._active_run_id is not None:
                raise RuntimeError(f"当前已有任务正在运行 ({self._active_run_id})，请先等待结束或停止。")

            if single_step is not None:
                node_meta = catalog_service.find_node(single_step.get("tool"), single_step["task"])
                title = single_step.get("title") or (node_meta["title"] if node_meta else single_step["task"])
                flow_doc = {
                    "id": None,
                    "name": f"单节点试跑：{title}",
                    "steps": [
                        {
                            "id": "single_1",
                            "tool": single_step.get("tool") or (node_meta["tool_id"] if node_meta else "ok-nte"),
                            "task": single_step["task"],
                            "title": title,
                            "enabled": True,
                            "on_error": "stop",
                            "retry": int(single_step.get("retry", 0)),
                            "timeout_sec": single_step.get(
                                "timeout_sec",
                                node_meta.get("default_timeout_sec", 900) if node_meta else 900,
                            ),
                            "config_overrides": dict(single_step.get("config_overrides") or {}),
                        }
                    ],
                    "finally": [],
                }
            elif inline_flow is not None:
                flow_doc = inline_flow
            elif flow_id is not None:
                flow_doc = flow_service.get_flow(flow_id)
            else:
                raise ValueError("必须提供 flow_id、inline_flow 或 single_step。")

            run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
            run_dir = FLOW_RUNS_DIR / run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            settings = storage.get_settings()

            plan = {
                "run_id": run_id,
                "name": flow_doc["name"],
                "run_dir": str(run_dir),
                "steps": flow_doc.get("steps") or [],
                "finally": flow_doc.get("finally") or [],
                "settings": settings,
            }
            plan_file = run_dir / "plan.json"
            plan_file.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            run_record = storage.create_run(
                run_id=run_id,
                flow_id=flow_doc.get("id"),
                flow_name=flow_doc["name"],
                trigger=trigger,
                log_dir=str(run_dir),
                plan=plan,
            )
            self._active_run_id = run_id

        event_bus.emit_sync("run.updated", run_record)
        threading.Thread(
            target=self._execute_thread,
            args=(run_id, plan_file, run_dir, settings, after_action),
            daemon=True,
        ).start()
        return run_record

    def _execute_thread(
        self,
        run_id: str,
        plan_file: Path,
        run_dir: Path,
        settings: dict[str, Any],
        after_action: str,
    ) -> None:
        steps_state: list[dict[str, Any]] = []
        final_status = "failed"
        error_msg: str | None = None
        try:
            # Ensure child session & agent are ready
            twin_status = twin_controller.get_status()
            if twin_status["state"] != "active" or not twin_status["agent_online"]:
                if settings.get("auto_start_twin_on_run", True):
                    event_bus.emit_sync("run.log", {"run_id": run_id, "line": "分身未连接，正在自动启动/重连桌面分身..."})
                    twin_controller.start()
                else:
                    raise RuntimeError("桌面分身未开启，请先在「桌面分身」页面开启或重连。")

            # Dispatch to child-session agent
            with httpx.Client(timeout=15.0, trust_env=False) as client:
                r = client.post(
                    f"{twin_controller.agent_base}/flow/start",
                    json={"run_id": run_id, "plan_file": str(plan_file), "run_dir": str(run_dir)},
                )
                if r.status_code != 200:
                    raise RuntimeError(f"无法在分身内启动 Flow: {r.text}")

            cursor = 0
            while True:
                time.sleep(0.5)
                try:
                    with httpx.Client(timeout=5.0, trust_env=False) as client:
                        res = client.get(
                            f"{twin_controller.agent_base}/flow/events",
                            params={"run_id": run_id, "cursor": cursor},
                        )
                        if res.status_code != 200:
                            continue
                        payload = res.json()
                except Exception:
                    # Check if flow.json finished or session dropped
                    sf = twin_controller.get_status()
                    if sf["state"] == "closed":
                        error_msg = "桌面分身在执行期间已注销。"
                        break
                    continue

                cursor = payload.get("next_cursor", cursor)
                for ev in payload.get("events", []):
                    etype = ev.get("event")
                    if etype in ("step_start", "step_done", "step_retry"):
                        rec = ev.get("record")
                        if rec:
                            idx = rec["index"]
                            replaced = False
                            for i, old in enumerate(steps_state):
                                if old["index"] == idx:
                                    steps_state[i] = rec
                                    replaced = True
                                    break
                            if not replaced:
                                steps_state.append(rec)
                            updated = storage.update_run(run_id, steps=steps_state)
                            event_bus.emit_sync("run.updated", updated)
                            if etype == "step_retry":
                                event_bus.emit_sync("run.log", {"run_id": run_id, "line": f"[{rec['title']}] {ev.get('detail', '')}"})
                    elif etype == "flow_done":
                        final_status = ev.get("status", "completed")
                        if ev.get("steps"):
                            steps_state = ev["steps"]
                    elif etype == "log":
                        event_bus.emit_sync("run.log", {"run_id": run_id, "line": ev.get("line", "")})

                if payload.get("done"):
                    if final_status == "failed" and payload.get("exit_code") == 0:
                        final_status = "completed"
                    elif payload.get("exit_code") == 130:
                        final_status = "cancelled"
                    break

        except Exception as exc:
            error_msg = str(exc) or type(exc).__name__
            final_status = "failed"
        finally:
            finished = storage.update_run(
                run_id,
                status=final_status,
                steps=steps_state,
                finished_at=utc_now_iso(),
                error=error_msg,
            )
            with self._lock:
                self._active_run_id = None
            event_bus.emit_sync("run.updated", finished)

            # Optional post-run twin action (used by schedules)
            try:
                if after_action == "disconnect":
                    twin_controller.disconnect()
                elif after_action == "stop":
                    twin_controller.stop()
            except Exception:
                pass

            # Optional DingTalk notification
            if settings.get("dingtalk_webhook") and finished:
                summary_lines = [
                    f"【多游戏自动化】{finished['flow_name']} - {final_status}",
                    *(f"- {s['title']}: [{s['status']}] {s.get('detail', '')}" for s in steps_state),
                ]
                if error_msg:
                    summary_lines.append(f"异常：{error_msg}")
                _send_dingtalk(settings["dingtalk_webhook"], "\n".join(summary_lines))

    def stop_active_run(self) -> dict[str, Any]:
        run_id = self._active_run_id
        if not run_id:
            return {"ok": True, "message": "当前没有正在运行的任务。"}
        run = storage.get_run(run_id)
        if run and run.get("log_dir"):
            try:
                (Path(run["log_dir"]) / "run.stop").touch()
            except Exception:
                pass
        try:
            with httpx.Client(timeout=3.0, trust_env=False) as client:
                client.post(f"{twin_controller.agent_base}/flow/stop")
        except Exception:
            pass
        return {"ok": True, "run_id": run_id, "message": "已发送停止信号。"}

    def list_runs(self, limit: int = 40) -> list[dict[str, Any]]:
        db_runs = storage.list_runs(limit=limit)
        seen = {r["id"] for r in db_runs}
        # Also surface recent legacy runs from .tools/flow-runs so user has full history
        legacy: list[dict[str, Any]] = []
        if FLOW_RUNS_DIR.is_dir():
            for d in sorted(FLOW_RUNS_DIR.iterdir(), key=lambda p: p.name, reverse=True):
                if not d.is_dir() or d.name in seen:
                    continue
                fj = d / "flow.json"
                if not fj.is_file():
                    continue
                try:
                    data = json.loads(fj.read_text(encoding="utf-8-sig"))
                    steps = data.get("steps") or []
                    st = "completed"
                    if any(s.get("status") == "cancelled" for s in steps):
                        st = "cancelled"
                    elif any(s.get("status") in ("failed", "unconfirmed") for s in steps):
                        st = "failed"
                    legacy.append(
                        {
                            "id": d.name,
                            "flow_id": None,
                            "flow_name": data.get("name") or d.name,
                            "trigger": "cli",
                            "status": st,
                            "started_at": datetime.fromtimestamp(d.stat().st_mtime).isoformat(timespec="seconds"),
                            "finished_at": datetime.fromtimestamp(fj.stat().st_mtime).isoformat(timespec="seconds"),
                            "log_dir": str(d),
                            "steps": steps,
                            "plan": {},
                            "error": None,
                        }
                    )
                    if len(db_runs) + len(legacy) >= limit:
                        break
                except Exception:
                    continue
        merged = db_runs + legacy
        merged.sort(key=lambda r: r["started_at"], reverse=True)
        return merged[:limit]

    def get_run_detail(self, run_id: str) -> dict[str, Any]:
        run = storage.get_run(run_id)
        if not run:
            d = FLOW_RUNS_DIR / run_id
            if not d.is_dir():
                raise FileNotFoundError(f"运行记录不存在: {run_id}")
            fj = d / "flow.json"
            data = json.loads(fj.read_text(encoding="utf-8-sig")) if fj.is_file() else {}
            run = {
                "id": run_id,
                "flow_id": None,
                "flow_name": data.get("name") or run_id,
                "trigger": "cli",
                "status": "completed",
                "started_at": datetime.fromtimestamp(d.stat().st_mtime).isoformat(timespec="seconds"),
                "finished_at": None,
                "log_dir": str(d),
                "steps": data.get("steps") or [],
                "plan": {},
                "error": None,
            }
        log_dir = Path(run["log_dir"]) if run.get("log_dir") else (FLOW_RUNS_DIR / run_id)
        logs = sorted(p.name for p in log_dir.glob("*.log")) if log_dir.is_dir() else []
        screenshots: list[str] = []
        if log_dir.is_dir():
            for ext in ("*.png", "*.jpg", "*.jpeg"):
                for img in log_dir.rglob(ext):
                    screenshots.append(str(img.relative_to(log_dir)).replace("\\", "/"))
        run["log_files"] = logs
        run["screenshots"] = sorted(screenshots)[:60]
        return run

    def read_log_file(self, run_id: str, filename: str, tail_bytes: int = 120000) -> str:
        log_dir = (FLOW_RUNS_DIR / run_id).resolve()
        target = (log_dir / filename).resolve()
        if log_dir not in target.parents or not target.is_file():
            raise FileNotFoundError("日志文件不存在。")
        raw = target.read_bytes()
        if len(raw) > tail_bytes:
            raw = raw[-tail_bytes:]
        return raw.decode("utf-8", errors="replace")


run_service = RunService()
