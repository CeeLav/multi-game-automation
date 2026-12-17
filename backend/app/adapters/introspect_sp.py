"""Native headless catalog introspector for OK-SPA (Silver Palace, Git source mode)."""

from __future__ import annotations

import gettext
import importlib
import json
import os
import sys
from pathlib import Path
from typing import Any


CATALOG_SCHEMA = 1

# Task categories used by the platform node library.  Trigger tasks are not
# exposed as flow nodes: they are long-running pollers in the upstream app.
CATEGORY_OVERRIDES = {
    "AutoDailyTask": "daily",
    "AutoEstateTask": "daily",
    "AutoCoffeeTask": "onetime",
    "AutoCardGameTask": "onetime",
}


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


def _load_translator(working_dir: Path):
    """Load the upstream zh_CN catalog so the platform sees Chinese metadata."""
    try:
        mo = working_dir / "i18n" / "zh_CN" / "LC_MESSAGES" / "ok.mo"
        if not mo.is_file():
            return lambda text: text
        with mo.open("rb") as stream:
            translator = gettext.GNUTranslations(stream)
        return translator.gettext
    except Exception:
        return lambda text: text


def _extract_task(
    module_name: str,
    class_name: str,
    configs_dir: Path,
    translate,
) -> dict[str, Any] | None:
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

    if inst is None:
        raise RuntimeError("读取任务的显示名称及配置失败")
    if getattr(inst, "visible", True) is False:
        return None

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

    for hidden in ("Exit After Task", "_enabled"):
        default_cfg.pop(hidden, None)

    labels = {str(k): translate(str(k)) for k in default_cfg}
    descriptions = {
        str(k): translate(v) if isinstance(v, str) else v
        for k, v in cfg_desc.items()
    }

    return {
        "class_name": class_name,
        "module": module_name,
        "title": translate(str(name)),
        "description": translate(str(desc)),
        "group_name": translate(str(group)) if group else "",
        "category": CATEGORY_OVERRIDES.get(class_name, "onetime"),
        "config_file": str(cfg_file),
        "default_config": _safe(default_cfg),
        "config_type": _safe(cfg_type),
        "config_description": _safe(descriptions),
        "config_labels": _safe(labels),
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

    translate = _load_translator(working_dir)
    configs_dir = working_dir / config.get("config_folder", "configs")
    tasks: list[dict[str, Any]] = []
    errors: list[str] = []

    for entry in config.get("onetime_tasks", []):
        if not isinstance(entry, (list, tuple)) or len(entry) < 2:
            continue
        mod_name, cls_name = entry[0], entry[1]
        try:
            item = _extract_task(mod_name, cls_name, configs_dir, translate)
            if item is not None:
                tasks.append(item)
        except Exception as exc:
            errors.append(f"{cls_name}: {type(exc).__name__}: {exc}")

    payload = {
        "version": str(config.get("version", "unknown")),
        "schema": CATALOG_SCHEMA,
        "tasks": tasks,
        "errors": errors,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
