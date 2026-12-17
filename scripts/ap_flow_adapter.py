"""Run the installed OK-AP task units in the current Windows child session."""

import ctypes
import json
import os
from pathlib import Path
import subprocess
import time

from nte_flow_adapter import PROJECT, STATUSES, TaskSpec, create_run_directory


APP = PROJECT / ".tools" / "OK-AP" / "ok-ap" / "data" / "apps" / "ok-ap"
PYTHON = APP / "python" / "python.exe"
WORKING = APP / "working"
WORKER = Path(__file__).with_name("ap_ok_worker.py")
DEFAULT_GAME = Path("D:/AzurPromilia/AzurPromilia_Game/AzurPromilia.exe")
GAME_IMAGES = {"azurpromilia.exe", "azurpromiliajp.exe"}

AP_TASKS = {
    "ap.start": TaskSpec("启动蓝色星原", "ApReadyTask", timeout=420, may_start_game=True),
    "ap.stamina": TaskSpec("刷体力", "CommissionDailyTask", timeout=3600),
    "ap.seeds": TaskSpec("家园购买种子", "SeedShopTask"),
    "ap.harvest": TaskSpec("领取家园产出", "HomeDailyTask"),
    "ap.orders": TaskSpec("安排家园订单和生产", "HomeOrderTask", timeout=600),
    "ap.production": TaskSpec("安排磨坊生产", "HomeMillTask"),
    "ap.production_loop": TaskSpec("循环磨坊生产", "HomeMillTask", timeout=None),
    "ap.rewards": TaskSpec("领取每日奖励", "ClaimDailyTask"),
    "ap.close": TaskSpec("关闭蓝色星原"),
}


def game_windows(pid):
    import win32gui
    import win32process

    windows = []

    def inspect(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == "UnityWndClass"
                and win32process.GetWindowThreadProcessId(hwnd)[1] == pid):
            windows.append(hwnd)
        return True

    win32gui.EnumWindows(inspect, None)
    return windows


