"""Entry point for running the Multi-Game Automation backend server on 0.0.0.0:18765."""

from __future__ import annotations

import sys
from ipaddress import ip_address
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
SERVER_LOG = PROJECT_ROOT / ".tools" / "platform" / "server.log"
SERVER_LOG.parent.mkdir(parents=True, exist_ok=True)

if sys.stdout is None or sys.stderr is None:
    _fh = SERVER_LOG.open("a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _fh
    if sys.stderr is None:
        sys.stderr = _fh

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import uvicorn  # noqa: E402
from app.core.paths import PLATFORM_DIR, SERVER_PORT  # noqa: E402


def trusted_proxy_ips() -> str:
    # Deployment-specific proxy addresses stay outside the repository.
    try:
        addresses = (PLATFORM_DIR / "web-proxy-ips.txt").read_text(encoding="ascii").split()
    except FileNotFoundError:
        addresses = []
    return ",".join(["127.0.0.1", *(str(ip_address(address)) for address in addresses)])


def main() -> None:
    from app.main import app

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=SERVER_PORT,
        forwarded_allow_ips=trusted_proxy_ips(),
        log_config=None if not getattr(sys.stdout, "isatty", lambda: False)() else uvicorn.config.LOGGING_CONFIG,
    )


if __name__ == "__main__":
    main()
