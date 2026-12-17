"""Native headless catalog introspector for OK-NTE (Git source mode)."""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any


def _safe(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _safe(v) for k, v in value.items()}
    return str(value)


class _DummyStub:
    def __init__(self, *args, **kwargs):
        pass

    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return _DummyStub()

    def __call__(self, *args, **kwargs):
        return _DummyStub()

    def __bool__(self):
        return False

    def __iter__(self):
        return iter(())


class _DummyGlobalConfig(dict):
    def get_config(self, *args, **kwargs):
        return {}


def _make_dummy_env(configs_dir: Path):
    class _DummyEvent:
        def is_set(self):
            return False

    class _DummyExec:
        exit_event = _DummyEvent()
        debug_mode = False
        device_manager = _DummyStub()
        scene = _DummyStub()
        ocr_lib = None
        locale = None
        global_config = _DummyGlobalConfig()
        onetime_tasks = []
        trigger_tasks = []
        config_folder = str(configs_dir)

        def get_task_by_class(self, cls):
            return None

        def get_task_by_class_name(self, name):
            return None

        def get_global_config(self, *args, **kwargs):
            return {}

        def __getattr__(self, name):
            if name.startswith("__") and name.endswith("__"):
                raise AttributeError(name)
            return _DummyStub()

    class _DummyApp:
        config = {"config_folder": str(configs_dir)}
        app_path = str(configs_dir.parent)
        device_manager = _DummyStub()
        locale = _DummyStub()

        def tr(self, text):
            return text

        def get_global_config(self, *args, **kwargs):
            return {}

        def __getattr__(self, name):
            if name.startswith("__") and name.endswith("__"):
                raise AttributeError(name)
            return _DummyStub()

    return _DummyExec(), _DummyApp()


def _extract_task(module_name: str, class_name: str, category: str, configs_dir: Path) -> dict[str, Any]:
    mod = importlib.import_module(module_name)
    cls = getattr(mod, class_name)
    executor, app = _make_dummy_env(configs_dir)

    inst = None
    for args in ((executor, app), (executor,), ()):
        try:
            inst = cls(*args)
            break
        except Exception:
            inst = None

    name = getattr(inst, "name", None) or getattr(cls, "TASK_NAME", None) or class_name
    doc_line = (cls.__doc__ or "").strip().splitlines()[0] if (cls.__doc__ or "").strip() else ""
    desc = getattr(inst, "description", "") or doc_line
    group = getattr(inst, "group_name", "") or ""
    default_cfg = dict(getattr(inst, "default_config", {}) or {})
    cfg_type = dict(getattr(inst, "config_type", {}) or {})
    cfg_desc = dict(getattr(inst, "config_description", {}) or {})

    cfg_file = configs_dir / f"{class_name}.json"
    saved_cfg = {}
    if cfg_file.is_file():
        try:
            raw = json.loads(cfg_file.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                saved_cfg = raw
        except Exception:
            saved_cfg = {}

    for k, v in saved_cfg.items():
        if k not in default_cfg and not str(k).startswith("_"):
            default_cfg[k] = v

    for hidden in ("Exit After Task",):
        default_cfg.pop(hidden, None)

    return {
        "class_name": class_name,
        "module": module_name,
        "title": str(name),
        "description": str(desc),
        "group_name": str(group),
        "category": category,
        "config_file": str(cfg_file),
        "default_config": _safe(default_cfg),
        "config_type": _safe(cfg_type),
        "config_description": _safe(cfg_desc),
        "saved_config": _safe(saved_cfg),
    }


def main() -> int:
    working_dir = Path(sys.argv[1]).resolve()
    output_path = Path(sys.argv[2]).resolve()
    sys.path.insert(0, str(working_dir))
    custom_dir = working_dir / "ok_tasks"
    if custom_dir.is_dir():
        sys.path.insert(0, str(custom_dir))

    os.environ["OK_DISABLE_PYAPPIFY"] = "1"
    os.chdir(working_dir)

    from src.config import config

    configs_dir = working_dir / config.get("config_folder", "configs")
    tasks: list[dict[str, Any]] = []
    errors: list[str] = []

    for section, default_cat in (("onetime_tasks", "onetime"), ("trigger_tasks", "trigger")):
        for entry in config.get(section, []):
            if not isinstance(entry, (list, tuple)) or len(entry) < 2:
                continue
            mod_name, cls_name = entry[0], entry[1]
            if ".daily." in mod_name:
                cat = "daily"
            elif ".debug." in mod_name or cls_name.startswith("Debug") or cls_name.endswith("TestTask"):
                cat = "debug"
            else:
                cat = default_cat
            try:
                tasks.append(_extract_task(mod_name, cls_name, cat, configs_dir))
            except Exception as exc:
                errors.append(f"{cls_name}: {type(exc).__name__}: {exc}")

    if (custom_dir / "ElymsDailyGiftTask.py").is_file():
        try:
            tasks.append(_extract_task("ElymsDailyGiftTask", "ElymsDailyGiftTask", "custom", configs_dir))
        except Exception as exc:
            errors.append(f"ElymsDailyGiftTask: {type(exc).__name__}: {exc}")

    payload = {
        "version": str(config.get("version", "unknown")),
        "tasks": tasks,
        "errors": errors,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
