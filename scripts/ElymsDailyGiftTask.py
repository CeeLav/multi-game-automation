"""Connect the project's daily gift script to https://ok-script.com/."""

import ctypes
import json
import os
import subprocess
from pathlib import Path

from ok import BaseTask
from ok.task.exceptions import TaskDisabledException


class ElymsDailyGiftTask(BaseTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.support_schedule_task = True
        self.name = "曳尔沐每日礼物"
        self.description = "打开曳尔沐角色页，等待游戏发放礼物，并核对道具名。"
        self.default_config["等待秒数"] = 120
        self.config_description["等待秒数"] = "5 至 1800 秒。到时仍未发现新礼物，显示超时。"
        self.instructions = '<a href="https://ok-script.com/">ok-script</a> · 在 Windows 分身里运行。'

    @staticmethod
    def child_session_id():
        session = ctypes.c_ulong()
        kernel = ctypes.windll.kernel32
        wts = ctypes.windll.wtsapi32
        if not kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(session)):
            raise RuntimeError("无法读取当前 Windows 会话。")

        def query(info_class):
            address = ctypes.c_void_p()
            size = ctypes.c_ulong()
            if not wts.WTSQuerySessionInformationW(
                None, session.value, info_class, ctypes.byref(address), ctypes.byref(size)
            ):
                return b""
            try:
                return ctypes.string_at(address, size.value)
            finally:
                wts.WTSFreeMemory(address)

        # WTSClientName and WTSIsRemoteSession identify the loopback RDP session.
        client = query(10).decode("utf-16-le").rstrip("\0")
        remote = bool(int.from_bytes(query(29), "little"))
        if not remote or not client or client.casefold() != os.environ.get("COMPUTERNAME", "").casefold():
            raise RuntimeError("请在本机 Windows 分身里启动 OK-NTE。")
        return session.value

    def run(self):
        session_id = self.child_session_id()

        script = next(
            (
                parent / "scripts" / "Get-ElymsDailyGift.ps1"
                for parent in Path(__file__).resolve().parents
                if (parent / "scripts" / "Get-ElymsDailyGift.ps1").is_file()
            ),
            None,
        )
        if script is None:
            raise RuntimeError("没有找到项目里的 Get-ElymsDailyGift.ps1。")

        try:
            wait_seconds = int(self.config["等待秒数"])
        except (TypeError, ValueError) as error:
            raise ValueError("等待秒数必须是 5 至 1800 的整数。") from error
        if not 5 <= wait_seconds <= 1800:
            raise ValueError("等待秒数必须是 5 至 1800 的整数。")

        powershell = Path(os.environ["SystemRoot"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        self.info_set("礼物结果", "等待曳尔沐待机触发")
        process = subprocess.Popen(
            [str(powershell), "-NoProfile", "-NonInteractive", "-File", str(script),
             "-SessionId", str(session_id), "-WaitSeconds", str(wait_seconds)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            while True:
                self.executor.check_enabled(check_pause=False)
                if self.executor.exit_event.is_set() or self.executor.paused or self.paused:
                    raise TaskDisabledException()
                try:
                    output, errors = process.communicate(timeout=0.25)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()

        try:
            result = json.loads(output)
        except (TypeError, ValueError) as error:
            raise RuntimeError(f"礼物脚本未返回有效结果：{errors.strip()[:250]}") from error

        status = result.get("status")
        message = result.get("message") or "礼物脚本执行失败。"
        if status == "timeout" and process.returncode == 2:
            self.info_set("礼物结果", message)
            return result
        if status not in {"received", "reward_visible"} or process.returncode != 0:
            raise RuntimeError(message)
        self.info_set("礼物结果", f"{message} {result['item']}")
        return result
