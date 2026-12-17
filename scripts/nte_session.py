"""Windows session and game-window checks for NTE tasks."""

import ctypes
import os

import psutil
import win32con
import win32gui
import win32process


GAME_IMAGE = "htgame.exe"


def process_session_id(pid):
    session = ctypes.c_ulong()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(session)):
        raise ctypes.WinError()
    return session.value


def require_child_session():
    session = process_session_id(os.getpid())
    wts = ctypes.windll.wtsapi32

    def query(info_class):
        address = ctypes.c_void_p()
        size = ctypes.c_ulong()
        if not wts.WTSQuerySessionInformationW(
            None, session, info_class, ctypes.byref(address), ctypes.byref(size)
        ):
            raise ctypes.WinError()
        try:
            return ctypes.string_at(address, size.value)
        finally:
            wts.WTSFreeMemory(address)

    if session == 0:
        raise RuntimeError("请在本机 Windows 分身会话里执行。")
    client = query(10).decode("utf-16-le").rstrip("\0")
    remote = bool(int.from_bytes(query(29), "little"))
    computer = os.environ.get("COMPUTERNAME")
    if not remote or not computer or client.casefold() != computer.casefold():
        raise RuntimeError("请在本机 Windows 分身会话里执行。")
    return session


def game_processes(session):
    matches = []
    for process in psutil.process_iter(["name"]):
        if (process.info["name"] or "").casefold() != GAME_IMAGE:
            continue
        try:
            if process_session_id(process.pid) == session:
                matches.append(process)
        except OSError:
            if process.is_running():
                raise
    return matches


def process_for_game_window(hwnd, session):
    if not hwnd or not win32gui.IsWindow(hwnd):
        raise RuntimeError("没有找到异环游戏窗口。")
    _, pid = win32process.GetWindowThreadProcessId(hwnd)
    if process_session_id(pid) != session:
        raise RuntimeError("异环窗口不在当前分身会话。")
    process = psutil.Process(pid)
    if process.name().casefold() != GAME_IMAGE:
        raise RuntimeError("捕获画面尚未切换为异环。")
    return process


def close_game(session):
    games = {process.pid: process for process in game_processes(session)}
    if not games:
        return "skipped", "分身中没有运行的异环游戏。"

    windows = {}

    def find_window(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == "UnrealWindow":
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in games:
                windows[hwnd] = pid
        return True

    win32gui.EnumWindows(find_window, None)
    if len(windows) != 1:
        raise RuntimeError("无法唯一确认要关闭的分身游戏窗口。")

    hwnd, pid = next(iter(windows.items()))
    game = games[pid]
    if not game.is_running():
        return "skipped", "分身内的游戏已退出。"
    if process_for_game_window(hwnd, session) != game:
        raise RuntimeError("游戏窗口已变化，请重新运行关闭任务。")

    win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
    try:
        game.wait(timeout=20)
    except psutil.TimeoutExpired:
        if game.is_running():
            try:
                game.kill()
            except psutil.NoSuchProcess:
                pass
            game.wait(timeout=8)
    return "completed", "已核对分身内的游戏进程退出。"
