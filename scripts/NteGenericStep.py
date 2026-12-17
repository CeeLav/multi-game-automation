"""Generic headless step card for OK-NTE: executes ANY native OK-NTE task class with per-node config overrides."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

scripts_dir = str(Path(__file__).resolve().parents[3] / "scripts")
if scripts_dir not in sys.path:
    sys.path.insert(0, scripts_dir)

from nte_ok_tasks import NteStep  # noqa: E402


class NteGenericStep(NteStep):
    title = "通用异环任务节点"

    def perform(self):
        target_class = os.environ.get("NTE_GENERIC_TARGET_CLASS", "").strip()
        override_file = os.environ.get("NTE_GENERIC_CONFIG_JSON", "").strip()
        if not target_class:
            return "failed", "未指定目标任务类名 (NTE_GENERIC_TARGET_CLASS)。"

        overrides = {}
        if override_file and Path(override_file).is_file():
            overrides = json.loads(Path(override_file).read_text(encoding="utf-8-sig"))

        # Custom task ElymsDailyGiftTask has a special return dict
        if target_class == "ElymsDailyGiftTask":
            gift = self.executor.get_task_by_class_name("ElymsDailyGiftTask")
            if gift is None or gift.enabled or gift.running:
                return "failed", "曳尔沐每日礼物任务不可用。"
            old_cfg = gift.config
            try:
                merged = dict(getattr(gift, "default_config", {}) or {})
                merged.update(old_cfg or {})
                merged.update(overrides)
                gift.config = merged
                result = gift.run()
            finally:
                gift.config = old_cfg
            if isinstance(result, dict):
                if result.get("status") == "timeout":
                    return "unconfirmed", str(result.get("message", "等待礼物超时"))
                return "completed", f"{result.get('message', '已领取')} {result.get('item', '')}".strip()
            return "completed", "曳尔沐每日礼物执行完毕。"

        target = self.executor.get_task_by_class_name(target_class)
        if target is None:
            # Search both onetime_tasks and trigger_tasks
            for pool in (getattr(self.executor, "onetime_tasks", []), getattr(self.executor, "trigger_tasks", [])):
                for t in pool or []:
                    if type(t).__name__ == target_class:
                        target = t
                        break
                if target is not None:
                    break
        if target is None:
            return "failed", f"OK-NTE 未注册任务类：{target_class}。"
        if target.enabled or target.running:
            return "failed", f"目标任务正在运行：{target_class}。"

        old_config = target.config
        old_interval = self.sleep_check_interval
        target.info_clear()

        # Merge tool saved config + default_config + node overrides
        merged = dict(getattr(target, "default_config", {}) or {})
        if isinstance(old_config, dict):
            merged.update(old_config)
        merged.update(overrides)
        merged["Exit After Task"] = False
        target.config = merged

        self._active_stage = target
        self.sleep_check_interval = getattr(target, "sleep_check_interval", old_interval)
        try:
            runner = getattr(target, "do_run", None) or target.run
            result = runner()
            if result is False:
                stamina = target.info_get("当前体力")
                cost = getattr(target, "TASK_COST", None)
                if isinstance(stamina, int) and isinstance(cost, int) and 0 <= stamina < cost:
                    return "skipped", f"当前体力 {stamina}，不足单次所需 {cost}。"
                err = target.info_get("Error") or target.info_get("错误")
                return "failed", str(err or f"{target_class} 返回失败。")
            info_msg = target.info_get("任务结果") or target.info_get("Result")
            return "completed", str(info_msg or f"{getattr(target, 'name', target_class)} 执行完成。")
        finally:
            if target_class == "AnomalyTask" and self.enabled and not self.executor.exit_event.is_set():
                try:
                    target.exit_anomaly()
                except Exception:
                    pass
            self._active_stage = None
            self.sleep_check_interval = old_interval
            target.config = old_config
