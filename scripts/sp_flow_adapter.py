"""Run OK-SPA task units in the current Windows child session."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from pathlib import Path

from nte_flow_adapter import PROJECT, STATUSES, TaskSpec, create_run_directory

OK_SPA_PYTHON = PROJECT / ".tools" / "OK-SPA" / "venv" / "Scripts" / "python.exe"
OK_SPA_WORKING = PROJECT / ".tools" / "OK-SPA" / "working"
SP_WORKER = Path(__file__).with_name("sp_ok_worker.py")
SP_LAUNCHER = Path(__file__).with_name("sp_quick_launch.py")

SP_TASKS = {
    "sp.start": TaskSpec("打开白银之城", "sp.start", timeout=420, may_start_game=True),
    "sp.daily": TaskSpec(
        "白银之城一键日常",
        "AutoDailyTask",
        timeout=1800,
        config_overrides={
            "Read Only (No Claim)": False,
            "Claim Daily Rewards": True,
        },
    ),
    "sp.estate": TaskSpec("城市地产收益", "AutoEstateTask", timeout=600),
    "sp.coffee": TaskSpec("咖啡工坊", "AutoCoffeeTask", timeout=1800, config_overrides={"Mode": "Daily"}),
    "sp.cardgame": TaskSpec("红藤卡牌", "AutoCardGameTask", timeout=3600, config_overrides={"Claim Rewards": False}),
    "sp.close": TaskSpec("关闭白银之城"),
}


class SpaExecutor:
    def __init__(self, game_path=None, directory=None, close_existing=False):
        from nte_session import require_child_session

        self.session = require_child_session()
        self.game_path = str(game_path or "").strip()
        self.directory = directory or create_run_directory()
        self.close_existing = close_existing
        self.launch_helper = None
        self.count = 0
        if not close_existing and not ctypes.windll.shell32.IsUserAnAdmin():
            raise RuntimeError("请在分身的管理员终端运行白银之城 Flow。")
        if not close_existing and not (OK_SPA_PYTHON.is_file() and (OK_SPA_WORKING / "main.py").is_file()):
            raise RuntimeError(f"找不到项目里的 OK-SPA：{OK_SPA_WORKING}")

    @staticmethod
    def _worker_running():
        import psutil

        for proc in psutil.process_iter(["exe", "cmdline"]):
            image = proc.info.get("exe")
            if not image or Path(image).parent != OK_SPA_PYTHON.parent:
                continue
            cmdline = [str(part) for part in (proc.info.get("cmdline") or [])]
            if any("sp_quick_launch.py" in part for part in cmdline):
                continue
            return True
        return False

    def _find_game(self):
        from sp_session import find_game_process

        return find_game_process(self.session)

    def _launch_game(self, prefix, timeout):
        from sp_session import game_windows, start_quick_launch_helper

        game = self._find_game()
        if game is not None:
            return "running", ""
        log_path = prefix.with_suffix(".launch.log")
        self.launch_helper = start_quick_launch_helper(
            SP_LAUNCHER,
            OK_SPA_WORKING,
            self.game_path,
            log_path,
            str(OK_SPA_PYTHON),
        )
        deadline = time.monotonic() + (min(timeout, 180) if timeout else 180)
        while time.monotonic() < deadline:
            helper = self.launch_helper
            if helper.poll() is not None:
                game = self._find_game()
                if game is not None and game_windows(game.pid):
                    return "fresh", ""
                return "failed", f"Silver Palace 快速启动失败，详见 {log_path.name}。"
            game = self._find_game()
            if game is not None and game_windows(game.pid):
                return "fresh", ""
            time.sleep(1)
        return "failed", "等待 Silver Palace 游戏窗口超时。"

    def run(self, task_id):
        from nte_session import require_child_session

        if require_child_session() != self.session:
            raise RuntimeError("分身会话已变化。")
        if task_id == "sp.close":
            from sp_session import close_game

            return close_game(self.session, self._find_game() if self.close_existing else None)
        if self._worker_running():
            raise RuntimeError("项目里的 OK-SPA 正在运行。")
        spec = SP_TASKS[task_id]
        fresh = False
        if task_id == "sp.start":
            state, detail = self._launch_game(self.directory / "00-sp-start", spec.timeout)
            if state in ("failed", "cancelled"):
                return state, detail
            fresh = state == "fresh"
        elif self._find_game() is None:
            return "failed", "分身中的白银之城未启动，请先运行 sp.start。"
        self.count += 1
        prefix = self.directory / f"{self.count:02d}-{task_id.replace('.', '-')}"
        return self.run_worker(spec, prefix, fresh)

    def run_worker(self, spec, prefix, fresh):
        result_path = prefix.with_suffix(".json")
        stop_path = prefix.with_suffix(".stop")
        log_path = prefix.with_suffix(".log")
        override_path = prefix.with_suffix(".override.json")
        override_path.write_text(
            json.dumps(spec.config_overrides or {}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"}
        }
        env.update(
            PYTHONIOENCODING="utf-8",
            PYTHONNOUSERSITE="1",
            PYTHONDONTWRITEBYTECODE="1",
            OK_DISABLE_PYAPPIFY="1",
            SP_FRESH_LAUNCH="1" if fresh else "0",
        )
        if self.game_path:
            env["SILVER_PALACE_GAME_PATH"] = self.game_path
        command = [
            str(OK_SPA_PYTHON),
            "-B",
            str(SP_WORKER),
            spec.card,
            str(result_path),
            str(stop_path),
            "--config-override",
            str(override_path),
        ]
        with log_path.open("wb") as log:
            with subprocess.Popen(
                command,
                cwd=OK_SPA_WORKING,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ) as worker:
                try:
                    code = worker.wait(timeout=spec.timeout)
                except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
                    stop_path.touch()
                    try:
                        worker.wait(timeout=15)
                    except (KeyboardInterrupt, subprocess.TimeoutExpired):
                        worker.kill()
                        worker.wait()
                    if isinstance(error, KeyboardInterrupt):
                        raise
                    return "failed", f"OK-SPA 单项运行超过 {spec.timeout} 秒，详见 {log_path.name}。"
        if code or not result_path.is_file():
            return "failed", f"OK-SPA 未返回有效结果（退出码 {code}），详见 {log_path.name}。"
        result = json.loads(result_path.read_text(encoding="utf-8"))
        status = result.get("status", "failed")
        detail = str(result.get("detail", ""))
        return (status if status in STATUSES else "failed"), detail
