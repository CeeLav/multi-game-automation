"""Child-session resident agent: screen capture streaming, Win32 input injection, and in-session Flow execution.

Runs strictly INSIDE the Windows Child Session (Session N), listening on 127.0.0.1:18766.
Main backend proxies preview frames, input events, and Flow jobs to this agent.
"""

from __future__ import annotations

import asyncio
import ctypes
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
BACKEND_DIR = PROJECT_ROOT / "backend"
AGENT_LOG = PROJECT_ROOT / ".tools" / "platform" / "twin" / "agent.log"
AGENT_LOG.parent.mkdir(parents=True, exist_ok=True)

# Under pythonw.exe stdout/stderr are None; redirect to log file so uvicorn never crashes on isatty()
if sys.stdout is None or sys.stderr is None:
    _log_fh = AGENT_LOG.open("a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_fh
    if sys.stderr is None:
        sys.stderr = _log_fh

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import psutil  # noqa: E402
import uvicorn  # noqa: E402
import win32api  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402
import win32ui  # noqa: E402
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import Response  # noqa: E402
from PIL import Image  # noqa: E402

from nte_session import process_session_id  # noqa: E402

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

AGENT_PORT = int(os.environ.get("MGA_AGENT_PORT", "18766"))
MY_SESSION_ID = process_session_id(os.getpid())

QUALITY_PROFILES: dict[str, tuple[int, float, int]] = {
    "eco": (960, 3.0, 55),
    "balanced": (1280, 8.0, 70),
    "hd": (1920, 12.0, 80),
}

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


_SendInput = ctypes.windll.user32.SendInput
_SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
_SendInput.restype = wintypes.UINT


VK_MAP: dict[str, int] = {
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "ENTER": 0x0D,
    "RETURN": 0x0D,
    "TAB": 0x09,
    "SPACE": 0x20,
    "BACKSPACE": 0x08,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "INSERT": 0x2D,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "ARROWUP": 0x26,
    "DOWN": 0x28,
    "ARROWDOWN": 0x28,
    "LEFT": 0x25,
    "ARROWLEFT": 0x25,
    "RIGHT": 0x27,
    "ARROWRIGHT": 0x27,
    "SHIFT": 0x10,
    "CTRL": 0x11,
    "CONTROL": 0x11,
    "ALT": 0x12,
    "WIN": 0x5B,
    "META": 0x5B,
    "CAPSLOCK": 0x14,
}
for _i in range(1, 13):
    VK_MAP[f"F{_i}"] = 0x6F + _i
for _c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789":
    VK_MAP[_c] = ord(_c)


def _screen_size() -> tuple[int, int]:
    w = win32api.GetSystemMetrics(win32con.SM_CXSCREEN)
    h = win32api.GetSystemMetrics(win32con.SM_CYSCREEN)
    return max(1, w), max(1, h)


def capture_screen_jpeg(max_width: int = 1280, quality: int = 70) -> tuple[bytes, int, int]:
    w, h = _screen_size()
    hwnd_desk = win32gui.GetDesktopWindow()
    hdc_src = win32gui.GetWindowDC(hwnd_desk)
    src_dc = win32ui.CreateDCFromHandle(hdc_src)
    mem_dc = src_dc.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    try:
        bmp.CreateCompatibleBitmap(src_dc, w, h)
        mem_dc.SelectObject(bmp)
        mem_dc.BitBlt((0, 0), (w, h), src_dc, (0, 0), win32con.SRCCOPY)
        bmp_info = bmp.GetInfo()
        bmp_bits = bmp.GetBitmapBits(True)
        img = Image.frombuffer(
            "RGB",
            (bmp_info["bmWidth"], bmp_info["bmHeight"]),
            bmp_bits,
            "raw",
            "BGRX",
            0,
            1,
        )
    finally:
        try:
            win32gui.DeleteObject(bmp.GetHandle())
        except Exception:
            pass
        try:
            mem_dc.DeleteDC()
        except Exception:
            pass
        try:
            src_dc.DeleteDC()
        except Exception:
            pass
        try:
            win32gui.ReleaseDC(hwnd_desk, hdc_src)
        except Exception:
            pass

    if max_width > 0 and w > max_width:
        nh = max(1, int(h * (max_width / w)))
        img = img.resize((max_width, nh), Image.Resampling.BILINEAR)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue(), w, h


def _send_mouse(flags: int, nx: float | None = None, ny: float | None = None, mouse_data: int = 0) -> None:
    dx, dy = 0, 0
    if nx is not None and ny is not None:
        cx = max(0.0, min(1.0, float(nx)))
        cy = max(0.0, min(1.0, float(ny)))
        dx = int(cx * 65535)
        dy = int(cy * 65535)
        flags |= MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE
    inp = INPUT(type=INPUT_MOUSE)
    inp.union.mi = MOUSEINPUT(dx=dx, dy=dy, mouseData=mouse_data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=None)
    _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _send_vk(vk: int, down: bool) -> None:
    flags = 0 if down else KEYEVENTF_KEYUP
    if vk in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B, 0x5C):
        flags |= KEYEVENTF_EXTENDEDKEY
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.union.ki = KEYBDINPUT(wVk=vk, wScan=0, dwFlags=flags, time=0, dwExtraInfo=None)
    _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def _send_unicode_text(text: str) -> None:
    for ch in text:
        code = ord(ch)
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            inp = INPUT(type=INPUT_KEYBOARD)
            inp.union.ki = KEYBDINPUT(wVk=0, wScan=code, dwFlags=flags, time=0, dwExtraInfo=None)
            _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))


