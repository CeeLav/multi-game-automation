"""Windows Child Session (Desktop Twin) lifecycle controller.

Manages:
- WTS Child Session status detection (active / disconnected / closed)
- Zero-popup Session 1 hidden RDP host (`TwinRdpHost.exe` on a private Windows desktop)
- Child-session `TwinSessionAgent` launch via Task Scheduler `RunEx(TASK_RUN_USE_SESSION_ID)`
- Start / Disconnect / Reconnect / Terminate + DPAPI credential management
"""

from __future__ import annotations

import ctypes
import json
import os
import struct
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

import httpx
import psutil

from app.core.events import event_bus
from app.core.paths import (
    AGENT_PORT,
    BACKEND_DIR,
    PROJECT_ROOT,
    TWIN_HOST_EXE,
    TWIN_STATE_DIR,
    ensure_dirs,
)

# WTS constants
WTS_NO_SESSION = 0xFFFFFFFF
WTS_CLIENT_NAME = 10
WTS_CONNECT_STATE = 8
WTS_IS_REMOTE = 29
WTS_STATE_ACTIVE = 0
WTS_STATE_DISCONNECTED = 4
TASK_RUN_USE_SESSION_ID = 4

DPAPI_ENTROPY = b"MultiGameAutomation/DesktopTwinManager/localhost/v1"


class _WTS_SESSION_INFOW(ctypes.Structure):
    _fields_ = [
        ("SessionId", wintypes.DWORD),
        ("pWinStationName", wintypes.LPWSTR),
        ("State", ctypes.c_int),
    ]


_wts = ctypes.windll.wtsapi32
_kernel32 = ctypes.windll.kernel32


def _wts_query(session_id: int, info_class: int) -> bytes | None:
    buf = ctypes.c_void_p()
    size = wintypes.DWORD()
    if not _wts.WTSQuerySessionInformationW(None, session_id, info_class, ctypes.byref(buf), ctypes.byref(size)):
        return None
    try:
        return ctypes.string_at(buf, size.value) if size.value else b""
    finally:
        _wts.WTSFreeMemory(buf)


def is_child_sessions_enabled() -> bool:
    enabled = wintypes.BOOL()
    if not _wts.WTSIsChildSessionsEnabled(ctypes.byref(enabled)):
        return False
    return bool(enabled.value)


def enable_child_sessions() -> None:
    if not is_child_sessions_enabled():
        _wts.WTSEnableChildSessions(True)


def find_child_session() -> tuple[int | None, str]:
    """Return (session_id, state) where state in {'active', 'disconnected', 'closed'}."""
    cid = wintypes.DWORD()
    if _wts.WTSGetChildSessionId(ctypes.byref(cid)) and cid.value != WTS_NO_SESSION:
        sid = int(cid.value)
        raw = _wts_query(sid, WTS_CONNECT_STATE)
        st = int.from_bytes(raw[:4], "little") if raw and len(raw) >= 4 else -1
        if st == WTS_STATE_DISCONNECTED:
            return sid, "disconnected"
        return sid, "active"

    computer = (os.environ.get("COMPUTERNAME") or "").casefold()
    p_info = ctypes.POINTER(_WTS_SESSION_INFOW)()
    count = wintypes.DWORD()
    if not _wts.WTSEnumerateSessionsW(None, 0, 1, ctypes.byref(p_info), ctypes.byref(count)):
        return None, "closed"
    try:
        candidates: list[tuple[int, int]] = []
        for i in range(count.value):
            item = p_info[i]
            sid = int(item.SessionId)
            if sid == 0 or sid >= 65536:
                continue
            st = int(item.State)
            if st not in (WTS_STATE_ACTIVE, WTS_STATE_DISCONNECTED):
                continue
            remote_raw = _wts_query(sid, WTS_IS_REMOTE)
            is_remote = bool(int.from_bytes(remote_raw[:1], "little")) if remote_raw else False
            client_raw = _wts_query(sid, WTS_CLIENT_NAME)
            client_name = client_raw.decode("utf-16-le", errors="ignore").rstrip("\x00").casefold() if client_raw else ""
            if is_remote and computer and client_name == computer:
                candidates.append((sid, st))
            elif st == WTS_STATE_DISCONNECTED and sid != _kernel32.WTSGetActiveConsoleSessionId():
                user_raw = _wts_query(sid, 5)
                uname = user_raw.decode("utf-16-le", errors="ignore").rstrip("\x00").casefold() if user_raw else ""
                if uname and uname == (os.environ.get("USERNAME") or "").casefold():
                    candidates.append((sid, st))
        if not candidates:
            return None, "closed"
        candidates.sort(key=lambda x: (0 if x[1] == WTS_STATE_ACTIVE else 1, -x[0]))
        sid, st = candidates[0]
        return sid, ("active" if st == WTS_STATE_ACTIVE else "disconnected")
    finally:
        _wts.WTSFreeMemory(p_info)


