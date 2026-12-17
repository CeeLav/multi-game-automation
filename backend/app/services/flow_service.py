"""Flow JSON CRUD service with full backward compatibility for existing flows/*.json."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.core.paths import FLOWS_DIR, ensure_dirs
from app.services.catalog_service import LEGACY_TASK_MAP, catalog_service

SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")


def _normalize_step(raw: dict[str, Any], index: int, section: str) -> dict[str, Any]:
    task = str(raw.get("task", "")).strip()
    tool = raw.get("tool")
    overrides = dict(raw.get("config_overrides") or {})

    # Upgrade legacy task keys seamlessly while preserving overrides
    mapped = LEGACY_TASK_MAP.get(task)
    if mapped and (not tool or tool == mapped[0]):
        mapped_tool, mapped_task, preset = mapped
        tool = mapped_tool
        task = mapped_task
        merged = dict(preset)
        merged.update(overrides)
        overrides = merged
    elif not tool:
        if task.startswith("nte."):
            tool = "ok-nte"
        elif task.startswith("ap."):
            tool = "ok-ap"
        elif task.startswith("sp."):
            tool = "ok-spa"
        elif task.startswith("sys."):
            tool = "builtin"
        else:
            node = catalog_service.find_node(None, task)
            tool = node["tool_id"] if node else "ok-nte"

    node_meta = catalog_service.find_node(tool, task)
    default_timeout = node_meta.get("default_timeout_sec", 900) if node_meta else 900
    timeout = raw["timeout_sec"] if "timeout_sec" in raw else default_timeout

    return {
        "id": str(raw.get("id") or f"{section}_{index}_{uuid4().hex[:6]}"),
        "tool": tool,
        "task": task,
        "title": raw.get("title") or (node_meta["title"] if node_meta else "当前版本不可用的任务"),
        "enabled": bool(raw.get("enabled", True)),
        "on_error": "stop" if (section != "finally" and raw.get("on_error") == "stop") else "continue",
        "retry": max(0, int(raw.get("retry", 0))),
        "timeout_sec": timeout,
        "config_overrides": overrides,
    }


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", name.strip().lower()).strip("-")
    if not slug or not SAFE_ID_RE.match(slug):
        return f"flow-{uuid4().hex[:8]}"
    return slug[:48]


class FlowService:
    def __init__(self) -> None:
        ensure_dirs()

    def _flow_path(self, flow_id: str) -> Path:
        if not SAFE_ID_RE.match(flow_id):
            raise ValueError(f"非法的 Flow ID: {flow_id}")
        return FLOWS_DIR / f"{flow_id}.json"

    def list_flows(self) -> list[dict[str, Any]]:
        ensure_dirs()
        flows: list[dict[str, Any]] = []
        for path in sorted(FLOWS_DIR.glob("*.json")):
            try:
                flows.append(self.get_flow(path.stem))
            except Exception:
                continue
        return flows

    def get_flow(self, flow_id: str) -> dict[str, Any]:
        path = self._flow_path(flow_id)
        if not path.is_file():
            raise FileNotFoundError(f"Flow 不存在: {flow_id}")
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        steps = [_normalize_step(s, idx + 1, "step") for idx, s in enumerate(doc.get("steps") or [])]
        cleanup = [_normalize_step(s, idx + 1, "finally") for idx, s in enumerate(doc.get("finally") or [])]
        return {
            "id": flow_id,
            "schema_version": int(doc.get("schema_version", 2)),
            "name": str(doc.get("name") or flow_id),
            "description": str(doc.get("description") or ""),
            "steps": steps,
            "finally": cleanup,
            "file_path": str(path),
            "updated_at": path.stat().st_mtime,
        }

    def save_flow(self, flow_id: str | None, payload: dict[str, Any]) -> dict[str, Any]:
        name = str(payload.get("name") or "").strip()
        if not name:
            raise ValueError("Flow 名称不能为空。")
        fid = flow_id or payload.get("id") or _slugify(name)
        fid = str(fid).strip()
        path = self._flow_path(fid)
        if flow_id is None and path.is_file():
            fid = f"{fid}-{uuid4().hex[:4]}"
            path = self._flow_path(fid)

        steps = [_normalize_step(s, idx + 1, "step") for idx, s in enumerate(payload.get("steps") or [])]
        cleanup = [_normalize_step(s, idx + 1, "finally") for idx, s in enumerate(payload.get("finally") or [])]
        if not steps and not cleanup:
            raise ValueError("Flow 至少需要一个步骤节点。")

        doc = {
            "schema_version": 2,
            "name": name,
            "description": str(payload.get("description") or ""),
            "steps": [
                {
                    "id": s["id"],
                    "tool": s["tool"],
                    "task": s["task"],
                    "enabled": s["enabled"],
                    "on_error": s["on_error"],
                    "retry": s["retry"],
                    "timeout_sec": s["timeout_sec"],
                    "config_overrides": s["config_overrides"],
                }
                for s in steps
            ],
            "finally": [
                {
                    "id": s["id"],
                    "tool": s["tool"],
                    "task": s["task"],
                    "enabled": s["enabled"],
                    "on_error": "continue",
                    "retry": s["retry"],
                    "timeout_sec": s["timeout_sec"],
                    "config_overrides": s["config_overrides"],
                }
                for s in cleanup
            ],
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return self.get_flow(fid)

    def delete_flow(self, flow_id: str) -> None:
        path = self._flow_path(flow_id)
        if not path.is_file():
            raise FileNotFoundError(f"Flow 不存在: {flow_id}")
        path.unlink()


flow_service = FlowService()
