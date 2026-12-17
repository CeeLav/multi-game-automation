"""Independent OK-NTE task units for the Windows Flow runner."""

import json
import os
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread

import win32api
import win32con
import win32gui
from ok import TaskDisabledException
from src.coffee import CoffeeRuntime
from src.Labels import Labels
from src.tasks.onetime.AnomalyTask import AnomalyTask
from src.tasks.BaseNTETask import BaseNTETask
from src.tasks.NTEOneTimeTask import NTEOneTimeTask
from src.tasks.daily.CoffeeTask import CoffeeTask
from src.tasks.daily.DailyClaimTask import DailyClaimTask
from src.tasks.daily.FountainTask import FountainTask
from src.tasks.daily.FurnitureTask import FurnitureTask

from nte_session import process_for_game_window, require_child_session


class NteStep(NTEOneTimeTask, BaseNTETask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = self.title
        self.description = self.title + "，在 Windows 分身里运行。"
        self._active_stage = None

    def run(self):
        output = os.environ.get("NTE_FLOW_STEP_RESULT")
        with self.watch_for_stop():
            try:
                session = require_child_session()
                super().run()
                hwnd = self.executor.device_manager.hwnd_window.hwnd
                process_for_game_window(hwnd, session)
                self.restore_game_window(hwnd)
                frame = self.next_frame()
                if frame is None or frame.shape[:2] != (1080, 1920):
                    raise RuntimeError("未采集到 1920×1080 的异环画面。")
                self.ensure_main(in_world=True, check_exit=True)
                status, detail = self.perform()
            except TaskDisabledException as error:
                stopped = self.executor.exit_event.is_set() or not self.enabled
                status = "cancelled" if stopped else "failed"
                self.record(output, status, str(error) or "任务未能继续。")
                raise
            except Exception as error:
                self.record(output, "failed", str(error) or type(error).__name__)
                raise
            else:
                self.record(output, status, detail)

    def record(self, output, status, detail):
        self.info_set("任务结果", detail)
        if output:
            path = Path(output)
            temporary = path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"status": status, "detail": detail}, ensure_ascii=False),
                encoding="utf-8",
            )
            temporary.replace(path)

    @contextmanager
    def watch_for_stop(self):
        stop_file = os.environ.get("NTE_FLOW_STEP_STOP")
        if not stop_file:
            yield
            return

        path = Path(stop_file)
        done = Event()

        def watch():
            while not done.is_set():
                if path.is_file():
                    self.executor.exit_event.set()
                    return
                done.wait(0.25)

        thread = Thread(target=watch, daemon=True)
        thread.start()
        try:
            yield
        finally:
            done.set()
            thread.join()

    def restore_game_window(self, hwnd):
        def full_size():
            _, _, width, height = win32gui.GetClientRect(hwnd)
            return (width, height) == (1920, 1080)

        if full_size():
            return
        self.bring_to_front()
        if win32gui.GetForegroundWindow() != hwnd:
            raise RuntimeError("无法激活分身中的异环窗口。")
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        try:
            win32api.keybd_event(win32con.VK_RETURN, 0, 0, 0)
            self.sleep(0.05)
        finally:
            win32api.keybd_event(win32con.VK_RETURN, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
        if not self.wait_until(full_size, time_out=10, settle_time=1.5):
            raise RuntimeError("未能恢复异环的 1920×1080 游戏画面。")

    @contextmanager
    def use_native_task(self, task_type, options=None):
        task = self.get_task_by_class(task_type)
        if task is None or task.enabled or task.running:
            raise RuntimeError(f"原生任务不可用：{task_type.__name__}。")
        old_config = task.config
        old_interval = self.sleep_check_interval
        task.info_clear()
        task.config = dict(task.default_config)
        task.config.update(options or {})
        self._active_stage = task
        self.sleep_check_interval = task.sleep_check_interval
        try:
            yield task
        finally:
            self._active_stage = None
            self.sleep_check_interval = old_interval
            task.config = old_config

    def sleep_check(self):
        if self._active_stage is not None:
            return self._active_stage.sleep_check()
        return super().sleep_check()


class NteStartStep(NteStep):
    title = "启动异环"

    def perform(self):
        return "completed", "已进入大世界并核对 1920×1080 画面。"


class NteStaminaStep(NteStep):
    title = "刷甲硬币体力本"

    def perform(self):
        with self.use_native_task(AnomalyTask, {
            AnomalyTask.CONF_TASK_TYPE: AnomalyTask.TASK_EXP_COIN,
            AnomalyTask.CONF_EXP_TARGET: AnomalyTask.EXP_COIN,
            AnomalyTask.CONF_CLAIM_REWARD_COUNT: 0,
        }) as task:
            try:
                result = task.do_run()
                stamina = task.info_get("当前体力")
                if result is False and type(stamina) is int and 0 <= stamina < task.TASK_COST:
                    return "skipped", f"当前体力 {stamina}，每次消耗 {task.TASK_COST}。"
                if result is True:
                    return "completed", "甲硬币体力本完成。"
                if result is None:
                    return "unconfirmed", "未取得甲硬币体力本的执行结果。"
                return "failed", "未完成甲硬币体力本。"
            finally:
                if self.enabled and not self.executor.exit_event.is_set():
                    task.exit_anomaly()


class NteCoffeeStep(NteStep):
    title = "领取一咖舍收益"

    def perform(self):
        with self.use_native_task(CoffeeTask) as task:
            task.openF5panel()
            runtime = CoffeeRuntime(task)
            entry = runtime.wait_for_text_box("咖舍", (0.23, 0.47, 0.40, 0.71), timeout=3)
            if entry:
                task.operate_click(entry, after_sleep=0.8)
            else:
                task.operate_click(0.319, 0.665, after_sleep=0.8)
            if not task.wait_panel(Labels.f5_coffee_panel):
                return "failed", "未能进入一咖舍界面。"
            target = runtime.find_text_box("提取收益", runtime.COFFEE_LEFT_REGION)
            if not target:
                return "unconfirmed", "未检测到可提取收益的按钮。"
            task.operate_click(target, after_sleep=1)
            if not runtime.wait_for(runtime.is_income_report_popup, timeout=5):
                return "unconfirmed", "未看到收益提取报告。"
            if not runtime.confirm_income_popup_if_present():
                return "failed", "已看到营收报告，但未能关闭。"
            return "completed", "已核对营收报告。"


class NteElymsGiftStep(NteStep):
    title = "领取曳尔沐礼物"

    def perform(self):
        gift = self.executor.get_task_by_class_name("ElymsDailyGiftTask")
        if gift is None or gift.enabled or gift.running:
            raise RuntimeError("曳尔沐每日礼物任务不可用。")
        result = gift.run()
        if result["status"] == "timeout":
            return "unconfirmed", result["message"]
        return "completed", f"{result['message']} {result['item']}"


class NteActivityStep(NteStep):
    title = "领取活跃度"

    def perform(self):
        with self.use_native_task(DailyClaimTask) as task:
            if not task.claim_activity_rewards():
                return "failed", "异环未识别到可领取或已领取的活跃度奖励。"
            if not task.wait_feature(
                Labels.f1_activity_claimed, box=Labels.box_f1_activity_reward,
                time_out=5, raise_if_not_found=False,
            ):
                return "unconfirmed", "已执行领取检查，未识别到活跃度已领取标记。"
            return "completed", "已识别到活跃度奖励的已领取标记。"


class NteBattlePassStep(NteStep):
    title = "领取环期赏令"

    def perform(self):
        with self.use_native_task(DailyClaimTask) as task:
            if not task.claim_battle_pass_rewards():
                return "failed", "未能进入环期赏令任务面板。"
            return "unconfirmed", "已执行环期赏令领取操作，尚未核对奖励。"


class NteFurnitureStep(NteStep):
    title = "领取棉棉家具"

    def perform(self):
        with self.use_native_task(FurnitureTask, {FurnitureTask.CONF_MAMMON: False}) as task:
            if not task.do_run():
                return "failed", "未完成棉棉家具领取。"
            return "unconfirmed", "已执行棉棉家具领取操作，尚未核对家具到账。"


class NteFountainStep(NteStep):
    title = "喷泉签到"

    def perform(self):
        with self.use_native_task(
            FountainTask, {FountainTask.CONF_SIGN_MODE: FountainTask.SIGN_MODE_SIGN}
        ) as task:
            if not task.do_run():
                return "failed", "未完成喷泉签到。"
            return "completed", "喷泉签到任务已核对剩余签到次数。"