class ApExecutor:
    def __init__(self, game_exe, directory=None, close_existing=False):
        from nte_session import require_child_session

        self.session = require_child_session()
        self.game_exe = game_exe.resolve()
        if self.game_exe.name.casefold() not in GAME_IMAGES or not self.game_exe.is_file():
            raise RuntimeError(f"找不到受支持的蓝色星原客户端：{self.game_exe}")
        if not close_existing and not ctypes.windll.shell32.IsUserAnAdmin():
            raise RuntimeError("请在分身的管理员终端运行蓝色星原 Flow。")
        if not close_existing and not (PYTHON.is_file() and (WORKING / "main.py").is_file()):
            raise RuntimeError(f"找不到项目里的 OK-AP：{APP}")
        self.directory = directory or create_run_directory()
        self.close_existing = close_existing
        self.game = None
        self.started = None
        self.count = 0

    def find_game(self):
        import psutil
        from nte_session import process_session_id

        matches = []
        for process in psutil.process_iter(["name", "exe"]):
            if (process.info["name"] or "").casefold() not in GAME_IMAGES:
                continue
            try:
                if process_session_id(process.pid) != self.session:
                    continue
            except OSError:
                if process.is_running():
                    raise
                continue
            image = process.info["exe"]
            if not image or Path(image) != self.game_exe:
                raise RuntimeError("当前分身中运行的是另一个蓝色星原客户端，请核对 --ap-exe。")
            matches.append(process)
        if len(matches) > 1:
            raise RuntimeError("当前分身中有多个匹配的蓝色星原进程。")
        return next(iter(matches), None)

    def run(self, task_id):
        import psutil
        from nte_session import require_child_session

        if require_child_session() != self.session:
            raise RuntimeError("分身会话已变化。")
        if task_id == "ap.close":
            return self.close_game()
        for process in psutil.process_iter(["exe"]):
            image = process.info["exe"]
            if image and Path(image).parent == PYTHON.parent:
                raise RuntimeError("项目里的 OK-AP 已在运行。")
        spec = AP_TASKS[task_id]
        game = self.find_game()
        if game is None:
            if not spec.may_start_game:
                return "failed", "分身中的蓝色星原未启动，请先运行 ap.start。"
            # Match the installed OK-AP's child-session launcher arguments.
            command = [str(self.game_exe), "-start=azurpromilia_launcher", "-popupwindow",
                       "-screen-fullscreen", "0", "-screen-width", "1920", "-screen-height", "1080"]
            from win32com.shell import shell, shellcon
            import win32process

            started = shell.ShellExecuteEx(
                fMask=shellcon.SEE_MASK_NOCLOSEPROCESS, lpVerb="open", lpFile=command[0],
                lpParameters=subprocess.list2cmdline(command[1:]),
                lpDirectory=str(self.game_exe.parent), nShow=1,
            )["hProcess"]
            try:
                game = self.started = psutil.Process(win32process.GetProcessId(started))
            finally:
                started.Close()
        self.game = game
        if spec.may_start_game:
            deadline = time.monotonic() + 150
            while game.is_running() and time.monotonic() < deadline:
                if game_windows(game.pid):
                    break
                time.sleep(1)
            else:
                return "failed", "游戏没有在当前分身中打开可用窗口。"
        self.count += 1
        prefix = self.directory / f"{self.count:02d}-{task_id.replace('.', '-')}"
        return self.run_worker(
            spec, prefix, game.pid,
            loop_mill=task_id == "ap.production_loop",
            claim_only=task_id == "ap.harvest",
        )

    def run_worker(self, spec, prefix, game_pid, *, loop_mill=False, claim_only=False):
        result_path = prefix.with_suffix(".json")
        stop_path = prefix.with_suffix(".stop")
        env = {key: value for key, value in os.environ.items()
               if key not in {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"}}
        env.update(PYTHONIOENCODING="utf-8", PYTHONNOUSERSITE="1", OK_DISABLE_PYAPPIFY="1")
        command = [str(PYTHON), "-B", str(WORKER), spec.card, str(self.game_exe),
                   str(game_pid), str(result_path), str(stop_path)]
        if spec.card == "HomeMillTask":
            command.append("--loop-mill" if loop_mill else "--single-mill")
        if claim_only:
            command.append("--call-claim")
        log_path = prefix.with_suffix(".log")
        with log_path.open("wb") as log:
            with subprocess.Popen(command, cwd=WORKING, env=env, stdout=log, stderr=subprocess.STDOUT,
                                  creationflags=subprocess.CREATE_NO_WINDOW) as worker:
                try:
                    code = worker.wait(timeout=spec.timeout)
                except (KeyboardInterrupt, subprocess.TimeoutExpired) as error:
                    stop_path.touch()
                    try:
                        worker.wait(timeout=12)
                    except (KeyboardInterrupt, subprocess.TimeoutExpired):
                        worker.kill()
                        worker.wait()
                    if isinstance(error, KeyboardInterrupt):
                        raise
                    return "failed", f"单项等待超过 {spec.timeout} 秒，详见 {log_path.name}。"
        if code or not result_path.is_file():
            return "failed", f"OK-AP 未返回有效结果（退出码 {code}），详见 {log_path.name}。"
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if result.get("status") not in STATUSES or not isinstance(result.get("detail"), str):
            raise ValueError(f"OK-AP 任务结果无效，详见 {result_path.name}。")
        return result["status"], result["detail"]

    def close_game(self):
        import psutil
        import win32con
        import win32gui
        import win32process
        from nte_session import process_session_id

        game = self.game if not self.close_existing else self.find_game()
        if game is None or not game.is_running():
            return "skipped", "本流程没有需要关闭的蓝色星原进程。"
        if process_session_id(game.pid) != self.session or Path(game.exe()) != self.game_exe:
            raise RuntimeError("游戏进程身份已变化，取消关闭。")
        windows = game_windows(game.pid)
        if len(windows) == 1 and win32process.GetWindowThreadProcessId(windows[0])[1] == game.pid:
            win32gui.PostMessage(windows[0], win32con.WM_CLOSE, 0, 0)
            try:
                game.wait(timeout=20)
            except psutil.TimeoutExpired:
                game.terminate()
                game.wait(timeout=8)
        elif not windows and game == self.started:
            game.terminate()
            game.wait(timeout=8)
        else:
            raise RuntimeError("无法唯一确认分身中的蓝色星原窗口。")
        return "completed", "已核对当前分身的蓝色星原进程退出。"
