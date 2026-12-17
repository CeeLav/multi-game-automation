"""Unified catalog discovery & tool config read/write for OK-NTE, OK-AP, and Builtin nodes."""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

from app.adapters.introspect_ap import CATALOG_SCHEMA as AP_CATALOG_SCHEMA
from app.adapters.introspect_sp import CATALOG_SCHEMA as SP_CATALOG_SCHEMA
from app.adapters.schema_utils import build_fields_schema
from app.core.paths import (
    BACKEND_DIR,
    CATALOG_CACHE_DIR,
    OK_AP_APP_DIR,
    OK_AP_CONFIGS_DIR,
    OK_AP_PYTHON,
    OK_AP_WORKING_DIR,
    OK_NTE_DIR,
    OK_NTE_PYTHON,
    OK_NTE_VERSION_FILE,
    OK_NTE_WORKING_DIR,
    OK_SPA_PYTHON,
    OK_SPA_VERSION_FILE,
    OK_SPA_WORKING_DIR,
    ensure_dirs,
)

# Maps legacy flow task names to canonical (tool_id, task_key, preset_overrides)
LEGACY_TASK_MAP: dict[str, tuple[str, str, dict[str, Any]]] = {
    "nte.start": ("ok-nte", "nte.start", {}),
    "nte.stamina": (
        "ok-nte",
        "AnomalyTask",
        {"任务类型": "经验与甲硬币", "具体奖励目标": "甲硬币", "领取奖励次数": 0},
    ),
    "nte.coffee": ("ok-nte", "nte.coffee_income_only", {}),
    "nte.elyms_gift": ("ok-nte", "ElymsDailyGiftTask", {}),
    "nte.activity": ("ok-nte", "nte.activity_only", {}),
    "nte.battle_pass": ("ok-nte", "nte.battle_pass_only", {}),
    "nte.furniture": ("ok-nte", "FurnitureTask", {"挑战玛门": False}),
    "nte.fountain": ("ok-nte", "FountainTask", {"签到模式": "签到"}),
    "nte.close": ("ok-nte", "nte.close", {}),
    "ap.start": ("ok-ap", "ap.start", {}),
    "ap.stamina": ("ok-ap", "CommissionDailyTask", {}),
    "ap.seeds": ("ok-ap", "SeedShopTask", {}),
    "ap.harvest": ("ok-ap", "ap.harvest_only", {}),
    "ap.orders": ("ok-ap", "HomeOrderTask", {}),
    "ap.production": ("ok-ap", "HomeMillTask", {"先执行家园每日收菜": False, "循环执行": False}),
    "ap.production_loop": ("ok-ap", "HomeMillTask", {"先执行家园每日收菜": False, "循环执行": True}),
    "ap.rewards": ("ok-ap", "ClaimDailyTask", {}),
    "ap.close": ("ok-ap", "ap.close", {}),
    "sp.start": ("ok-spa", "sp.start", {}),
    "sp.daily": (
        "ok-spa",
        "AutoDailyTask",
        {
            "Read Only (No Claim)": False,
            "Claim Daily Rewards": True,
        },
    ),
    "sp.estate": ("ok-spa", "AutoEstateTask", {}),
    "sp.coffee": ("ok-spa", "AutoCoffeeTask", {"Mode": "Daily"}),
    "sp.cardgame": ("ok-spa", "AutoCardGameTask", {"Claim Rewards": False}),
    "sp.close": ("ok-spa", "sp.close", {}),
}


def _read_nte_version() -> str:
    if OK_NTE_VERSION_FILE.is_file():
        try:
            ver = json.loads(OK_NTE_VERSION_FILE.read_text(encoding="utf-8")).get("current_version")
            if ver:
                return str(ver)
        except Exception:
            pass
    pf = OK_NTE_DIR / "pyappify-files.json"
    if pf.is_file():
        try:
            return str(json.loads(pf.read_text(encoding="utf-8")).get("version", "unknown"))
        except Exception:
            pass
    return "not-installed" if not (OK_NTE_PYTHON.is_file() and (OK_NTE_WORKING_DIR / "main.py").is_file()) else "unknown"


