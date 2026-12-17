"""Headless catalog dump card for OK-NTE. Writes all registered tasks and config schemas to JSON."""

import json
import os
from pathlib import Path
from ok import BaseTask


def _safe(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _safe(v) for k, v in value.items()}
    return str(value)


def _dump_from_executor(executor):
    out = os.environ.get("MGA_NTE_CATALOG_OUT")
    if not out or executor is None:
        return
    root = Path.cwd()
    configs_dir = root / "configs"
    tasks = []
    seen = set()

    def collect(task_list, default_cat):
        for task in task_list or []:
            cls_name = type(task).__name__
            if cls_name in seen:
                continue
            if cls_name in ("NteCatalogDumpTask", "NteGenericStep"):
                continue
            if cls_name.startswith("Nte") and cls_name.endswith("Step"):
                continue
            seen.add(cls_name)
            mod = getattr(type(task), "__module__", "")
            if ".daily." in mod:
                cat = "daily"
            elif ".debug." in mod or cls_name.startswith("Debug") or cls_name.endswith("TestTask"):
                cat = "debug"
            elif ".trigger." in mod or default_cat == "trigger":
                cat = "trigger"
            elif cls_name == "ElymsDailyGiftTask":
                cat = "custom"
            else:
                cat = default_cat

            default_cfg = dict(getattr(task, "default_config", {}) or {})
            for hidden in ("Exit After Task",):
                default_cfg.pop(hidden, None)
            cfg_type = dict(getattr(task, "config_type", {}) or {})
            cfg_desc = dict(getattr(task, "config_description", {}) or {})

            cfg_file = configs_dir / f"{cls_name}.json"
            saved_cfg = {}
            if cfg_file.is_file():
                try:
                    saved_cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
                except Exception:
                    saved_cfg = {}
            for k, v in saved_cfg.items():
                if k not in default_cfg and not str(k).startswith("_"):
                    default_cfg[k] = v

            tasks.append({
                "class_name": cls_name,
                "module": mod,
                "title": str(getattr(task, "name", "") or cls_name),
                "description": str(getattr(task, "description", "") or ""),
                "group_name": str(getattr(task, "group_name", "") or ""),
                "category": cat,
                "config_file": str(cfg_file),
                "default_config": _safe(default_cfg),
                "config_type": _safe(cfg_type),
                "config_description": _safe(cfg_desc),
                "saved_config": _safe(saved_cfg),
            })

    collect(getattr(executor, "onetime_tasks", []), "onetime")
    collect(getattr(executor, "trigger_tasks", []), "trigger")

    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"tasks": tasks, "errors": []}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out_path)


class NteCatalogDumpTask(BaseTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "__catalog_dump__"
        self.visible = False

    def run(self):
        _dump_from_executor(self.executor)
