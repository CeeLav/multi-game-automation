"""Headless pure-Python runner for OK-SPA tasks (source mode).

Runs inside `.tools/OK-SPA/venv/Scripts/python.exe` with `use_gui=False` on
`.tools/OK-SPA/working`.  The task itself is selected from the platform catalog
by its class name.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
from pathlib import Path
from threading import Event, Thread


def _parse_args():
    args = list(sys.argv[1:])
    override_path = None
    filtered = []
    index = 0
    while index < len(args):
        if args[index] == "--config-override" and index + 1 < len(args):
            override_path = Path(args[index + 1])
            index += 2
        else:
            filtered.append(args[index])
            index += 1
    task_key, result_path, stop_path = filtered[:3]
    return task_key, Path(result_path), Path(stop_path), override_path


def _load_overrides(path):
    if path and path.is_file():
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict):
            return data
    return {}


_CARDGAME_DIFFICULTY_ROWS_1280 = (99, 172, 246, 319, 392, 465, 539, 613)
_CARDGAME_ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII")


def _highest_unlocked_difficulty_index(frame):
    """Return the highest unlocked Redvine difficulty row (0-based), or None."""
    try:
        import cv2
    except Exception:
        return None
    template_path = (
        Path(__file__).resolve().parent
        / "assets"
        / "cardgame_difficulty_lock.png"
    )
    template = cv2.imread(str(template_path), cv2.IMREAD_GRAYSCALE)
    if template is None:
        return None
    # The lock icons are on a fixed 1280x720 reference layout.  Locks score
    # above 0.75 in practice; check marks/current selection score below 0.5.
    small = cv2.resize(frame, (1280, 720), interpolation=cv2.INTER_AREA)
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    locked = []
    for index, top in enumerate(_CARDGAME_DIFFICULTY_ROWS_1280):
        y0 = max(0, top - 12)
        y1 = min(720, top + 50)
        band = gray[y0:y1, 45:120]
        if band.shape[0] < template.shape[0] or band.shape[1] < template.shape[1]:
            locked.append(index)
            continue
        score = float(cv2.matchTemplate(
            band, template, cv2.TM_CCOEFF_NORMED,
        ).max())
        if score >= 0.65:
            locked.append(index)
    if not locked:
        return len(_CARDGAME_DIFFICULTY_ROWS_1280) - 1
    return max(0, min(locked) - 1)


def _select_highest_difficulty(task):
    """Click the highest unlocked difficulty on the level-selection page."""
    try:
        frame = task.session.screen()
    except Exception:
        return False
    try:
        index = _highest_unlocked_difficulty_index(frame)
    except Exception:
        return False
    if index is None:
        return False
    height, width = frame.shape[:2]
    x = int(width * (108 / 1280.0))
    y = int(height * ((_CARDGAME_DIFFICULTY_ROWS_1280[index] + 18) / 720.0))
    task._log("选择最高可用难度", _CARDGAME_ROMAN[index])
    task._campaign_click(x, y, 2)
    return True


def _install_cardgame_policy():
    """Add resume + highest-difficulty handling on top of OK-SPA's runner.

    The upstream runner only handles a clean level-selection page and always
    starts the currently selected difficulty.  The added wrapper:

    * cancels the "结算奖励并重置进度" prompt;
    * clicks "继续游戏" when a previous run was left in progress;
    * explicitly clicks the highest unlocked difficulty before starting a new
      run.
    """
    from src.cardgame import runner as cg

    if getattr(cg.CardGameRunner, "_mga_policy_installed", False):
        return
    original_body = cg.CardGameRunner._campaign_body

    def patched_campaign_body(self, state):
        ls = self._look()
        t = cg._text(ls)
        if "将结算奖励并重置进度" in t:
            cancel = cg._btn(ls, "取消")
            if not cancel:
                raise cg._Stop("未识别取消，不重置当前红藤对局")
            self._log("取消重置进度，继续当前对局")
            self._campaign_click(cancel["cx"], cancel["cy"], 2)
            return None
        continue_button = cg._btn(ls, "继续游戏")
        if continue_button:
            self._log("继续未完成的红藤对局")
            self._campaign_click(continue_button["cx"], continue_button["cy"], 4)
            return None
        if "开始竞秘" in t:
            selected = _select_highest_difficulty(self)
            state["tried"] = False
            state["last"] = None
            self._new_run()
            self._log("开新局", "最高可用难度" if selected else "当前难度")
            self._campaign_click(*cg.FIX["开始竞秘"], 6)
            return None
        return original_body(self, state)

    cg.CardGameRunner._campaign_body = patched_campaign_body
    cg.CardGameRunner._mga_policy_installed = True


def _install_start_task():
    """Register the lifecycle task that clicks the login screen and waits."""
    from ok.task.exceptions import TaskDisabledException
    from src.game_focus import focus_game_window
    from src.tasks.AutoLoginTask import LOGIN_CLICK_POINT, LOGIN_TEMPLATE
    from src.tasks.MyBaseTask import MyBaseTask
    from src.tasks.foreground import ForegroundGuard

    class SpStartTask(ForegroundGuard, MyBaseTask):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.name = "打开白银之城"
            self.description = "恢复或启动游戏窗口，点击登录画面并等待进入游戏（简体中文、16:9）。"
            self.default_config.update({"Enter Redvine": False})
            self.config_description.update({
                "Enter Redvine": "启动并登录游戏后，自动进入红藤秘弈界面。",
            })

        def _find_text(self, texts, timeout=0.0, threshold=0.4, region=None):
            deadline = time.monotonic() + timeout
            while True:
                if self.exit_is_set():
                    raise TaskDisabledException()
                kwargs = {}
                if region is not None:
                    kwargs = dict(
                        x=region[0], y=region[1],
                        to_x=region[2], to_y=region[3],
                    )
                try:
                    boxes = self.ocr(
                        match=list(texts), threshold=threshold, **kwargs,
                    ) or []
                except TaskDisabledException:
                    raise
                except Exception:
                    boxes = []
                if boxes:
                    return boxes[0]
                if time.monotonic() >= deadline:
                    return None
                self.sleep(0.8)

        def _click_text(self, labels, timeout, after=1.0, threshold=0.4):
            box = self._find_text(labels, timeout=timeout, threshold=threshold)
            if box is None:
                raise RuntimeError(
                    "红藤卡牌入口导航超时：未找到「" + "/".join(labels) + "」。"
                )
            self.click_box(box, after_sleep=after)
            self.log_info("已点击「" + str(getattr(box, "name", labels[0])) + "」。", notify=False)

        def _cardgame_visible(self, timeout=0.0):
            return self._find_text(["挑战"], timeout=timeout, threshold=0.5) is not None

        def _redvine_screen_ready(self):
            """True when the game is already on a Redvine screen (fresh or saved run)."""
            markers = [
                "继续游戏", "关卡选择", "开始竞秘", "领取奖励",
                "红藤尽头", "竞秘成功", "竞秘失败", "出牌", "弃牌", "挑战",
            ]
            box = self._find_text(markers, timeout=0.0, threshold=0.45)
            if box is None:
                return False
            # "挑战" is a generic word; only treat it as the card-game page
            # when the Redvine heading is also visible.
            if "挑战" in str(getattr(box, "name", "")):
                return self._find_text(["红藤秘弈"], timeout=0.0, threshold=0.45) is not None
            return True

        def _enter_redvine(self):
            # A resumed game may already be on the opponent page.
            if self._cardgame_visible() or self._redvine_screen_ready():
                self.log_info("检测到红藤界面，直接交给红藤任务继续。", notify=False)
                return
            self.log_info("开始自动进入红藤秘弈。", notify=False)
            world = self._find_text(["功能轮盘"], timeout=240, threshold=0.35)
            if world is None:
                raise RuntimeError("未检测到游戏主界面（功能轮盘），无法打开城中动向。")
            focus_game_window()
            self.send_key("esc", after_sleep=1.5)
            self._click_text(["城中动向"], timeout=10, after=1.0)
            self._click_text(["万能事务"], timeout=35, after=1.5)
            self._click_text(["红藤秘弈"], timeout=20, after=1.2)
            self._click_text(["快速移动"], timeout=20, after=2.0)
            if self._find_text(["功能轮盘"], timeout=90, threshold=0.35) is None:
                raise RuntimeError("快速移动后未回到可操作的游戏画面。")
            self.sleep(1.5)
            for _attempt in range(4):
                focus_game_window()
                self.send_key_down("w", after_sleep=0)
                self.sleep(0.8)
                self.send_key_up("w", after_sleep=0.2)
                self.send_key("f", after_sleep=2.0)
                if self._cardgame_visible(timeout=4.0):
                    return
            raise RuntimeError("快速移动后未能通过 F 键打开红藤秘弈桌面。")

        def _finish(self, message, enter_redvine):
            if enter_redvine:
                self._enter_redvine()
                self.info_set("Task Result", "已登录并进入红藤秘弈。")
            else:
                self.info_set("Task Result", message)
            return True

        def run(self):
            fresh = os.environ.get("SP_FRESH_LAUNCH") == "1"
            enter_redvine = bool(self.config.get("Enter Redvine", False))
            started_at = time.monotonic()
            clicked_at = 0.0
            title_clicked_at = 0.0
            saw_title = False
            absent_since = None
            focused_at = 0.0
            while True:
                if self.exit_is_set():
                    raise TaskDisabledException()
                now = time.monotonic()
                elapsed = now - started_at
                if elapsed > (480 if enter_redvine else 240):
                    raise RuntimeError("等待白银之城进入游戏超时，请检查登录、公告或更新界面。")
                if now - focused_at >= 3:
                    focus_game_window()
                    focused_at = now
                box = None
                try:
                    box = self.find_one(LOGIN_TEMPLATE, threshold=0.8)
                except TaskDisabledException:
                    raise
                except Exception:
                    box = None
                if not box and not clicked_at:
                    # The quick launcher can land on the game's title screen
                    # (top-right "登入"/"登录"), while LOGIN_TEMPLATE only
                    # matches the screen after entering the account login.
                    try:
                        title_boxes = self.ocr(
                            x=0.84, y=0.05, to_x=1.0, to_y=0.30,
                            match=["登入", "登录", "登錄"],
                            threshold=0.4,
                        ) or []
                    except TaskDisabledException:
                        raise
                    except Exception:
                        title_boxes = []
                    if title_boxes:
                        saw_title = True
                        if now - title_clicked_at >= 10 and self._is_foreground():
                            self.click_box(title_boxes[0], after_sleep=0.2)
                            title_clicked_at = time.monotonic()
                            self.info_set("Task Result", "已点击标题画面的登录入口。")
                            self.log_info("已点击标题画面的登录入口。", notify=False)
                        self.sleep(1)
                        continue
                if box:
                    absent_since = None
                    if self._is_foreground() and now - clicked_at >= 10:
                        self.click_relative(*LOGIN_CLICK_POINT, after_sleep=0.1)
                        clicked_at = time.monotonic()
                        self.info_set("Task Result", "已点击登录画面，等待进入游戏。")
                        self.log_info("已点击登录画面，等待进入游戏。", notify=False)
                elif clicked_at:
                    if absent_since is None:
                        absent_since = now
                    elif now - absent_since >= 20:
                        return self._finish("已通过登录画面并完成加载。", enter_redvine)
                elif saw_title or title_clicked_at:
                    # After entering from the title screen the game may spend
                    # a long time compiling shaders before it presents the
                    # CLICK TO START login screen.  Do not mistake that
                    # loading period for "already in game".
                    pass
                elif fresh and not saw_title:
                    # A freshly started game may still be on its splash/loading
                    # screens; give it time to present the login screen.
                    if elapsed >= 60:
                        return self._finish("未检测到登录画面，游戏已就绪。", enter_redvine)
                else:
                    if absent_since is None:
                        absent_since = now
                    elif now - absent_since >= 5:
                        return self._finish("未检测到登录画面，游戏已就绪。", enter_redvine)
                self.sleep(1)

    SpStartTask.__module__ = "__main__"
    globals()["SpStartTask"] = SpStartTask
    return SpStartTask


def main() -> int:
    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))

    task_key, result_path, stop_path, override_path = _parse_args()
    working_dir = Path.cwd().resolve()
    if str(working_dir) not in sys.path:
        sys.path.insert(0, str(working_dir))

    from nte_session import require_child_session

    require_child_session()

    # Python 3.12 + six 1.17: some import-inspection paths (e.g. Qt/shiboken
    # import hooks) walk sys.meta_path and ask six's importer for its _path.
    # The importer never defined one, which makes otherwise unrelated task code
    # fail with "'_SixMetaPathImporter' object has no attribute '_path'".
    # Supplying the no-op attribute is the standard compatibility shim.
    try:
        import six

        if not hasattr(six._SixMetaPathImporter, "_path"):
            six._SixMetaPathImporter._path = ""
    except Exception:
        pass

    target_key = "SpStartTask" if task_key == "sp.start" else task_key
    overrides = _load_overrides(override_path)
    status: dict[str, str] = {}

    try:
        os.environ["OK_DISABLE_PYAPPIFY"] = "1"
        sys.argv = [str(working_dir / "main.py"), "--headless"]

        from ok import OK, TaskDisabledException
        from src.config import config

        if target_key == "SpStartTask":
            _install_start_task()
        elif target_key == "AutoCardGameTask":
            _install_cardgame_policy()

        settings = dict(config)
        settings.pop("gui", None)
        settings.update(
            use_gui=False,
            custom_tasks=False,
            plugin=False,
            trigger_tasks=[],
        )
        settings["screenshots_folder"] = str(result_path.with_suffix(".screenshots"))
        settings["mcp"] = {**(settings.get("mcp") or {}), "enabled": False}
        onetime_tasks = list(config.get("onetime_tasks", []))
        if target_key == "SpStartTask":
            onetime_tasks.append(["__main__", "SpStartTask"])
        settings["onetime_tasks"] = onetime_tasks

        runtime = OK(settings)
        done = Event()

        def watch():
            while not done.wait(0.25):
                if stop_path.is_file():
                    runtime.exit_event.set()
                    return

        task = None
        tracker = Thread(target=watch, daemon=True)
        tracker.start()
        try:
            task, _ = runtime.get_task(target_key)
            task.config = dict(task.config or task.default_config or {})
            if overrides:
                task.config.update(overrides)
            task.config["Exit After Task"] = False

            original_run = task.run

            def record_run():
                try:
                    returned = original_run()
                    error = task.info_get("Error")
                    info = task.info_get("Task Result") or task.info_get("结果") or ""
                    if returned is False or error:
                        status.update(
                            status="failed",
                            detail=str(error or info or "OK-SPA 报告任务失败。"),
                        )
                    else:
                        status.update(
                            status="completed",
                            detail=str(info or "OK-SPA 任务正常结束，处理明细见日志。"),
                        )
                    return returned
                except TaskDisabledException:
                    stopped = stop_path.is_file()
                    status.update(
                        status="cancelled" if stopped else "failed",
                        detail="已停止任务。" if stopped else "OK-SPA 中止了任务。",
                    )
                    raise
                except Exception as exc:
                    status.update(status="failed", detail=str(exc) or type(exc).__name__)
                    raise

            task.run = record_run
            runtime.run_task(task, exit_after=False)
        except TaskDisabledException:
            stopped = stop_path.is_file()
            status.update(
                status="cancelled" if stopped else "failed",
                detail="已停止任务。" if stopped else "OK-SPA 中止了任务。",
            )
        except Exception as exc:
            traceback.print_exc()
            if not status:
                status.update(status="failed", detail=str(exc) or type(exc).__name__)
        finally:
            done.set()
            try:
                runtime.quit()
            except Exception:
                traceback.print_exc()
    except Exception as exc:
        traceback.print_exc()
        if not status:
            status.update(status="failed", detail=str(exc) or type(exc).__name__)

    if not status:
        status.update(status="failed", detail="OK-SPA 未进入任务执行阶段。")
    result_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = result_path.with_suffix(".tmp")
    temporary.write_text(json.dumps(status, ensure_ascii=False), encoding="utf-8")
    temporary.replace(result_path)
    # OK-SPA's OpenVINO/ONNX runtime can leave non-daemon helper threads
    # behind after runtime.quit().  The task is already finished and its
    # result is on disk, so skip Python's interpreter shutdown instead of
    # letting the flow runner wait until its timeout and report a false
    # failure.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.exit(main())