def handle_input_event(ev: dict[str, Any]) -> None:
    kind = str(ev.get("type", "")).lower()
    x = ev.get("x")
    y = ev.get("y")
    btn = str(ev.get("button", "left")).lower()
    down_flag = MOUSEEVENTF_LEFTDOWN if btn == "left" else (MOUSEEVENTF_RIGHTDOWN if btn == "right" else MOUSEEVENTF_MIDDLEDOWN)
    up_flag = MOUSEEVENTF_LEFTUP if btn == "left" else (MOUSEEVENTF_RIGHTUP if btn == "right" else MOUSEEVENTF_MIDDLEUP)

    if kind == "move":
        _send_mouse(0, x, y)
    elif kind == "mouse_down":
        _send_mouse(down_flag, x, y)
    elif kind == "mouse_up":
        _send_mouse(up_flag, x, y)
    elif kind == "click":
        _send_mouse(down_flag, x, y)
        time.sleep(0.03)
        _send_mouse(up_flag, x, y)
    elif kind == "dblclick":
        for _ in range(2):
            _send_mouse(down_flag, x, y)
            time.sleep(0.025)
            _send_mouse(up_flag, x, y)
            time.sleep(0.05)
    elif kind == "right_click":
        _send_mouse(MOUSEEVENTF_RIGHTDOWN, x, y)
        time.sleep(0.03)
        _send_mouse(MOUSEEVENTF_RIGHTUP, x, y)
    elif kind == "wheel":
        delta = int(ev.get("delta", -120))
        _send_mouse(MOUSEEVENTF_WHEEL, x, y, mouse_data=delta)
    elif kind == "key_down":
        vk = VK_MAP.get(str(ev.get("key", "")).upper())
        if vk:
            _send_vk(vk, True)
    elif kind == "key_up":
        vk = VK_MAP.get(str(ev.get("key", "")).upper())
        if vk:
            _send_vk(vk, False)
    elif kind == "key_press":
        vk = VK_MAP.get(str(ev.get("key", "")).upper())
        if vk:
            _send_vk(vk, True)
            time.sleep(0.03)
            _send_vk(vk, False)
    elif kind == "hotkey":
        keys = [VK_MAP.get(str(k).upper()) for k in (ev.get("keys") or [])]
        vks = [v for v in keys if v]
        for vk in vks:
            _send_vk(vk, True)
            time.sleep(0.02)
        for vk in reversed(vks):
            _send_vk(vk, False)
            time.sleep(0.02)
    elif kind == "text":
        _send_unicode_text(str(ev.get("text", "")))


