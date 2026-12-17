"""Unified Git-source download, version check, backup, and in-place upgrade for OK-NTE and OK-AP.

Both OK-NTE and OK-AP run from fixed non-versioned directories (.tools/OK-NTE and .tools/OK-AP)
using isolated Python environments + `working/` source trees updated directly via CNB/GitHub Git tags.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import psutil

from app.core.events import event_bus
from app.core.paths import (
    BACKUP_DIR,
    OK_AP_APP_DIR,
    OK_AP_CONFIGS_DIR,
    OK_AP_DIR,
    OK_AP_PYTHON,
    OK_AP_WORKING_DIR,
    OK_NTE_CONFIGS_DIR,
    OK_NTE_CUSTOM_TASKS_DIR,
    OK_NTE_DIR,
    OK_NTE_PYTHON,
    OK_NTE_VERSION_FILE,
    OK_NTE_WORKING_DIR,
    OK_SPA_CONFIGS_DIR,
    OK_SPA_DIR,
    OK_SPA_PYTHON,
    OK_SPA_VERSION_FILE,
    OK_SPA_WORKING_DIR,
    SCRIPTS_DIR,
    TOOL_REGISTRY_FILE,
    ensure_dirs,
)
from app.core.storage import storage, utc_now_iso
from app.services.catalog_service import (
    _read_ap_version,
    _read_nte_version,
    _read_sp_version,
    catalog_service,
)
from app.services.run_service import run_service

PIP_MIRROR = "https://pypi.tuna.tsinghua.edu.cn/simple"

TOOL_SPECS: dict[str, dict[str, Any]] = {
    "ok-nte": {
        "name": "异环 (OK-NTE)",
        "repo": "BnanZ0/ok-nte",
        "install_dir": OK_NTE_DIR,
        "working_dir": OK_NTE_WORKING_DIR,
        "configs_dir": OK_NTE_CONFIGS_DIR,
        "python_exe": OK_NTE_PYTHON,
        "cnb_git": "https://cnb.cool/BnanZ0/ok-nte-update.git",
        "global_git": "https://github.com/BnanZ0/ok-nte-update.git",
        "preserved_dirs": ("configs", "ok_tasks", "user_data"),
        "pip_args": ["--no-deps"],
    },
    "ok-ap": {
        "name": "蓝色星原 (OK-AP)",
        "repo": "longer-sausage/ok-ap",
        "install_dir": OK_AP_DIR,
        "working_dir": OK_AP_WORKING_DIR,
        "configs_dir": OK_AP_CONFIGS_DIR,
        "python_exe": OK_AP_PYTHON,
        "cnb_git": "https://cnb.cool/alicejump/ok-ap-update.git",
        "global_git": "https://github.com/AliceJump/ok-ap-update.git",
        "preserved_dirs": ("configs",),
        "pip_args": ["--no-deps"],
    },
    "ok-spa": {
        "name": "白银之城 (OK-SPA)",
        "repo": "yiboTvT/ok-spa",
        "install_dir": OK_SPA_DIR,
        "working_dir": OK_SPA_WORKING_DIR,
        "configs_dir": OK_SPA_CONFIGS_DIR,
        "python_exe": OK_SPA_PYTHON,
        "cnb_git": None,
        "global_git": "https://github.com/yiboTvT/ok-spa.git",
        "preserved_dirs": ("configs", "reports", "ok_tasks"),
        "pip_args": ["--no-deps"],
    },
}


def _resolve_proxy() -> str | None:
    settings = storage.get_settings()
    mode = settings.get("proxy_mode", "system")
    if mode == "direct":
        return None
    if mode == "custom":
        url = (settings.get("proxy_url") or "").strip()
        return url or None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings",
        ) as key:
            enabled, _ = winreg.QueryValueEx(key, "ProxyEnable")
            if enabled:
                srv, _ = winreg.QueryValueEx(key, "ProxyServer")
                srv = str(srv).strip()
                if srv:
                    if "=" in srv:
                        for part in srv.split(";"):
                            if part.lower().startswith("https=") or part.lower().startswith("http="):
                                srv = part.split("=", 1)[1]
                                break
                    if not srv.startswith("http"):
                        srv = f"http://{srv}"
                    return srv
    except Exception:
        pass
    # "system" means follow the Windows proxy only.  Falling back to the
    # default custom proxy URL here would break every download on machines
    # without a local proxy (the UI default is 127.0.0.1:7890).
    return None


def _http_client(timeout: float = 20.0) -> httpx.Client:
    proxy = _resolve_proxy()
    kwargs: dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": True,
        "headers": {"User-Agent": "MultiGameAutomation/1.0", "Accept": "application/vnd.github+json"},
    }
    if proxy:
        kwargs["proxy"] = proxy
    else:
        kwargs["trust_env"] = False
    return httpx.Client(**kwargs)


def _read_registry() -> dict[str, Any]:
    if TOOL_REGISTRY_FILE.is_file():
        try:
            return json.loads(TOOL_REGISTRY_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def _write_registry(data: dict[str, Any]) -> None:
    TOOL_REGISTRY_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = TOOL_REGISTRY_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(TOOL_REGISTRY_FILE)


def _file_hash(path: Path) -> str:
    if not path.is_file():
        return ""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _ver_tuple(ver: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", ver or "")
    return tuple(int(n) for n in nums) if nums else (0,)


def _latest_git_tag(git_url: str, use_proxy: bool = False) -> str | None:
    env = os.environ.copy()
    if use_proxy:
        proxy = _resolve_proxy()
        if proxy:
            env["HTTPS_PROXY"] = proxy
            env["HTTP_PROXY"] = proxy
    proc = subprocess.run(
        ["git", "ls-remote", "--tags", "--sort=-v:refname", git_url],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and not parts[1].endswith("^{}"):
            tag = parts[1].replace("refs/tags/", "").strip()
            if (
                tag
                and re.match(r"^v?\d+\.\d+", tag)
                and not re.search(r"(?i)alpha|beta|rc|pre|dev|nightly", tag)
            ):
                return tag
    return None


def _tool_is_busy(tool_id: str) -> bool:
    if run_service.active_run_id:
        return True
    py_parent = str(TOOL_SPECS[tool_id]["python_exe"].parent).lower()
    for p in psutil.process_iter(["name", "exe", "cmdline"]):
        nm = (p.info.get("name") or "").lower()
        exe = (p.info.get("exe") or "").lower()
        if tool_id == "ok-nte" and nm == "ok-nte.exe":
            return True
        if py_parent and py_parent in exe:
            if tool_id == "ok-spa":
                cmdline = [str(part) for part in (p.info.get("cmdline") or [])]
                if any("sp_quick_launch.py" in part for part in cmdline):
                    continue
            return True
    return False


class ToolUpdaterService:
    def __init__(self) -> None:
        ensure_dirs()
        self._lock = threading.Lock()
        self._active_jobs: dict[str, dict[str, Any]] = {}

    def _local_info(self, tool_id: str) -> dict[str, Any]:
        spec = TOOL_SPECS[tool_id]
        reg = _read_registry().get(tool_id) or {}
        py_exe: Path = spec["python_exe"]
        work_dir: Path = spec["working_dir"]
        installed = py_exe.is_file() and (work_dir / "main.py").is_file()
        if tool_id == "ok-nte":
            ver = _read_nte_version()
        elif tool_id == "ok-ap":
            ver = _read_ap_version()
        else:
            ver = _read_sp_version()
        latest = reg.get("latest_version")
        return {
            "id": tool_id,
            "name": spec["name"],
            "repo": spec["repo"],
            "install_dir": str(spec["install_dir"]),
            "installed": installed,
            "current_version": ver,
            "latest_version": latest,
            "release_notes": reg.get("release_notes", ""),
            "release_url": reg.get("release_url", f"https://github.com/{spec['repo']}/releases"),
            "published_at": reg.get("published_at"),
            "last_checked_at": reg.get("last_checked_at"),
            "last_upgraded_at": reg.get("last_upgraded_at"),
            "update_available": bool(latest and installed and _ver_tuple(latest) > _ver_tuple(ver)),
            "active_job": self._active_jobs.get(tool_id),
        }

    def list_tools(self) -> list[dict[str, Any]]:
        return [self._local_info("ok-nte"), self._local_info("ok-ap"), self._local_info("ok-spa")]

    def check_update(self, tool_id: str) -> dict[str, Any]:
        if tool_id not in TOOL_SPECS:
            raise KeyError(f"未知工具: {tool_id}")
        spec = TOOL_SPECS[tool_id]

        # 1. Primary: fast CNB Git tag lookup (matches PyAppify update channel)
        git_ver = _latest_git_tag(spec["cnb_git"], use_proxy=False) if spec.get("cnb_git") else None
        if not git_ver and spec.get("global_git"):
            git_ver = _latest_git_tag(spec["global_git"], use_proxy=True)

        # 2. Supplementary: fetch release notes & URL from GitHub Releases (best effort)
        gh_ver = None
        release_notes = ""
        release_url = f"https://github.com/{spec['repo']}/releases"
        published_at = None
        try:
            with _http_client(timeout=15.0) as client:
                resp = client.get(f"https://api.github.com/repos/{spec['repo']}/releases/latest")
                if resp.status_code == 200:
                    rel = resp.json()
                    gh_ver = str(rel.get("tag_name") or "").strip()
                    release_notes = str(rel.get("body") or "")[:4000]
                    release_url = str(rel.get("html_url") or release_url)
                    published_at = rel.get("published_at")
        except Exception:
            pass

        candidates = [v for v in (git_ver, gh_ver) if v]
        if not candidates:
            raise RuntimeError("检查更新失败：无法连接 CNB 镜像与 GitHub，请检查网络或代理设置。")
        latest_ver = max(candidates, key=_ver_tuple)
        if not release_notes:
            source = spec.get("cnb_git") or spec.get("global_git")
            release_notes = f"通过 Git 更新源 ({source}) 检测到最新版本 {latest_ver}。"

        reg = _read_registry()
        entry = reg.get(tool_id) or {}
        entry.update(
            latest_version=latest_ver,
            release_notes=release_notes,
            release_url=release_url,
            published_at=published_at,
            last_checked_at=utc_now_iso(),
        )
        reg[tool_id] = entry
        _write_registry(reg)
        info = self._local_info(tool_id)
        event_bus.emit_sync("tool.updated", info)
        return info

    def start_upgrade(self, tool_id: str, target_version: str | None = None) -> dict[str, Any]:
        if tool_id not in TOOL_SPECS:
            raise KeyError(f"未知工具: {tool_id}")
        with self._lock:
            cur = self._active_jobs.get(tool_id)
            if cur and cur["status"] == "running":
                raise RuntimeError(f"{tool_id} 正在执行下载/升级任务。")
            if _tool_is_busy(tool_id):
                raise RuntimeError("当前有自动化任务或工具进程正在运行，请停止后再升级。")

            job = {
                "id": f"job-{uuid4().hex[:8]}",
                "tool_id": tool_id,
                "action": "upgrade",
                "target_version": target_version,
                "status": "running",
                "stage": "checking",
                "progress": 5.0,
                "message": "正在检查 Git 最新版本标签...",
                "started_at": utc_now_iso(),
                "finished_at": None,
                "error": None,
            }
            self._active_jobs[tool_id] = job
            storage.save_tool_job(job)

        event_bus.emit_sync("tool.progress", job)
        threading.Thread(target=self._run_upgrade_job, args=(tool_id, job), daemon=True).start()
        return job

    def _emit_progress(self, job: dict[str, Any], stage: str, progress: float, message: str) -> None:
        job.update(stage=stage, progress=round(progress, 1), message=message)
        storage.save_tool_job(job)
        event_bus.emit_sync("tool.progress", dict(job))

    def _ensure_venv(self, tool_id: str, job: dict[str, Any]) -> Path:
        spec = TOOL_SPECS[tool_id]
        py_exe: Path = spec["python_exe"]
        if py_exe.is_file():
            return py_exe
        if tool_id in ("ok-nte", "ok-spa"):
            self._emit_progress(job, "env", 15.0, "正在创建独立 Python 虚拟环境...")
            py_exe.parents[1].parent.mkdir(parents=True, exist_ok=True)
            venv_dir = py_exe.parents[1]
            proc = subprocess.run(
                [sys.executable, "-m", "venv", str(venv_dir)],
                capture_output=True,
                text=True,
                timeout=120,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not py_exe.is_file():
                raise RuntimeError(f"创建虚拟环境失败：{proc.stderr[-300:]}")
            return py_exe
        raise RuntimeError(f"未找到 {tool_id} 的独立 Python 运行环境：{py_exe}")

    def _upgrade_git_source(self, tool_id: str, job: dict[str, Any]) -> str:
        spec = TOOL_SPECS[tool_id]
        info = self.check_update(tool_id)
        target_ver = job.get("target_version") or info.get("latest_version")
        if not target_ver:
            raise RuntimeError(f"未能获取 {tool_id} 最新版本标签。")
        job["target_version"] = target_ver

        py_exe = self._ensure_venv(tool_id, job)
        working_dir: Path = spec["working_dir"]
        preserved: tuple[str, ...] = spec["preserved_dirs"]
        old_req_hash = _file_hash(working_dir / "requirements.txt")

        # 1. Backup user configs & custom tasks
        self._emit_progress(job, "backing_up", 20.0, "备份现有配置与自定义任务...")
        backup_root = BACKUP_DIR / f"{tool_id}-{job['id']}"
        backup_root.mkdir(parents=True, exist_ok=True)
        for sub in preserved:
            src = working_dir / sub
            if src.is_dir():
                shutil.copytree(src, backup_root / sub, dirs_exist_ok=True)

        # 2. Shallow git clone target tag (CNB first, GitHub fallback)
        stage_repo = BACKUP_DIR / f"stage-{tool_id}-{job['id']}"
        if stage_repo.exists():
            shutil.rmtree(stage_repo)

        cloned = False
        last_err = ""
        for git_url in (spec.get("cnb_git"), spec.get("global_git")):
            if not git_url:
                continue
            self._emit_progress(job, "downloading", 40.0, f"正在通过 Git 拉取 {target_ver} ({git_url})...")
            env = os.environ.copy()
            if "github.com" in git_url:
                proxy = _resolve_proxy()
                if proxy:
                    env["HTTPS_PROXY"] = proxy
                    env["HTTP_PROXY"] = proxy
            proc = subprocess.run(
                ["git", "clone", "--quiet", "--depth", "1", "--branch", target_ver, git_url, str(stage_repo)],
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0:
                cloned = True
                break
            last_err = proc.stderr[-400:]
            shutil.rmtree(stage_repo, ignore_errors=True)

        if not cloned:
            raise RuntimeError(f"Git 拉取 {tool_id} {target_ver} 失败：{last_err}")

        skip_names = {".git", "logs", "screenshots", "cache", *preserved}
        try:
            self._emit_progress(job, "extracting", 68.0, f"正在原地更新 {working_dir}（保留全部用户配置）...")
            working_dir.mkdir(parents=True, exist_ok=True)
            for item in stage_repo.iterdir():
                if item.name in skip_names:
                    continue
                dest = working_dir / item.name
                if dest.is_dir():
                    shutil.rmtree(dest)
                elif dest.exists():
                    dest.unlink()
                shutil.move(str(item), str(dest))

            # Restore preserved dirs
            for sub in preserved:
                bsub = backup_root / sub
                if bsub.is_dir():
                    shutil.copytree(bsub, working_dir / sub, dirs_exist_ok=True)

            # Ensure ElymsDailyGiftTask stays synced for OK-NTE
            if tool_id == "ok-nte":
                elyms = SCRIPTS_DIR / "ElymsDailyGiftTask.py"
                if elyms.is_file():
                    OK_NTE_CUSTOM_TASKS_DIR.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(elyms, OK_NTE_CUSTOM_TASKS_DIR / "ElymsDailyGiftTask.py")

            # 3. Sync Python dependencies if requirements.txt changed or newly installed
            new_req = working_dir / "requirements.txt"
            new_req_hash = _file_hash(new_req)
            if new_req.is_file() and new_req_hash != old_req_hash:
                self._emit_progress(job, "dependencies", 80.0, "检测到 requirements.txt 变更，正在增量同步依赖...")
                pip_cmd = [
                    str(py_exe),
                    "-m",
                    "pip",
                    "install",
                    *spec.get("pip_args", []),
                    "-i",
                    PIP_MIRROR,
                    "-r",
                    str(new_req),
                    "--quiet",
                ]
                proc = subprocess.run(
                    pip_cmd,
                    cwd=working_dir,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=600,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if proc.returncode != 0:
                    raise RuntimeError(f"同步 Python 依赖失败：{proc.stderr[-400:]}")

            # 4. Update local version metadata
            if tool_id == "ok-nte":
                meta = {
                    "name": "ok-nte",
                    "mode": "git-source",
                    "current_version": target_ver,
                    "git_url": spec["cnb_git"],
                    "global_git_url": spec["global_git"],
                    "updated_at": utc_now_iso(),
                }
                OK_NTE_VERSION_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            elif tool_id == "ok-spa":
                meta = {
                    "name": "ok-spa",
                    "mode": "git-source",
                    "current_version": target_ver,
                    "git_url": spec["global_git"],
                    "updated_at": utc_now_iso(),
                }
                OK_SPA_VERSION_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            elif tool_id == "ok-ap":
                aj = OK_AP_APP_DIR / "app.json"
                if aj.is_file():
                    data = json.loads(aj.read_text(encoding="utf-8"))
                    data["current_version"] = target_ver
                    aj.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            for sub in preserved:
                bsub = backup_root / sub
                if bsub.is_dir():
                    shutil.copytree(bsub, working_dir / sub, dirs_exist_ok=True)
            raise
        finally:
            shutil.rmtree(stage_repo, ignore_errors=True)

        return str(target_ver)

    def _run_upgrade_job(self, tool_id: str, job: dict[str, Any]) -> None:
        try:
            new_ver = self._upgrade_git_source(tool_id, job)
            self._emit_progress(job, "refreshing_catalog", 94.0, "升级完成，正在重新扫描全部功能节点...")
            catalog_service.refresh_tool(tool_id)

            reg = _read_registry()
            entry = reg.get(tool_id) or {}
            entry["current_version"] = new_ver
            entry["last_upgraded_at"] = utc_now_iso()
            reg[tool_id] = entry
            _write_registry(reg)

            job.update(
                status="completed",
                stage="completed",
                progress=100.0,
                target_version=new_ver,
                message=f"已通过 Git 原地升级到 {new_ver}，全量节点目录已刷新。",
                finished_at=utc_now_iso(),
            )
            storage.save_tool_job(job)
            event_bus.emit_sync("tool.progress", dict(job))
            event_bus.emit_sync("tool.updated", self._local_info(tool_id))
            event_bus.emit_sync("catalog.updated", {"tool_id": tool_id, "version": new_ver})
        except Exception as exc:
            job.update(
                status="failed",
                stage="failed",
                message=f"升级失败：{exc}",
                error=str(exc),
                finished_at=utc_now_iso(),
            )
            storage.save_tool_job(job)
            event_bus.emit_sync("tool.progress", dict(job))


tool_updater = ToolUpdaterService()
