"""Headless pure-Python runner for ANY OK-NTE task (Git source mode, symmetric to ap_ok_worker.py).

Runs inside `.tools/OK-NTE/venv/Scripts/python.exe` with `use_gui=False` directly on
`.tools/OK-NTE/working` — no ok-nte.exe GUI, no PyInstaller wrapper.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path
from threading import Event, Thread


def main() -> int:
    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    from nte_session import require_child_session

    session = require_child_session()
    args = list(sys.argv[1:])

    override_path = None
    filtered = []
    i = 0
    while i < len(args):
        if args[i] == "--config-override" and i + 1 < len(args):
            override_path = Path(args[i + 1])
            i += 2
        else:
            filtered.append(args[i])
            i += 1

    task_key, result_str, stop_str = filtered[:3]
    result_path = Path(result_str)
    stop_path = Path(stop_str)

    overrides = {}
    if override_path and override_path.is_file():
        overrides = json.loads(override_path.read_text(encoding="utf-8-sig"))

    working_dir = Path.cwd().resolve()
    sys.path.insert(0, str(working_dir))
    custom_dir = working_dir / "ok_tasks"
    if custom_dir.is_dir():
        sys.path.insert(0, str(custom_dir))

    may_start = task_key in ("nte.start", "LauncherTask")
    argv = [str(working_dir / "main.py"), "--headless"]
    if may_start:
        argv += ["--resize", "1920x1080"]
    sys.argv = argv

    from src.config import config
    from src.patches.startup_patches import install_startup_patches

    install_startup_patches()

    from ok import OK, TaskDisabledException
    import nte_ok_tasks

    # Map special step keys to project step classes or generic runner
    special_map = {
        "nte.start": "NteStartStep",
        "nte.coffee_income_only": "NteCoffeeStep",
        "nte.activity_only": "NteActivityStep",
        "nte.battle_pass_only": "NteBattlePassStep",
    }

    settings = dict(config)
    settings.pop("gui", None)
    settings.update(use_gui=False, custom_tasks=True, plugin=False, trigger_tasks=[])
    settings["screenshots_folder"] = str(result_path.with_suffix(".screenshots"))

    # Register our NteGenericStep & special steps dynamically without needing files in ok_tasks/
    extra_tasks = [
        ["nte_ok_tasks", "NteStartStep"],
        ["nte_ok_tasks", "NteCoffeeStep"],
        ["nte_ok_tasks", "NteActivityStep"],
        ["nte_ok_tasks", "NteBattlePassStep"],
        ["NteGenericStep", "NteGenericStep"],
    ]
    if (custom_dir / "ElymsDailyGiftTask.py").is_file():
        extra_tasks.append(["ElymsDailyGiftTask", "ElymsDailyGiftTask"])

    settings["onetime_tasks"] = [*config.get("onetime_tasks", []), *extra_tasks]

    os.environ["NTE_FLOW_STEP_RESULT"] = str(result_path)
    os.environ["NTE_FLOW_STEP_STOP"] = str(stop_path)
    if task_key not in special_map:
        os.environ["NTE_GENERIC_TARGET_CLASS"] = task_key
        if override_path:
            os.environ["NTE_GENERIC_CONFIG_JSON"] = str(override_path)

    runtime = OK(settings)
    done = Event()

    def watch():
        while not done.wait(0.25):
            if stop_path.is_file():
                runtime.exit_event.set()
                return

    status = {}
    try:
        card_name = special_map.get(task_key, "NteGenericStep")
        task, _ = runtime.get_task(card_name)
        tracker = Thread(target=watch, daemon=True)
        tracker.start()
        runtime.run_task(task, exit_after=False)
    except TaskDisabledException:
        stopped = stop_path.is_file()
        if not result_path.is_file():
            status = {
                "status": "cancelled" if stopped else "failed",
                "detail": "已停止任务。" if stopped else "OK-NTE 中止了任务。",
            }
    except Exception as exc:
        traceback.print_exc()
        if not result_path.is_file():
            status = {"status": "failed", "detail": str(exc) or type(exc).__name__}
    finally:
        done.set()
        try:
            runtime.quit()
        except Exception:
            pass

    if not result_path.is_file():
        if not status:
            status = {"status": "failed", "detail": "OK-NTE 未返回任务结果。"}
        tmp = result_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
        tmp.replace(result_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