def _read_ap_version() -> str:
    aj = OK_AP_APP_DIR / "app.json"
    if aj.is_file():
        try:
            return str(json.loads(aj.read_text(encoding="utf-8")).get("current_version", "unknown"))
        except Exception:
            pass
    return "not-installed" if not OK_AP_PYTHON.is_file() else "unknown"


def _read_sp_version() -> str:
    if OK_SPA_VERSION_FILE.is_file():
        try:
            ver = json.loads(OK_SPA_VERSION_FILE.read_text(encoding="utf-8")).get("current_version")
            if ver:
                return str(ver)
        except Exception:
            pass
    return "not-installed" if not (OK_SPA_PYTHON.is_file() and (OK_SPA_WORKING_DIR / "main.py").is_file()) else "unknown"


def _builtin_nodes() -> list[dict[str, Any]]:
    return [
        {
            "id": "builtin:sys.wait",
            "tool_id": "builtin",
            "task_key": "sys.wait",
            "class_name": "sys.wait",
            "title": "等待延时",
            "description": "暂停指定秒数后再执行下一个节点。",
            "category": "system",
            "config_file": None,
            "default_config": {"等待秒数": 10},
            "saved_config": {},
            "fields": build_fields_schema(
                {"等待秒数": 10},
                {"等待秒数": {"min": 1, "max": 7200}},
                {"等待秒数": "等待的时长（秒）"},
            ),
            "default_timeout_sec": 7260,
        },
        {
            "id": "builtin:sys.webhook",
            "tool_id": "builtin",
            "task_key": "sys.webhook",
            "class_name": "sys.webhook",
            "title": "发送通知 (Webhook/钉钉)",
            "description": "向全局设置或节点指定的 Webhook 发送自定义文本消息。",
            "category": "system",
            "config_file": None,
            "default_config": {"消息内容": "自动化流程执行完成", "自定义Webhook": ""},
            "saved_config": {},
            "fields": build_fields_schema(
                {"消息内容": "自动化流程执行完成", "自定义Webhook": ""},
                {"消息内容": {"type": "text_edit"}},
                {
                    "消息内容": "推送给钉钉群机器人或通用 Webhook 的文本内容",
                    "自定义Webhook": "留空则使用系统设置中的钉钉 Webhook",
                },
            ),
            "default_timeout_sec": 30,
        },
        {
            "id": "builtin:sys.command",
            "tool_id": "builtin",
            "task_key": "sys.command",
            "class_name": "sys.command",
            "title": "运行自定义命令",
            "description": "在分身会话内执行一条 PowerShell 命令。",
            "category": "system",
            "config_file": None,
            "default_config": {"命令": "", "工作目录": ""},
            "saved_config": {},
            "fields": build_fields_schema(
                {"命令": "", "工作目录": ""},
                {"命令": {"type": "text_edit"}},
                {"命令": "在分身会话中执行的 PowerShell 命令", "工作目录": "留空默认项目根目录"},
            ),
            "default_timeout_sec": 600,
        },
    ]


def _nte_extra_nodes() -> list[dict[str, Any]]:
    return [
        {
            "id": "ok-nte:nte.start",
            "tool_id": "ok-nte",
            "task_key": "nte.start",
            "class_name": "NteStartStep",
            "title": "打开异环（进入大世界）",
            "description": "在分身中启动异环并确认 1920×1080 画面进入大世界。",
            "category": "lifecycle",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 420,
        },
        {
            "id": "ok-nte:nte.close",
            "tool_id": "ok-nte",
            "task_key": "nte.close",
            "class_name": "nte.close",
            "title": "关闭异环",
            "description": "安全关闭当前分身会话中的异环客户端进程（不触碰主桌面）。",
            "category": "lifecycle",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 60,
        },
        {
            "id": "ok-nte:nte.coffee_income_only",
            "tool_id": "ok-nte",
            "task_key": "nte.coffee_income_only",
            "class_name": "NteCoffeeStep",
            "title": "一咖舍（仅领取收益）",
            "description": "项目增强步骤：只打开一咖舍提取累计收益并核对营收报告，不补货不换商品。",
            "category": "custom",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 300,
        },
        {
            "id": "ok-nte:nte.activity_only",
            "tool_id": "ok-nte",
            "task_key": "nte.activity_only",
            "class_name": "NteActivityStep",
            "title": "领取活跃度（单步）",
            "description": "项目增强步骤：仅领取每日活跃度奖励并核对领取状态。",
            "category": "custom",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 300,
        },
        {
            "id": "ok-nte:nte.battle_pass_only",
            "tool_id": "ok-nte",
            "task_key": "nte.battle_pass_only",
            "class_name": "NteBattlePassStep",
            "title": "领取环期赏令（单步）",
            "description": "项目增强步骤：仅领取环期赏令任务及奖励。",
            "category": "custom",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 300,
        },
    ]


