"""Universal child-session Flow runner.

Executes multi-game Flow v2 plans (OK-NTE pure-Python git source, OK-AP pure-Python git source,
builtin system nodes) strictly inside the active Windows child session.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

OK_NTE_DIR = PROJECT_ROOT / ".tools" / "OK-NTE"
OK_NTE_PYTHON = OK_NTE_DIR / "venv" / "Scripts" / "python.exe"
OK_NTE_WORKING = OK_NTE_DIR / "working"
NTE_WORKER = SCRIPTS_DIR / "nte_ok_worker.py"

OK_AP_APP_DIR = PROJECT_ROOT / ".tools" / "OK-AP" / "ok-ap" / "data" / "apps" / "ok-ap"
OK_AP_PYTHON = OK_AP_APP_DIR / "python" / "python.exe"
OK_AP_WORKING = OK_AP_APP_DIR / "working"
AP_WORKER = SCRIPTS_DIR / "ap_ok_worker.py"

OK_SPA_PYTHON = PROJECT_ROOT / ".tools" / "OK-SPA" / "venv" / "Scripts" / "python.exe"
OK_SPA_WORKING = PROJECT_ROOT / ".tools" / "OK-SPA" / "working"
SP_WORKER = SCRIPTS_DIR / "sp_ok_worker.py"
SP_LAUNCHER = SCRIPTS_DIR / "sp_quick_launch.py"

STATUSES = {"completed", "skipped", "failed", "unconfirmed", "cancelled"}
INCOMPLETE = {"failed", "unconfirmed", "cancelled"}


def emit(event_type: str, **payload: Any) -> None:
    print(json.dumps({"event": event_type, **payload}, ensure_ascii=False), flush=True)


def check_stop(stop_flag: Path) -> bool:
    return stop_flag.is_file()


def run_builtin_step(step: dict[str, Any], stop_flag: Path, settings: dict[str, Any], log_path: Path) -> tuple[str, str]:
    task = step["task"]
    cfg = step.get("config_overrides") or {}
    if task == "sys.wait":
        seconds = max(0, int(cfg.get("等待秒数", 10)))
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if check_stop(stop_flag):
                return "cancelled", "等待过程中已请求停止。"
            time.sleep(min(0.5, max(0.05, end - time.monotonic())))
        return "completed", f"已等待 {seconds} 秒。"

    if task == "sys.webhook":
        import urllib.request

        url = (cfg.get("自定义Webhook") or settings.get("dingtalk_webhook") or "").strip()
        if not url:
            return "skipped", "未配置 Webhook 地址，已跳过。"
        msg = str(cfg.get("消息内容") or "自动化流程通知")
        body = json.dumps({"msgtype": "text", "text": {"content": msg}}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp_text = resp.read().decode("utf-8", errors="replace")
        log_path.write_text(resp_text, encoding="utf-8")
        return "completed", "已发送 Webhook 通知。"

    if task == "sys.command":
        cmd = str(cfg.get("命令") or "").strip()
        if not cmd:
            return "skipped", "命令为空，已跳过。"
        cwd = str(cfg.get("工作目录") or PROJECT_ROOT)
        timeout = step.get("timeout_sec") or 600
        with log_path.open("wb") as log:
            proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-Command", cmd],
                cwd=cwd,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + timeout if timeout else None
            while proc.poll() is None:
                if check_stop(stop_flag):
                    proc.kill()
                    proc.wait()
                    return "cancelled", "自定义命令已停止。"
                if deadline and time.monotonic() > deadline:
                    proc.kill()
                    proc.wait()
                    return "failed", f"自定义命令超过 {timeout} 秒超时。"
                time.sleep(0.3)
        if proc.returncode != 0:
            return "failed", f"命令退出码 {proc.returncode}，详见 {log_path.name}。"
        return "completed", "自定义命令执行完成。"

    return "failed", f"未知的系统节点：{task}"


def run_nte_step(
    step: dict[str, Any],
    prefix: Path,
    stop_flag: Path,
    session_id: int,
) -> tuple[str, str]:
    import psutil
    from nte_session import close_game, game_processes

    task = step["task"]
    if task == "nte.close":
        return close_game(session_id)

    may_start = task in ("nte.start", "LauncherTask")
    if not may_start and not game_processes(session_id):
        return "failed", "分身中的异环未启动，请先运行「打开异环」节点。"

    if not OK_NTE_PYTHON.is_file() or not (OK_NTE_WORKING / "main.py").is_file():
        return "failed", f"找不到源码版 OK-NTE：{OK_NTE_WORKING}"

    for proc in psutil.process_iter(["exe"]):
        img = proc.info.get("exe")
        if img and Path(img).parent == OK_NTE_PYTHON.parent:
            return "failed", "项目里的 OK-NTE 正在运行，请等待空闲后再试。"

    output = prefix.with_suffix(".json")
    step_stop = prefix.with_suffix(".stop")
    log_path = prefix.with_suffix(".log")
    override_file = prefix.with_suffix(".override.json")

    overrides = step.get("config_overrides") or {}
    override_file.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding="utf-8")

    env = {
        k: v
        for k, v in os.environ.items()
        if k not in {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"}
    }
    env.update(
        PYTHONIOENCODING="utf-8",
        PYTHONNOUSERSITE="1",
        PYTHONDONTWRITEBYTECODE="1",
        OK_DISABLE_PYAPPIFY="1",
    )

    command = [
        str(OK_NTE_PYTHON),
        "-B",
        str(NTE_WORKER),
        task,
        str(output),
        str(step_stop),
        "--config-override",
        str(override_file),
    ]

    timeout = step.get("timeout_sec")
    with log_path.open("wb") as log:
        proc = subprocess.Popen(
            command,
            cwd=OK_NTE_WORKING,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.monotonic() + timeout if timeout else None
        timed_out = False
        cancelled = False
        while proc.poll() is None:
            if check_stop(stop_flag):
                cancelled = True
                step_stop.touch()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                break
            if deadline and time.monotonic() > deadline:
                timed_out = True
                step_stop.touch()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
                break
            time.sleep(0.3)
        exit_code = proc.returncode

    if cancelled:
        return "cancelled", "已请求停止。"
    if timed_out:
        return "failed", f"OK-NTE 单项运行超过 {timeout} 秒。"
    if exit_code:
        return "failed", f"OK-NTE 退出码 {exit_code}，详见 {log_path.name}。"
    if not output.is_file():
        return "failed", f"OK-NTE 未返回结果，详见 {log_path.name}。"
    res = json.loads(output.read_text(encoding="utf-8"))
    st = res.get("status", "failed")
    dt = str(res.get("detail", ""))
    return (st if st in STATUSES else "failed"), dt


class ApSessionRuntime:
    def __init__(self, ap_exe: Path, session_id: int) -> None:
        self.game_exe = ap_exe.resolve()
        self.session = session_id
        self.game = None
        self.started = None

    def find_game(self):
        import psutil
        from ap_flow_adapter import GAME_IMAGES
        from nte_session import process_session_id

        for proc in psutil.process_iter(["name", "exe"]):
            if (proc.info["name"] or "").casefold() not in GAME_IMAGES:
                continue
            try:
                if process_session_id(proc.pid) != self.session:
                    continue
            except OSError:
                continue
            return proc
        return None

    def run_step(self, step: dict[str, Any], prefix: Path, stop_flag: Path) -> tuple[str, str]:
        import psutil
        import win32con
        import win32gui
        import win32process
        from ap_flow_adapter import game_windows
        from nte_session import process_session_id

        task = step["task"]
        if task == "ap.close":
            game = self.game if (self.game and self.game.is_running()) else self.find_game()
            if game is None or not game.is_running():
                return "skipped", "分身中没有运行的蓝色星原进程。"
            if process_session_id(game.pid) != self.session:
                return "failed", "蓝色星原进程会话不匹配，取消关闭。"
            windows = game_windows(game.pid)
            if windows:
                win32gui.PostMessage(windows[0], win32con.WM_CLOSE, 0, 0)
                try:
                    game.wait(timeout=20)
                except psutil.TimeoutExpired:
                    game.terminate()
                    game.wait(timeout=8)
            else:
                game.terminate()
                game.wait(timeout=8)
            return "completed", "已核对当前分身的蓝色星原进程退出。"

        for proc in psutil.process_iter(["exe"]):
            img = proc.info.get("exe")
            if img and Path(img).parent == OK_AP_PYTHON.parent:
                return "failed", "项目里的 OK-AP 正在运行，请等待空闲后再试。"

        may_start = task == "ap.start"
        game = self.find_game()
        if game is None:
            if not may_start:
                return "failed", "分身中的蓝色星原未启动，请先运行「打开蓝色星原」节点。"
            if not self.game_exe.is_file():
                return "failed", f"找不到蓝色星原客户端：{self.game_exe}"
            from win32com.shell import shell, shellcon

            command = [
                str(self.game_exe),
                "-start=azurpromilia_launcher",
                "-popupwindow",
                "-screen-fullscreen",
                "0",
                "-screen-width",
                "1920",
                "-screen-height",
                "1080",
            ]
            started = shell.ShellExecuteEx(
                fMask=shellcon.SEE_MASK_NOCLOSEPROCESS,
                lpVerb="open",
                lpFile=command[0],
                lpParameters=subprocess.list2cmdline(command[1:]),
                lpDirectory=str(self.game_exe.parent),
                nShow=1,
            )["hProcess"]
            try:
                game = self.started = psutil.Process(win32process.GetProcessId(started))
            finally:
                started.Close()

        self.game = game
        if may_start:
            deadline = time.monotonic() + 150
            while game.is_running() and time.monotonic() < deadline:
                if check_stop(stop_flag):
                    return "cancelled", "已请求停止。"
                if game_windows(game.pid):
                    break
                time.sleep(1)
            else:
                return "failed", "游戏未在当前分身打开可用窗口。"

        target_class = "ApReadyTask" if task == "ap.start" else ("HomeDailyTask" if task == "ap.harvest_only" else task)
        result_path = prefix.with_suffix(".json")
        step_stop = prefix.with_suffix(".stop")
        log_path = prefix.with_suffix(".log")
        override_file = prefix.with_suffix(".override.json")
        overrides = step.get("config_overrides") or {}
        override_file.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding="utf-8")

        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"}
        }
        env.update(PYTHONIOENCODING="utf-8", PYTHONNOUSERSITE="1", OK_DISABLE_PYAPPIFY="1")

        cmd = [
            str(OK_AP_PYTHON),
            "-B",
            str(AP_WORKER),
            target_class,
            str(self.game_exe),
            str(game.pid),
            str(result_path),
            str(step_stop),
            "--config-override",
            str(override_file),
        ]
        if task == "ap.harvest_only":
            cmd.append("--call-claim")

        timeout = step.get("timeout_sec")
        with log_path.open("wb") as log:
            proc = subprocess.Popen(
                cmd,
                cwd=OK_AP_WORKING,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + timeout if timeout else None
            timed_out = False
            cancelled = False
            result_seen_at = None
            while proc.poll() is None:
                if check_stop(stop_flag):
                    cancelled = True
                    step_stop.touch()
                    try:
                        proc.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
                if deadline and time.monotonic() > deadline:
                    timed_out = True
                    step_stop.touch()
                    try:
                        proc.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
                if result_path.is_file():
                    if result_seen_at is None:
                        result_seen_at = time.monotonic()
                    elif time.monotonic() - result_seen_at >= 10:
                        # The task already wrote its final result.  Some
                        # OCR/runtime helper threads can keep a Python worker
                        # alive during interpreter shutdown; do not let that
                        # turn a finished task into a timeout.
                        proc.kill()
                        proc.wait()
                        break
                else:
                    result_seen_at = None
                time.sleep(0.3)
            code = proc.returncode

        if cancelled:
            return "cancelled", "已请求停止。"
        if timed_out:
            return "failed", f"OK-AP 单项运行超过 {timeout} 秒，详见 {log_path.name}。"
        if code or not result_path.is_file():
            return "failed", f"OK-AP 未返回有效结果（退出码 {code}），详见 {log_path.name}。"
        res = json.loads(result_path.read_text(encoding="utf-8"))
        st = res.get("status", "failed")
        dt = str(res.get("detail", ""))
        return (st if st in STATUSES else "failed"), dt


class SpSessionRuntime:
    """Run OK-SPA task units in the current child session."""

    def __init__(self, session_id: int, settings: dict[str, Any]) -> None:
        self.session = session_id
        self.settings = settings
        self.launch_helper = None

    @staticmethod
    def _worker_running() -> bool:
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

    def find_game(self):
        from sp_session import find_game_process

        return find_game_process(self.session)

    def launch_game(self, prefix: Path, stop_flag: Path, timeout: int | None) -> tuple[str, str]:
        from sp_session import find_game_process, game_windows, start_quick_launch_helper

        game = find_game_process(self.session)
        if game is not None:
            return "running", ""
        if not OK_SPA_PYTHON.is_file() or not (OK_SPA_WORKING / "main.py").is_file():
            return "failed", f"找不到源码版 OK-SPA：{OK_SPA_WORKING}"
        log_path = prefix.with_suffix(".launch.log")
        self.launch_helper = start_quick_launch_helper(
            SP_LAUNCHER,
            OK_SPA_WORKING,
            str(self.settings.get("sp_game_path") or "").strip(),
            log_path,
            str(OK_SPA_PYTHON),
        )
        deadline = time.monotonic() + (min(timeout, 180) if timeout else 180)
        while time.monotonic() < deadline:
            if check_stop(stop_flag):
                return "cancelled", "已请求停止。"
            helper = self.launch_helper
            if helper.poll() is not None:
                game = find_game_process(self.session)
                if game is not None and game_windows(game.pid):
                    return "fresh", ""
                return "failed", f"Silver Palace 快速启动失败，详见 {log_path.name}。"
            game = find_game_process(self.session)
            if game is not None and game_windows(game.pid):
                return "fresh", ""
            time.sleep(1)
        return "failed", "等待 Silver Palace 游戏窗口超时。"

    def run_step(self, step: dict[str, Any], prefix: Path, stop_flag: Path) -> tuple[str, str]:
        from sp_session import close_game

        task = step["task"]
        if task == "sp.close":
            try:
                game = self.find_game()
            except RuntimeError as exc:
                return "failed", str(exc)
            return close_game(self.session, game)
        if not OK_SPA_PYTHON.is_file() or not (OK_SPA_WORKING / "main.py").is_file():
            return "failed", f"找不到源码版 OK-SPA：{OK_SPA_WORKING}"
        if self._worker_running():
            return "failed", "项目里的 OK-SPA 正在运行，请等待空闲后再试。"
        fresh = False
        if task == "sp.start":
            state, detail = self.launch_game(prefix, stop_flag, step.get("timeout_sec"))
            if state in ("failed", "cancelled"):
                return state, detail
            fresh = state == "fresh"
        elif self.find_game() is None:
            return "failed", "分身中的白银之城未启动，请先运行「打开白银之城」。"
        return self._run_worker(task, step, prefix, stop_flag, fresh)

    def _run_worker(
        self,
        task: str,
        step: dict[str, Any],
        prefix: Path,
        stop_flag: Path,
        fresh: bool = False,
    ) -> tuple[str, str]:
        result_path = prefix.with_suffix(".json")
        step_stop = prefix.with_suffix(".stop")
        log_path = prefix.with_suffix(".log")
        override_file = prefix.with_suffix(".override.json")
        overrides = step.get("config_overrides") or {}
        override_file.write_text(json.dumps(overrides, ensure_ascii=False, indent=2), encoding="utf-8")

        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"}
        }
        env.update(
            PYTHONIOENCODING="utf-8",
            PYTHONNOUSERSITE="1",
            PYTHONDONTWRITEBYTECODE="1",
            OK_DISABLE_PYAPPIFY="1",
            SP_FRESH_LAUNCH="1" if fresh else "0",
        )
        game_path = str(self.settings.get("sp_game_path") or "").strip()
        if game_path:
            env["SILVER_PALACE_GAME_PATH"] = game_path
        else:
            env.pop("SILVER_PALACE_GAME_PATH", None)

        command = [
            str(OK_SPA_PYTHON),
            "-B",
            str(SP_WORKER),
            task,
            str(result_path),
            str(step_stop),
            "--config-override",
            str(override_file),
        ]
        timeout = step.get("timeout_sec")
        with log_path.open("wb") as log:
            proc = subprocess.Popen(
                command,
                cwd=OK_SPA_WORKING,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            deadline = time.monotonic() + timeout if timeout else None
            timed_out = False
            cancelled = False
            while proc.poll() is None:
                if check_stop(stop_flag):
                    cancelled = True
                    step_stop.touch()
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
                if deadline and time.monotonic() > deadline:
                    timed_out = True
                    step_stop.touch()
                    try:
                        proc.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    break
                time.sleep(0.3)
            code = proc.returncode

        if cancelled:
            return "cancelled", "已请求停止。"
        if timed_out:
            return "failed", f"OK-SPA 单项运行超过 {timeout} 秒，详见 {log_path.name}。"
        if code or not result_path.is_file():
            return "failed", f"OK-SPA 未返回有效结果（退出码 {code}），详见 {log_path.name}。"
        result = json.loads(result_path.read_text(encoding="utf-8"))
        status = result.get("status", "failed")
        detail = str(result.get("detail", ""))
        return (status if status in STATUSES else "failed"), detail


def main() -> int:
    plan_file = Path(sys.argv[1]).resolve()
    plan = json.loads(plan_file.read_text(encoding="utf-8-sig"))
    run_dir = Path(plan["run_dir"]).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    stop_flag = run_dir / "run.stop"
    summary_file = run_dir / "flow.json"
    settings = plan.get("settings") or {}

    steps = plan.get("steps") or []
    cleanup = plan.get("finally") or []
    all_enabled = [s for s in (steps + cleanup) if s.get("enabled", True)]
    needs_game_session = any(s.get("tool") in ("ok-nte", "ok-ap", "ok-spa") for s in all_enabled)

    session_id = 0
    if needs_game_session:
        from nte_session import require_child_session

        session_id = require_child_session()

    ap_runtime = ApSessionRuntime(
        Path(settings.get("ap_exe_path") or r"D:\AzurPromilia\AzurPromilia_Game\AzurPromilia.exe"),
        session_id,
    )
    sp_runtime = SpSessionRuntime(session_id, settings)

    outcomes: list[dict[str, Any]] = []
    halted = False
    step_counter = 0

    def persist() -> None:
        tmp = summary_file.with_suffix(".tmp")
        tmp.write_text(
            json.dumps({"name": plan.get("name", ""), "steps": outcomes}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp.replace(summary_file)

    def exec_one(step: dict[str, Any], phase: str, blocked: bool = False) -> str:
        nonlocal step_counter
        step_counter += 1
        title = step.get("title") or step.get("task")
        tool = step.get("tool")
        task = step.get("task")
        safe_slug = "".join(c if c.isalnum() or c in "-_" else "-" for c in f"{tool}-{task}")
        prefix = run_dir / f"{step_counter:02d}-{safe_slug}"

        record = {
            "index": step_counter,
            "id": step.get("id"),
            "tool": tool,
            "task": task,
            "title": title,
            "phase": phase,
            "status": "running",
            "detail": "",
            "attempts": 0,
            "log_file": prefix.with_suffix(".log").name,
            "started_at": time.strftime("%H:%M:%S"),
            "finished_at": None,
        }
        outcomes.append(record)

        if not step.get("enabled", True):
            record["status"] = "skipped"
            record["detail"] = "节点已禁用。"
            record["finished_at"] = time.strftime("%H:%M:%S")
            persist()
            emit("step_done", record=record)
            return "skipped"

        if blocked or (phase != "finally" and check_stop(stop_flag)):
            record["status"] = "cancelled" if check_stop(stop_flag) else "skipped"
            record["detail"] = "已请求停止。" if check_stop(stop_flag) else "前置节点中止了流程。"
            record["finished_at"] = time.strftime("%H:%M:%S")
            persist()
            emit("step_done", record=record)
            return record["status"]

        max_retries = max(0, int(step.get("retry", 0)))
        status, detail = "failed", ""
        for attempt in range(1, max_retries + 2):
            record["attempts"] = attempt
            record["status"] = "running"
            record["detail"] = f"第 {attempt} 次执行中..." if max_retries > 0 else "执行中..."
            persist()
            emit("step_start", record=record)
            try:
                if tool == "builtin":
                    status, detail = run_builtin_step(step, stop_flag, settings, prefix.with_suffix(".log"))
                elif tool == "ok-nte":
                    status, detail = run_nte_step(step, prefix, stop_flag, session_id)
                elif tool == "ok-ap":
                    status, detail = ap_runtime.run_step(step, prefix, stop_flag)
                elif tool == "ok-spa":
                    status, detail = sp_runtime.run_step(step, prefix, stop_flag)
                else:
                    status, detail = "failed", f"不支持的工具类型：{tool}"
            except Exception as exc:
                status, detail = "failed", str(exc) or type(exc).__name__

            if status not in INCOMPLETE or status == "cancelled" or attempt > max_retries:
                break
            emit("step_retry", record=record, detail=f"失败 ({detail})，准备第 {attempt + 1} 次重试...")
            time.sleep(2)

        record["status"] = status
        record["detail"] = detail
        record["finished_at"] = time.strftime("%H:%M:%S")
        persist()
        emit("step_done", record=record)
        return status

    try:
        for s in steps:
            st = exec_one(s, "steps", halted)
            if st == "cancelled" or (st in INCOMPLETE and s.get("on_error") == "stop"):
                halted = True
    finally:
        for s in cleanup:
            exec_one(s, "finally", blocked=False)

    final_status = "completed"
    if any(r["status"] == "cancelled" for r in outcomes):
        final_status = "cancelled"
    elif any(r["status"] in INCOMPLETE for r in outcomes):
        final_status = "failed"
    emit("flow_done", status=final_status, steps=outcomes)
    return 0 if final_status == "completed" else (130 if final_status == "cancelled" else 1)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    sys.exit(main())
