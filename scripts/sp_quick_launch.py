"""Keep OK-SPA's launcher handshake alive while Silver Palace runs.

Run with the OK-SPA virtualenv Python and cwd set to the OK-SPA working tree.
This mirrors the upstream quick launcher: the process stays alive (and keeps
the shared-memory launch token mapped) until the game exits.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _game_in_current_session(shipping_exe_name: str) -> bool:
    """Only an instance in this child session counts.

    The upstream helper checks every process on the machine.  That makes a
    game running on the main desktop look like it is already running inside
    the twin, even though the flow runner (correctly) only sees session-local
    processes.  Keep the two views consistent.
    """
    try:
        import psutil

        from nte_session import process_session_id
    except Exception:
        return False
    current = process_session_id(os.getpid())
    for process in psutil.process_iter(["name", "pid"]):
        if (process.info.get("name") or "").casefold() != shipping_exe_name.casefold():
            continue
        try:
            if process_session_id(process.pid) == current:
                return True
        except OSError:
            continue
    return False


def main() -> int:
    working_dir = Path.cwd().resolve()
    if str(working_dir) not in sys.path:
        sys.path.insert(0, str(working_dir))

    from src.quick_launch import (
        SHIPPING_EXE_NAME,
        discover_game_exe,
        launch_game,
        restore_game_window,
    )

    if _game_in_current_session(SHIPPING_EXE_NAME):
        restore_game_window(quiet=True)
        print("Silver Palace 已在当前分身会话中运行，无需再次启动。", flush=True)
        return 0

    exe = discover_game_exe()
    if not exe:
        print(
            "找不到 Silver Palace：请在平台设置填写游戏路径，"
            "或先手动启动一次让客户端完成安装登记。",
            file=sys.stderr,
            flush=True,
        )
        return 2

    session = launch_game(exe)
    print(f"已通过 OK-SPA 的快速启动握手启动游戏：{exe} (pid={session.process.pid})", flush=True)
    session.process.wait()
    print("Silver Palace 已退出，快速启动助手结束。", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"启动 Silver Palace 失败：{exc}", file=sys.stderr, flush=True)
        sys.exit(1)
