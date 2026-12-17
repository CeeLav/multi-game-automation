"""Adapter for OK-NTE's headless, named task entry points."""

import ctypes
import json
import os
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import uuid4


SCRIPTS = Path(__file__).resolve().parent
PROJECT = SCRIPTS.parent
OK_NTE = PROJECT / ".tools" / "OK-NTE" / "ok-nte.exe"
RUNS = PROJECT / ".tools" / "flow-runs"
STATUSES = {"completed", "skipped", "failed", "unconfirmed", "cancelled"}


@dataclass(frozen=True)
class TaskSpec:
    title: str
    card: str = ""
    timeout: int | None = 900
    may_start_game: bool = False
    config_overrides: dict | None = None


TASKS = {
    "nte.start": TaskSpec("启动游戏", "NteStartStep", may_start_game=True),
    "nte.stamina": TaskSpec("刷甲硬币体力本", "NteStaminaStep", timeout=3600),
    "nte.coffee": TaskSpec("领取一咖舍收益", "NteCoffeeStep"),
    "nte.elyms_gift": TaskSpec("领取曳尔沐礼物", "NteElymsGiftStep", timeout=2100),
    "nte.activity": TaskSpec("领取活跃度", "NteActivityStep"),
    "nte.battle_pass": TaskSpec("领取环期赏令", "NteBattlePassStep"),
    "nte.furniture": TaskSpec("领取棉棉家具", "NteFurnitureStep"),
    "nte.fountain": TaskSpec("喷泉签到", "NteFountainStep", timeout=1400),
    "nte.close": TaskSpec("关闭游戏"),
}


def create_run_directory():
    directory = RUNS / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}"
    directory.mkdir(parents=True)
    return directory


@contextmanager
def run_lock():
    import msvcrt

    RUNS.mkdir(parents=True, exist_ok=True)
    with (RUNS / "nte.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise RuntimeError("已有 Flow 或任务正在运行。") from error
        yield


def require_ok_idle():
    import psutil

    for process in psutil.process_iter(["name", "exe"]):
        name = process.info["name"]
        if not name or name.casefold() != OK_NTE.name.casefold():
            continue
        image = process.info["exe"]
        if not image or Path(image) == OK_NTE:
            raise RuntimeError("项目里的 OK-NTE 已在运行。关闭该实例后再执行 Flow。")


def install_task_cards():
    if not OK_NTE.is_file():
        raise FileNotFoundError(f"没有找到 OK-NTE：{OK_NTE}")
    require_ok_idle()
    location = OK_NTE.parent / "ok_tasks"
    location.mkdir(exist_ok=True)
    files = {"ElymsDailyGiftTask.py": (SCRIPTS / "ElymsDailyGiftTask.py").read_bytes()}
    for spec in TASKS.values():
        if spec.card:
            files[f"{spec.card}.py"] = (
                "import sys\n"
                "from pathlib import Path\n\n"
                "scripts = str(Path(__file__).resolve().parents[3] / 'scripts')\n"
                "if scripts not in sys.path:\n"
                "    sys.path.insert(0, scripts)\n"
                f"from nte_ok_tasks import {spec.card} as _Task\n\n"
                f"class {spec.card}(_Task):\n"
                "    pass\n"
            ).encode("utf-8")
    for name, source in files.items():
        target = location / name
        if target.is_file() and target.read_bytes() == source:
            continue
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(source)
        temporary.replace(target)


class NteExecutor:
    def __init__(self, needs_ok):
        from nte_session import require_child_session

        self.session = require_child_session()
        if needs_ok:
            if not ctypes.windll.shell32.IsUserAnAdmin():
                raise RuntimeError("请使用分身里的管理员终端运行 OK-NTE Flow。")
            install_task_cards()
        self.directory = create_run_directory()
        self.count = 0

    def run(self, task_id):
        from nte_session import close_game, game_processes

        spec = TASKS[task_id]
        if task_id == "nte.close":
            return close_game(self.session)
        if not spec.may_start_game and not game_processes(self.session):
            return "failed", "分身中的异环未启动，请先运行 nte.start。"
        require_ok_idle()

        self.count += 1
        path = self.directory / f"{self.count:02d}-{task_id.removeprefix('nte.')}"
        return self.run_card(spec, path)

    @staticmethod
    def run_card(spec, path):
        output = path.with_suffix(".json")
        stop_file = path.with_suffix(".stop")
        environment = os.environ.copy()
        environment["NTE_FLOW_STEP_RESULT"] = str(output)
        environment["NTE_FLOW_STEP_STOP"] = str(stop_file)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        command = [str(OK_NTE), "--headless", "--task", spec.card]
        if spec.may_start_game:
            command += ["--resize", "1920x1080"]

        with path.with_suffix(".log").open("wb") as log:
            with subprocess.Popen(
                command, cwd=OK_NTE.parent, env=environment, stdout=log,
                stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW,
            ) as worker:
                try:
                    exit_code = worker.wait(timeout=spec.timeout)
                except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
                    try:
                        if worker.poll() is None:
                            stop_file.touch()
                            worker.wait(timeout=15)
                    except (OSError, KeyboardInterrupt, subprocess.TimeoutExpired):
                        if worker.poll() is None:
                            worker.kill()
                            worker.wait()
                    if isinstance(error, KeyboardInterrupt):
                        raise
                    return "failed", f"OK-NTE 单项运行超过 {spec.timeout} 秒。"

        if exit_code:
            return "failed", f"OK-NTE 退出码为 {exit_code}，详见 {path.name}.log。"
        if not output.is_file():
            return "failed", f"OK-NTE 未返回任务结果，详见 {path.name}.log。"
        result = json.loads(output.read_text(encoding="utf-8"))
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("status"), str)
            or result["status"] not in STATUSES
            or not isinstance(result.get("detail"), str)
        ):
            raise ValueError(f"OK-NTE 任务结果无效，详见 {output.name}。")
        return result["status"], result["detail"]