def _ap_extra_nodes() -> list[dict[str, Any]]:
    return [
        {
            "id": "ok-ap:ap.start",
            "tool_id": "ok-ap",
            "task_key": "ap.start",
            "class_name": "ApReadyTask",
            "title": "打开蓝色星原（进入大世界）",
            "description": "在分身中以 1920×1080 无边框启动蓝色星原，自动点击开始旅程并进入大世界。",
            "category": "lifecycle",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 420,
        },
        {
            "id": "ok-ap:ap.close",
            "tool_id": "ok-ap",
            "task_key": "ap.close",
            "class_name": "ap.close",
            "title": "关闭蓝色星原",
            "description": "安全关闭当前分身会话中的蓝色星原客户端进程。",
            "category": "lifecycle",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 60,
        },
        {
            "id": "ok-ap:ap.harvest_only",
            "tool_id": "ok-ap",
            "task_key": "ap.harvest_only",
            "class_name": "HomeDailyTask",
            "title": "仅领取家园产出",
            "description": "项目增强步骤：只执行家园建筑、牧场产出和奇波收取，不买种子。",
            "category": "custom",
            "config_file": str(OK_AP_CONFIGS_DIR / "HomeDailyTask.json"),
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 600,
        },
    ]


def _sp_extra_nodes() -> list[dict[str, Any]]:
    return [
        {
            "id": "ok-spa:sp.start",
            "tool_id": "ok-spa",
            "task_key": "sp.start",
            "class_name": "SpStartTask",
            "title": "打开白银之城（登录并进入游戏）",
            "description": "恢复或快速启动白银之城，点击登录画面并等待游戏就绪（简体中文、16:9）。登录、公告或更新界面无法识别时会超时退出。",
            "category": "lifecycle",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 420,
        },
        {
            "id": "ok-spa:sp.close",
            "tool_id": "ok-spa",
            "task_key": "sp.close",
            "class_name": "sp.close",
            "title": "关闭白银之城",
            "description": "安全关闭当前分身会话中的白银之城客户端进程（不触碰主桌面）。",
            "category": "lifecycle",
            "config_file": None,
            "default_config": {},
            "saved_config": {},
            "fields": [],
            "default_timeout_sec": 60,
        },
    ]


