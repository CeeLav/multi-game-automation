"""Centralized filesystem paths for the Multi-Game Automation platform."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = PROJECT_ROOT / "backend"
FRONTEND_DIST_DIR = PROJECT_ROOT / "frontend" / "dist"
FLOWS_DIR = PROJECT_ROOT / "flows"
SCRIPTS_DIR = PROJECT_ROOT / "scripts"
APPS_DIR = PROJECT_ROOT / "apps"

TOOLS_DIR = PROJECT_ROOT / ".tools"
DOWNLOADS_DIR = TOOLS_DIR / "downloads"
FLOW_RUNS_DIR = TOOLS_DIR / "flow-runs"
PLATFORM_DIR = TOOLS_DIR / "platform"
CATALOG_CACHE_DIR = PLATFORM_DIR / "catalog-cache"
BACKUP_DIR = PLATFORM_DIR / "backups"
PLATFORM_DB = PLATFORM_DIR / "platform.db"
TOOL_REGISTRY_FILE = TOOLS_DIR / "tool_registry.json"

# Fixed non-versioned tool directories (per project rule)
OK_NTE_DIR = TOOLS_DIR / "OK-NTE"
OK_NTE_VENV_DIR = OK_NTE_DIR / "venv"
OK_NTE_PYTHON = OK_NTE_VENV_DIR / "Scripts" / "python.exe"
OK_NTE_WORKING_DIR = OK_NTE_DIR / "working"
OK_NTE_VERSION_FILE = OK_NTE_DIR / "version.json"
OK_NTE_CONFIGS_DIR = OK_NTE_WORKING_DIR / "configs"
OK_NTE_CUSTOM_TASKS_DIR = OK_NTE_WORKING_DIR / "ok_tasks"
OK_NTE_EXE = OK_NTE_DIR / "ok-nte.exe"  # legacy fallback only

OK_AP_DIR = TOOLS_DIR / "OK-AP"
OK_AP_APP_DIR = OK_AP_DIR / "ok-ap" / "data" / "apps" / "ok-ap"
OK_AP_PYTHON = OK_AP_APP_DIR / "python" / "python.exe"
OK_AP_WORKING_DIR = OK_AP_APP_DIR / "working"
OK_AP_CONFIGS_DIR = OK_AP_WORKING_DIR / "configs"

OK_SPA_DIR = TOOLS_DIR / "OK-SPA"
OK_SPA_VENV_DIR = OK_SPA_DIR / "venv"
OK_SPA_PYTHON = OK_SPA_VENV_DIR / "Scripts" / "python.exe"
OK_SPA_WORKING_DIR = OK_SPA_DIR / "working"
OK_SPA_VERSION_FILE = OK_SPA_DIR / "version.json"
OK_SPA_CONFIGS_DIR = OK_SPA_WORKING_DIR / "configs"

TWIN_HOST_DIR = TOOLS_DIR / "TwinRdpHost"
TWIN_HOST_EXE = TWIN_HOST_DIR / "TwinRdpHost.exe"
TWIN_STATE_DIR = PLATFORM_DIR / "twin"

SERVER_PORT = 18765
AGENT_PORT = 18766


def ensure_dirs() -> None:
    for d in (
        FLOWS_DIR,
        TOOLS_DIR,
        DOWNLOADS_DIR,
        FLOW_RUNS_DIR,
        PLATFORM_DIR,
        CATALOG_CACHE_DIR,
        BACKUP_DIR,
        TWIN_STATE_DIR,
    ):
        d.mkdir(parents=True, exist_ok=True)
