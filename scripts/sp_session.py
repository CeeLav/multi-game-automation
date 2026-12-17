"""Silver Palace (SilverPalaceClient-Win64-Shipping.exe) session helpers."""

from __future__ import annotations

import os
import time

import psutil
import win32con
import win32gui
import win32process

from nte_session import process_session_id


GAME_IMAGE = "SilverPalaceClient-Win64-Shipping.exe"
WINDOW_CLASS = "UnrealWindow"


def game_processes(session):
    matches = []
    for process in psutil.process_iter(["name"]):
        if (process.info["name"] or "").casefold() != GAME_IMAGE.casefold():
            continue
        try:
            if process_session_id(process.pid) == session:
                matches.append(process)
        except OSError:
            if process.is_running():
                raise
    return matches


def game_windows(pid):
    windows = []

    def inspect(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd) or win32gui.GetClassName(hwnd) != WINDOW_CLASS:
            return True
        if win32process.GetWindowThreadProcessId(hwnd)[1] == pid:
            windows.append(hwnd)
        return True

    win32gui.EnumWindows(inspect, None)
    return windows


def find_game_process(session):
    games = game_processes(session)
    if len(games) > 1:
        raise RuntimeError("当前分身中有多个白银之城进程。")
    return next(iter(games), None)


def wait_for_game(session, timeout=150.0, stop_callback=None):
    """Wait until the game process has a visible Unreal window."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop_callback is not None and stop_callback():
            return None
        game = find_game_process(session)
        if game is not None:
            try:
                windows = game_windows(game.pid)
            except OSError:
                windows = []
            if windows:
                return game
        time.sleep(1)
    return None


def close_game(session, game=None):
    """Close the Silver Palace process in the current child session."""
    if game is None:
        game = find_game_process(session)
    if game is None or not game.is_running():
        return "skipped", "分身中没有运行的白银之城进程。"
    if process_session_id(game.pid) != session:
        raise RuntimeError("白银之城进程会话不匹配，取消关闭。")
    try:
        if (game.name() or "").casefold() != GAME_IMAGE.casefold():
            raise RuntimeError("白银之城进程身份已变化，取消关闭。")
    except (psutil.Error, OSError):
        if game.is_running():
            raise
        return "skipped", "分身中的白银之城已退出。"
    windows = game_windows(game.pid)
    try:
        if windows:
            win32gui.PostMessage(windows[0], win32con.WM_CLOSE, 0, 0)
            try:
                game.wait(timeout=15)
            except psutil.TimeoutExpired:
                pass
        if game.is_running():
            game.terminate()
            try:
                game.wait(timeout=20)
            except psutil.TimeoutExpired:
                pass
        if game.is_running():
            game.kill()
            try:
                game.wait(timeout=15)
            except psutil.TimeoutExpired:
                pass
    except psutil.NoSuchProcess:
        pass
    if game.is_running():
        return "failed", f"已请求关闭白银之城，但进程仍在退出中（pid={game.pid}）。"
    return "completed", "已核对当前分身的白银之城进程退出。"


def start_quick_launch_helper(worker, working_dir, game_path="", log_path=None, python=None):
    """Start OK-SPA's launcher handshake in a detached helper process.

    The helper keeps the shared-memory launch token alive for as long as the
    game process runs, matching the upstream quick launcher's behaviour.
    """
    import subprocess
    from pathlib import Path

    script = Path(worker).resolve()
    cwd = Path(working_dir).resolve()
    env = {k: v for k, v in os.environ.items()
           if k not in {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"}}
    env.update(PYTHONIOENCODING="utf-8", PYTHONNOUSERSITE="1", OK_DISABLE_PYAPPIFY="1")
    if game_path:
        env["SILVER_PALACE_GAME_PATH"] = str(game_path)
    python_exe = str(Path(python)) if python else "python.exe"
    log_file = open(log_path, "ab") if log_path else subprocess.DEVNULL
    try:
        proc = subprocess.Popen(
            [python_exe, "-B", str(script)],
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    finally:
        if log_path:
            log_file.close()
    return proc