def inspect_session_info() -> dict[str, Any]:
    w, h = _screen_size()
    fg_hwnd = win32gui.GetForegroundWindow()
    fg_title = ""
    fg_proc = ""
    if fg_hwnd:
        try:
            fg_title = win32gui.GetWindowText(fg_hwnd)
            _, pid = win32process.GetWindowThreadProcessId(fg_hwnd)
            fg_proc = psutil.Process(pid).name()
        except Exception:
            pass

    known_games = {
        "htgame.exe": "异环",
        "azurpromilia.exe": "蓝色星原",
        "azurpromiliajp.exe": "蓝色星原(JP)",
        "petitplanet.exe": "星布谷地",
        "silverpalaceclient-win64-shipping.exe": "白银之城",
    }
    running_games = []
    for p in psutil.process_iter(["name", "pid"]):
        nm = (p.info.get("name") or "").lower()
        if nm in known_games:
            try:
                if process_session_id(p.pid) == MY_SESSION_ID:
                    running_games.append({"pid": p.pid, "exe": p.info["name"], "name": known_games[nm]})
            except Exception:
                pass

    return {
        "session_id": MY_SESSION_ID,
        "pid": os.getpid(),
        "width": w,
        "height": h,
        "foreground_process": fg_proc,
        "foreground_title": fg_title,
        "running_games": running_games,
        "active_run_id": flow_holder.get("run_id"),
    }


def focus_known_game() -> dict[str, Any]:
    targets = {
        "htgame.exe",
        "azurpromilia.exe",
        "azurpromiliajp.exe",
        "petitplanet.exe",
        "silverpalaceclient-win64-shipping.exe",
    }
    found = []

    def enum_cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return True
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if process_session_id(pid) != MY_SESSION_ID:
                return True
            pname = psutil.Process(pid).name().lower()
            if pname in targets:
                l, t, r, b = win32gui.GetWindowRect(hwnd)
                if (r - l) > 400 and (b - t) > 300:
                    found.append((hwnd, pname, win32gui.GetWindowText(hwnd)))
        except Exception:
            pass
        return True

    win32gui.EnumWindows(enum_cb, None)
    if not found:
        return {"ok": False, "detail": "当前分身中未发现运行中的游戏窗口。"}

    hwnd, pname, title = found[0]
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        _send_vk(0x12, True)
        _send_vk(0x12, False)
        win32gui.SetForegroundWindow(hwnd)
        return {"ok": True, "detail": f"已尝试激活 {pname} ({title})"}
    except Exception as exc:
        return {"ok": False, "detail": f"切换焦点失败: {exc}"}


flow_lock = threading.Lock()
flow_holder: dict[str, Any] = {
    "run_id": None,
    "proc": None,
    "stop_flag": None,
    "events": [],
    "done": True,
    "exit_code": None,
}


def _watch_flow_proc(run_id: str, proc: subprocess.Popen[str]) -> None:
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                ev = {"event": "log", "line": line}
            with flow_lock:
                if flow_holder["run_id"] == run_id:
                    flow_holder["events"].append(ev)
        proc.wait()
    finally:
        with flow_lock:
            if flow_holder["run_id"] == run_id:
                flow_holder["exit_code"] = proc.returncode
                flow_holder["done"] = True
                flow_holder["proc"] = None


app = FastAPI(title="TwinSessionAgent")


@app.get("/health")
def health():
    return inspect_session_info()


@app.get("/screenshot")
def screenshot(width: int = Query(1280, ge=320, le=1920), quality: int = Query(75, ge=20, le=95)):
    data, _, _ = capture_screen_jpeg(max_width=width, quality=quality)
    return Response(content=data, media_type="image/jpeg")


@app.post("/input")
def post_input(ev: dict[str, Any]):
    handle_input_event(ev)
    return {"ok": True}