def active_console_session_id() -> int:
    sid = int(_kernel32.WTSGetActiveConsoleSessionId())
    return sid if sid != 0xFFFFFFFF else 1


def _current_user_sid() -> str:
    import win32api
    import win32security

    tok = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32security.TOKEN_QUERY)
    try:
        sid_obj, _ = win32security.GetTokenInformation(tok, win32security.TokenUser)
        return win32security.ConvertSidToStringSid(sid_obj)
    finally:
        win32api.CloseHandle(tok)


def _current_user_id() -> str:
    domain = os.environ.get("USERDOMAIN") or os.environ.get("COMPUTERNAME") or ""
    user = os.environ.get("USERNAME") or ""
    return f"{domain}\\{user}" if domain else user


def _run_in_session_via_scheduler(
    task_name: str,
    session_id: int,
    exe_path: str,
    arguments: str,
    working_dir: str,
    highest_priv: bool = True,
) -> None:
    """Register a one-shot interactive task and run it strictly inside `session_id` via RunEx."""
    import pythoncom
    import win32com.client

    user_sid = _current_user_sid()
    pythoncom.CoInitialize()
    try:
        svc = win32com.client.Dispatch("Schedule.Service")
        svc.Connect()
        root = svc.GetFolder("\\")

        td = svc.NewTask(0)
        td.RegistrationInfo.Description = f"MultiGameAutomation runner for {task_name}"
        td.Principal.UserId = user_sid
        td.Principal.LogonType = 3  # TASK_LOGON_INTERACTIVE_TOKEN
        td.Principal.RunLevel = 1 if highest_priv else 0
        td.Settings.Enabled = True
        td.Settings.AllowDemandStart = True
        td.Settings.MultipleInstances = 0  # PARALLEL
        td.Settings.DisallowStartIfOnBatteries = False
        td.Settings.StopIfGoingOnBatteries = False
        td.Settings.ExecutionTimeLimit = "PT0S"
        td.Settings.Hidden = True

        action = td.Actions.Create(0)  # TASK_ACTION_EXEC
        action.Path = exe_path
        action.Arguments = arguments
        action.WorkingDirectory = working_dir

        reg_task = root.RegisterTaskDefinition(task_name, td, 6, None, None, 3)
        # Note: Task Scheduler RunEx requires user=None when running as current interactive user
        reg_task.RunEx(None, TASK_RUN_USE_SESSION_ID, int(session_id), "")
    finally:
        pythoncom.CoUninitialize()


def _credential_path() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(local_app) / "MultiGameAutomation" / "DesktopTwinManager" / "credential.dat"