class CatalogService:
    def __init__(self) -> None:
        ensure_dirs()
        self._lock = threading.RLock()
        self._cache: dict[str, dict[str, Any]] = {}

    def _run_python_introspect(
        self,
        tool_id: str,
        python_exe: Path,
        working_dir: Path,
        script: Path,
        version_fn,
        timeout: int = 45,
    ) -> dict[str, Any]:
        cache_file = CATALOG_CACHE_DIR / f"{tool_id}.json"
        if not python_exe.is_file() or not (working_dir / "src" / "config.py").is_file():
            return {"version": "not-installed", "tasks": [], "errors": [f"{tool_id} 尚未安装"]}
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "PYTHONUSERBASE"}
        }
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONNOUSERSITE"] = "1"
        env["OK_DISABLE_PYAPPIFY"] = "1"
        proc = subprocess.run(
            [str(python_exe), "-B", str(script), str(working_dir), str(cache_file)],
            cwd=working_dir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0 or not cache_file.is_file():
            return {
                "version": version_fn(),
                "tasks": [],
                "errors": [f"{tool_id} 反射失败 (code={proc.returncode}): {proc.stderr[-500:]}"],
            }
        return json.loads(cache_file.read_text(encoding="utf-8"))

    def _run_introspect(self, tool_id: str) -> dict[str, Any]:
        if tool_id == "ok-ap":
            return self._run_python_introspect(
                "ok-ap",
                OK_AP_PYTHON,
                OK_AP_WORKING_DIR,
                BACKEND_DIR / "app" / "adapters" / "introspect_ap.py",
                _read_ap_version,
            )
        if tool_id == "ok-nte":
            return self._run_python_introspect(
                "ok-nte",
                OK_NTE_PYTHON,
                OK_NTE_WORKING_DIR,
                BACKEND_DIR / "app" / "adapters" / "introspect_nte.py",
                _read_nte_version,
            )
        if tool_id == "ok-spa":
            return self._run_python_introspect(
                "ok-spa",
                OK_SPA_PYTHON,
                OK_SPA_WORKING_DIR,
                BACKEND_DIR / "app" / "adapters" / "introspect_sp.py",
                _read_sp_version,
                timeout=120,
            )
        return {"version": "builtin", "tasks": [], "errors": []}

    def _to_node_templates(self, tool_id: str, raw: dict[str, Any]) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        if tool_id == "ok-nte":
            nodes.extend(_nte_extra_nodes())
        elif tool_id == "ok-ap":
            nodes.extend(_ap_extra_nodes())
        elif tool_id == "ok-spa":
            nodes.extend(_sp_extra_nodes())
        elif tool_id == "builtin":
            return _builtin_nodes()

        for item in raw.get("tasks", []):
            cls_name = item["class_name"]
            default_cfg = item.get("default_config") or {}
            saved_cfg = self._read_config_file(item.get("config_file"))
            fields = build_fields_schema(
                default_cfg,
                item.get("config_type"),
                item.get("config_description"),
                item.get("config_labels"),
            )
            timeout: int | None = 900
            if cls_name in ("AnomalyTask", "CommissionDailyTask"):
                timeout = 3600
            elif cls_name == "HomeMillTask":
                timeout = None
            elif cls_name == "HomeOrderTask":
                timeout = 600
            elif cls_name == "ElymsDailyGiftTask":
                timeout = 600
            elif cls_name == "FountainTask":
                timeout = 1400
            elif tool_id == "ok-spa":
                timeout = {
                    "AutoDailyTask": 1800,
                    "AutoEstateTask": 600,
                    "AutoCoffeeTask": 1800,
                    "AutoCardGameTask": 3600,
                }.get(cls_name, 1800)

            nodes.append(
                {
                    "id": f"{tool_id}:{cls_name}",
                    "tool_id": tool_id,
                    "task_key": cls_name,
                    "class_name": cls_name,
                    "module": item.get("module", ""),
                    "title": item.get("title") or cls_name,
                    "description": item.get("description") or "",
                    "group_name": item.get("group_name") or "",
                    "category": item.get("category") or "onetime",
                    "config_file": item.get("config_file"),
                    "default_config": default_cfg,
                    "saved_config": saved_cfg,
                    "fields": fields,
                    "default_timeout_sec": timeout,
                }
            )
        return nodes

    @staticmethod
    def _read_config_file(path_str: str | None) -> dict[str, Any]:
        if not path_str:
            return {}
        p = Path(path_str)
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8-sig"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _load_tool(self, tool_id: str, force: bool = False) -> dict[str, Any]:
        with self._lock:
            current_ver = (
                _read_nte_version()
                if tool_id == "ok-nte"
                else (
                    _read_ap_version()
                    if tool_id == "ok-ap"
                    else (_read_sp_version() if tool_id == "ok-spa" else "1.0")
                )
            )
            cache_file = CATALOG_CACHE_DIR / f"{tool_id}.json"

            raw: dict[str, Any] | None = None
            if not force and tool_id in self._cache and self._cache[tool_id].get("version") == current_ver:
                raw = self._cache[tool_id]
            elif not force and cache_file.is_file():
                try:
                    cached = json.loads(cache_file.read_text(encoding="utf-8"))
                    if tool_id == "ok-ap":
                        schema_matches = cached.get("schema") == AP_CATALOG_SCHEMA
                    elif tool_id == "ok-spa":
                        schema_matches = cached.get("schema") == SP_CATALOG_SCHEMA
                    else:
                        schema_matches = True
                    if schema_matches and cached.get("version") == current_ver and cached.get("tasks"):
                        raw = cached
                except Exception:
                    raw = None

            if raw is None:
                raw = self._run_introspect(tool_id)
                raw["version"] = current_ver
            self._cache[tool_id] = raw

            return {
                "tool_id": tool_id,
                "version": current_ver,
                "installed": current_ver != "not-installed",
                "errors": raw.get("errors", []),
                "nodes": self._to_node_templates(tool_id, raw),
            }

    def get_catalog(self, force: bool = False) -> dict[str, Any]:
        tools = [
            {
                "id": "ok-nte",
                "name": "异环 (OK-NTE)",
                "short_name": "异环",
                "color": "#6366f1",
                **self._load_tool("ok-nte", force=force),
            },
            {
                "id": "ok-ap",
                "name": "蓝色星原 (OK-AP)",
                "short_name": "蓝原",
                "color": "#0ea5e9",
                **self._load_tool("ok-ap", force=force),
            },
            {
                "id": "ok-spa",
                "name": "白银之城 (OK-SPA)",
                "short_name": "白银",
                "color": "#f59e0b",
                **self._load_tool("ok-spa", force=force),
            },
            {
                "id": "builtin",
                "name": "系统与流程控制",
                "short_name": "通用",
                "color": "#64748b",
                **self._load_tool("builtin", force=False),
            },
        ]
        all_nodes: list[dict[str, Any]] = []
        for t in tools:
            all_nodes.extend(t["nodes"])
        return {
            "tools": tools,
            "nodes": all_nodes,
            "legacy_map": {
                k: {"tool_id": v[0], "task_key": v[1], "overrides": v[2]}
                for k, v in LEGACY_TASK_MAP.items()
            },
        }

    def refresh_tool(self, tool_id: str) -> dict[str, Any]:
        return self._load_tool(tool_id, force=True)

    def find_node(self, tool_id: str | None, task_key: str) -> dict[str, Any] | None:
        if (not tool_id) and task_key in LEGACY_TASK_MAP:
            tool_id, task_key, _ = LEGACY_TASK_MAP[task_key]
        cat = self.get_catalog(force=False)
        for node in cat["nodes"]:
            if node["task_key"] == task_key and (not tool_id or node["tool_id"] == tool_id):
                return node
            if node["id"] == task_key:
                return node
        return None

    def get_task_config(self, tool_id: str, task_key: str) -> dict[str, Any]:
        node = self.find_node(tool_id, task_key)
        if not node:
            raise KeyError(f"未找到节点: {tool_id}:{task_key}")
        merged = dict(node.get("default_config") or {})
        saved = self._read_config_file(node.get("config_file"))
        merged.update(saved)
        return {
            "tool_id": tool_id,
            "task_key": task_key,
            "config_file": node.get("config_file"),
            "default_config": node.get("default_config") or {},
            "saved_config": saved,
            "effective_config": merged,
            "fields": node.get("fields") or [],
        }

    def save_task_config(self, tool_id: str, task_key: str, values: dict[str, Any]) -> dict[str, Any]:
        node = self.find_node(tool_id, task_key)
        if not node:
            raise KeyError(f"未找到节点: {tool_id}:{task_key}")
        cfg_file_str = node.get("config_file")
        if not cfg_file_str:
            raise ValueError(f"节点 {task_key} 没有对应的工具配置文件")
        cfg_file = Path(cfg_file_str)
        existing = self._read_config_file(cfg_file_str)
        merged = dict(node.get("default_config") or {})
        merged.update(existing)
        merged.update(values)

        cfg_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cfg_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=4), encoding="utf-8")
        tmp.replace(cfg_file)
        return self.get_task_config(tool_id, task_key)


catalog_service = CatalogService()