@app.post("/focus-game")
def post_focus_game():
    return focus_known_game()


@app.post("/flow/start")
def start_flow(payload: dict[str, Any]):
    with flow_lock:
        if flow_holder["proc"] is not None and flow_holder["proc"].poll() is None:
            raise HTTPException(status_code=409, detail="分身内已有 Flow 正在运行。")
        run_id = str(payload["run_id"])
        plan_file = str(payload["plan_file"])
        run_dir = Path(payload["run_dir"])
        stop_flag = run_dir / "run.stop"

        worker_script = BACKEND_DIR / "app" / "services" / "flow_runner_worker.py"
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        py_exe = str(Path(sys.executable).with_name("python.exe"))
        proc = subprocess.Popen(
            [py_exe, "-B", str(worker_script), plan_file],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        flow_holder.update(
            run_id=run_id,
            proc=proc,
            stop_flag=stop_flag,
            events=[],
            done=False,
            exit_code=None,
        )
        threading.Thread(target=_watch_flow_proc, args=(run_id, proc), daemon=True).start()
        return {"ok": True, "run_id": run_id, "pid": proc.pid}


@app.post("/flow/stop")
def stop_flow():
    with flow_lock:
        sf: Path | None = flow_holder.get("stop_flag")
        proc = flow_holder.get("proc")
        if sf is not None:
            try:
                sf.parent.mkdir(parents=True, exist_ok=True)
                sf.touch()
            except Exception:
                pass
        return {"ok": True, "running": proc is not None and proc.poll() is None}


@app.get("/flow/events")
def poll_flow_events(run_id: str, cursor: int = 0):
    with flow_lock:
        if flow_holder["run_id"] != run_id:
            return {"run_id": run_id, "events": [], "next_cursor": cursor, "done": True, "exit_code": None}
        evs = flow_holder["events"][cursor:]
        return {
            "run_id": run_id,
            "events": evs,
            "next_cursor": cursor + len(evs),
            "done": flow_holder["done"],
            "exit_code": flow_holder["exit_code"],
        }


@app.post("/shutdown")
def shutdown_agent():
    def _bye():
        time.sleep(0.3)
        os._exit(0)

    threading.Thread(target=_bye, daemon=True).start()
    return {"ok": True}


@app.websocket("/ws/stream")
async def ws_stream(ws: WebSocket, quality: str = "balanced"):
    await ws.accept()
    max_w, fps, jpg_q = QUALITY_PROFILES.get(quality, QUALITY_PROFILES["balanced"])
    interval = 1.0 / fps
    last_hash = ""
    last_sent = 0.0
    try:
        while True:
            t0 = time.monotonic()
            try:
                msg = await asyncio.wait_for(ws.receive_text(), timeout=0.005)
                cfg = json.loads(msg)
                if "quality" in cfg and cfg["quality"] in QUALITY_PROFILES:
                    max_w, fps, jpg_q = QUALITY_PROFILES[cfg["quality"]]
                    interval = 1.0 / fps
            except asyncio.TimeoutError:
                pass
            except WebSocketDisconnect:
                break
            except Exception:
                pass

            jpeg, orig_w, orig_h = await asyncio.to_thread(capture_screen_jpeg, max_w, jpg_q)
            hval = hashlib.md5(jpeg[::64]).hexdigest()
            now = time.monotonic()
            if hval != last_hash or (now - last_sent) >= 1.2:
                header = struct.pack(">HHI", orig_w, orig_h, 0)
                await ws.send_bytes(header + jpeg)
                last_hash = hval
                last_sent = now

            elapsed = time.monotonic() - t0
            await asyncio.sleep(max(0.02, interval - elapsed))
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


@app.websocket("/ws/input")
async def ws_input(ws: WebSocket):
    await ws.accept()
    try:
        while True:
            text = await ws.receive_text()
            ev = json.loads(text)
            await asyncio.to_thread(handle_input_event, ev)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=AGENT_PORT, log_config=None)