class TwinController:
    def __init__(self) -> None:
        ensure_dirs()
        self._op_lock = threading.Lock()
        self._state_file = TWIN_STATE_DIR / "rdp_host_state.json"
        self._stop_file = TWIN_STATE_DIR / "rdp_host.stop"
        self.agent_base = f"http://127.0.0.1:{AGENT_PORT}"

    def _agent_health(self, timeout: float = 1.2) -> dict[str, Any] | None:
        try:
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                r = client.get(f"{self.agent_base}/health")
                if r.status_code == 200:
                    return r.json()
        except Exception:
            return None
        return None

    def _kill_rdp_hosts(self) -> None:
        try:
            self._stop_file.touch()
        except Exception:
            pass
        time.sleep(0.6)
        for p in psutil.process_iter(["name", "pid"]):
            nm = (p.info.get("name") or "").lower()
            if nm in ("twinrdphost.exe", "privaterdphost.exe"):
                try:
                    p.terminate()
                except Exception:
                    pass
        time.sleep(0.5)
        for p in psutil.process_iter(["name", "pid"]):
            nm = (p.info.get("name") or "").lower()
            if nm in ("twinrdphost.exe", "privaterdphost.exe"):
                try:
                    p.kill()
                except Exception:
                    pass

    def _launch_rdp_host(self) -> None:
        if not TWIN_HOST_EXE.is_file():
            raise RuntimeError(f"未找到 TwinRdpHost.exe：{TWIN_HOST_EXE}")
        enable_child_sessions()
        if self._stop_file.is_file():
            self._stop_file.unlink()
        if self._state_file.is_file():
            self._state_file.unlink()
        console_sid = active_console_session_id()
        args = f'connect --state-file "{self._state_file}" --stop-file "{self._stop_file}"'
        _run_in_session_via_scheduler(
            "MGA_TwinRdpHost",
            console_sid,
            str(TWIN_HOST_EXE),
            args,
            str(TWIN_HOST_EXE.parent),
            highest_priv=False,
        )

    def ensure_agent(self, session_id: int, wait_sec: float = 20.0) -> dict[str, Any]:
        health = self._agent_health()
        if health and int(health.get("session_id", -1)) == session_id:
            return health

        if health:
            try:
                with httpx.Client(timeout=2.0, trust_env=False) as client:
                    client.post(f"{self.agent_base}/shutdown")
                time.sleep(0.5)
            except Exception:
                pass

        pythonw = Path(sys.executable).with_name("pythonw.exe")
        py_exe = str(pythonw if pythonw.is_file() else sys.executable)
        agent_script = str(BACKEND_DIR / "app" / "agent" / "twin_session_agent.py")
        _run_in_session_via_scheduler(
            "MGA_TwinSessionAgent",
            session_id,
            py_exe,
            f'-B "{agent_script}"',
            str(PROJECT_ROOT),
            highest_priv=True,
        )

        deadline = time.monotonic() + wait_sec
        while time.monotonic() < deadline:
            health = self._agent_health()
            if health and int(health.get("session_id", -1)) == session_id:
                return health
            time.sleep(0.5)
        raise RuntimeError(f"等待分身会话 {session_id} 内代理启动超时。")

    def get_status(self) -> dict[str, Any]:
        sid, state = find_child_session()
        health = self._agent_health(timeout=0.8) if sid is not None else None
        agent_ok = bool(health and int(health.get("session_id", -1)) == sid)

        host_state = None
        if self._state_file.is_file():
            try:
                host_state = json.loads(self._state_file.read_text(encoding="utf-8"))
            except Exception:
                host_state = None

        saved_account = self.read_saved_account()
        return {
            "state": state,
            "session_id": sid,
            "child_sessions_enabled": is_child_sessions_enabled(),
            "agent_online": agent_ok,
            "width": health.get("width", 1920) if agent_ok else 1920,
            "height": health.get("height", 1080) if agent_ok else 1080,
            "foreground_process": health.get("foreground_process", "") if agent_ok else "",
            "foreground_title": health.get("foreground_title", "") if agent_ok else "",
            "running_games": health.get("running_games", []) if agent_ok else [],
            "active_run_id": health.get("active_run_id") if agent_ok else None,
            "saved_account": saved_account,
            "host_state": host_state,
        }

    def start(self) -> dict[str, Any]:
        with self._op_lock:
            sid, state = find_child_session()
            if state == "active" and sid is not None:
                self.ensure_agent(sid)
                st = self.get_status()
                event_bus.emit_sync("twin.status", st)
                return st

            self._kill_rdp_hosts()
            self._launch_rdp_host()

            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                sid, state = find_child_session()
                if state == "active" and sid is not None:
                    break
                if self._state_file.is_file():
                    try:
                        hs = json.loads(self._state_file.read_text(encoding="utf-8"))
                        if hs.get("state") == "error":
                            raise RuntimeError(f"分身连接失败: {hs.get('message')}")
                    except json.JSONDecodeError:
                        pass
                time.sleep(0.5)
            else:
                raise RuntimeError("等待分身开启超时（请确认已保存正确的 Windows 登录凭据）。")

            assert sid is not None
            self.ensure_agent(sid)
            st = self.get_status()
            event_bus.emit_sync("twin.status", st)
            return st

    def reconnect(self) -> dict[str, Any]:
        return self.start()

    def disconnect(self) -> dict[str, Any]:
        with self._op_lock:
            sid, _ = find_child_session()
            if sid is None:
                return self.get_status()
            self._kill_rdp_hosts()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                _, cur_state = find_child_session()
                if cur_state != "active":
                    break
                time.sleep(0.4)
            _, cur_state = find_child_session()
            if cur_state == "active":
                _wts.WTSDisconnectSession(None, sid, False)
                time.sleep(0.8)
            st = self.get_status()
            event_bus.emit_sync("twin.status", st)
            return st

    def stop(self) -> dict[str, Any]:
        with self._op_lock:
            sid, _ = find_child_session()
            try:
                with httpx.Client(timeout=2.0, trust_env=False) as client:
                    client.post(f"{self.agent_base}/flow/stop")
                    time.sleep(0.5)
                    client.post(f"{self.agent_base}/shutdown")
            except Exception:
                pass

            self._kill_rdp_hosts()
            if sid is not None and sid != 0 and sid != active_console_session_id():
                _wts.WTSLogoffSession(None, sid, False)
                deadline = time.monotonic() + 25
                while time.monotonic() < deadline:
                    cur_sid, cur_state = find_child_session()
                    if cur_sid is None or cur_state == "closed":
                        break
                    time.sleep(0.5)
            st = self.get_status()
            event_bus.emit_sync("twin.status", st)
            return st

    def focus_game(self) -> dict[str, Any]:
        sid, state = find_child_session()
        if state != "active" or sid is None:
            raise RuntimeError("分身当前未处于连接状态。")
        self.ensure_agent(sid)
        with httpx.Client(timeout=5.0, trust_env=False) as client:
            r = client.post(f"{self.agent_base}/focus-game")
            return r.json()

    def read_saved_account(self) -> str:
        cred_path = _credential_path()
        if not cred_path.is_file():
            return ""
        try:
            import win32crypt

            encrypted = cred_path.read_bytes()
            _, data = win32crypt.CryptUnprotectData(encrypted, DPAPI_ENTROPY, None, None, 0)
            if len(data) < 8:
                return ""
            acc_len = struct.unpack("<i", data[:4])[0]
            if acc_len <= 0 or 4 + acc_len > len(data):
                return ""
            return data[4 : 4 + acc_len].decode("utf-16-le")
        except Exception:
            return ""

    def save_credential(self, account: str, password: str) -> str:
        import win32crypt

        acc = (account or "").strip() or _current_user_id()
        if not password:
            raise ValueError("密码不能为空。")
        acc_bytes = acc.encode("utf-16-le")
        pwd_bytes = password.encode("utf-16-le")
        payload = struct.pack("<i", len(acc_bytes)) + acc_bytes + pwd_bytes
        encrypted = win32crypt.CryptProtectData(payload, "", DPAPI_ENTROPY, None, None, 0)
        cred_path = _credential_path()
        cred_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cred_path.with_suffix(".tmp")
        tmp.write_bytes(encrypted)
        tmp.replace(cred_path)
        return self.read_saved_account()

    def clear_credential(self) -> None:
        cred_path = _credential_path()
        if cred_path.is_file():
            cred_path.unlink()


twin_controller = TwinController()
