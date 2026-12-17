"""Password gate for the web console, its API, and browser WebSockets."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import hashlib
import json
import secrets
import sys
import tempfile
import time
from collections import deque
from dataclasses import dataclass, field
from ipaddress import ip_address
from pathlib import Path
from urllib.parse import parse_qs

from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection, Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.paths import PLATFORM_DIR

AUTH_FILE = PLATFORM_DIR / "web-auth.json"
COOKIE_NAME = "mga_session"
SESSION_SECONDS = 12 * 60 * 60
MIN_PASSWORD_LENGTH = 7
MAX_PASSWORD_LENGTH = 128
LOGIN_TEMPLATE = Path(__file__).with_name("web_login.html")
FORM_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def read_state(path: Path) -> dict | None:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as temp:
        pending = Path(temp.name)
        try:
            json.dump(state, temp)
        except BaseException:
            temp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def password_hash(password: str, salt: bytes) -> str:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**17, r=8, p=1, maxmem=160 * 1024**2
    ).hex()


def new_password(password: str) -> dict:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(f"密码须为 {MIN_PASSWORD_LENGTH} 至 {MAX_PASSWORD_LENGTH} 个字符。")
    salt = secrets.token_bytes(16)
    return {"salt": salt.hex(), "password_hash": password_hash(password, salt)}


def matches_password(password: str, state: dict) -> bool:
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        return False
    try:
        return secrets.compare_digest(
            password_hash(password, bytes.fromhex(state["salt"])), state["password_hash"]
        )
    except (KeyError, TypeError, ValueError):
        return False


def login_page(state: dict | None, message: str = "", status: int = 200) -> HTMLResponse:
    title, action, fields = "登录控制台", "", ""
    if state is None:
        message = message or "登录配置暂不可读，请检查服务器。"
    elif state.get("password_hash"):
        action = "登录"
        fields = (
            '<label for="password">登录密码</label>'
            '<input id="password" name="password" type="password" autocomplete="current-password"'
            f' maxlength="{MAX_PASSWORD_LENGTH}" required autofocus>'
        )
    else:
        title, action = "设置登录密码", "设置密码并进入"
        limits = f'minlength="{MIN_PASSWORD_LENGTH}" maxlength="{MAX_PASSWORD_LENGTH}"'
        fields = (
            '<label for="password">新密码</label>'
            f'<input id="password" name="password" type="password" autocomplete="new-password" {limits} required autofocus>'
            '<label for="confirm">确认密码</label>'
            f'<input id="confirm" name="confirm" type="password" autocomplete="new-password" {limits} required>'
        )
        message = message or f"请设置一个 {MIN_PASSWORD_LENGTH} 至 {MAX_PASSWORD_LENGTH} 个字符的密码。"
    form = f'<form method="post" action="/login">{fields}<button>{action}</button></form>' if fields else ""
    html = (
        LOGIN_TEMPLATE.read_text(encoding="utf-8")
        .replace("{{title}}", title)
        .replace("{{message}}", f'<p role="status">{message}</p>' if message else "")
        .replace("{{form}}", form)
    )
    return HTMLResponse(html, status_code=status, headers=FORM_HEADERS)


@dataclass
class Session:
    password_hash: str
    expires: float
    revoked: asyncio.Event = field(default_factory=asyncio.Event)


class WebAuthMiddleware:
    def __init__(self, app: ASGIApp, auth_file: Path = AUTH_FILE) -> None:
        self.app = app
        self.auth_file = auth_file
        self.sessions: dict[str, Session] = {}
        self.attempts: deque[tuple[float, str]] = deque()
        self.verify_lock = asyncio.Lock()

    @staticmethod
    def secure(connection: HTTPConnection) -> bool:
        return connection.scope["scheme"] in {"https", "wss"}

    def trusted_transport(self, connection: HTTPConnection) -> bool:
        if self.secure(connection):
            return True
        server = connection.scope.get("server")
        if not server or not connection.client:
            return False
        try:
            local = ip_address(server[0])
            peer = ip_address(connection.client.host)
        except ValueError:
            return False
        return local.is_loopback and peer.is_loopback

    def same_origin(self, connection: HTTPConnection) -> bool:
        origin = connection.headers.get("origin")
        if origin is None:
            return True  # CLI clients still need a session cookie.
        scheme = "https" if self.secure(connection) else "http"
        return origin == f"{scheme}://{connection.url.netloc}"

    def forget(self, token: str) -> None:
        session = self.sessions.pop(token, None)
        if session:
            session.revoked.set()

    def active_session(self, token: str, state: dict | None) -> Session | None:
        session = self.sessions.get(token)
        if session and (
            session.expires <= time.monotonic()
            or state is None
            or session.password_hash != state.get("password_hash")
        ):
            self.forget(token)
            return None
        return session

    def start_session(self, request: Request, state: dict) -> RedirectResponse:
        for token in list(self.sessions):
            self.active_session(token, state)
        self.forget(request.cookies.get(COOKIE_NAME, ""))
        token = secrets.token_urlsafe(32)
        self.sessions[token] = Session(state["password_hash"], time.monotonic() + SESSION_SECONDS)
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            COOKIE_NAME, token, max_age=SESSION_SECONDS, httponly=True,
            secure=self.secure(request), samesite="strict",
        )
        return response

    def attempt_allowed(self, request: Request) -> bool:
        now = time.monotonic()
        while self.attempts and self.attempts[0][0] <= now - 60:
            self.attempts.popleft()
        client = request.client.host if request.client else ""
        if len(self.attempts) >= 24 or sum(peer == client for _, peer in self.attempts) >= 8:
            return False
        self.attempts.append((now, client))
        return True

    async def login(self, request: Request, state: dict | None, session: Session | None):
        def page(message: str = "", status: int = 200) -> HTMLResponse:
            return login_page(state, message, status)

        if request.method == "GET":
            if session:
                return RedirectResponse("/", status_code=303)
            return page(status=503 if state is None else 200)
        if state is None:
            return page(status=503)
        if not self.attempt_allowed(request):
            return page("尝试次数过多，请一分钟后再试。", 429)
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/x-www-form-urlencoded":
            return page("请通过登录页面提交。", 415)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                return page("提交内容过长。", 413)
            body.extend(chunk)
        try:
            values = parse_qs(body.decode("utf-8"), max_num_fields=2)
        except ValueError:
            return page("无法读取表单，请重新输入。", 400)

        password = values.get("password", [""])[0]
        async with self.verify_lock:
            state = read_state(self.auth_file)
            if state is None:
                return page(status=503)
            if not state.get("password_hash"):
                if not request.headers.get("origin"):
                    return page("请通过设置页面提交密码。", 403)
                if password != values.get("confirm", [""])[0]:
                    return page("两次输入的密码须一致。", 400)
                if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
                    return page(f"密码须为 {MIN_PASSWORD_LENGTH} 至 {MAX_PASSWORD_LENGTH} 个字符。", 400)
                new_state = await asyncio.to_thread(new_password, password)
                current = read_state(self.auth_file)
                if current != state:
                    state = current
                    return page("登录设置已变更，请重新打开页面。", 409)
                save_state(self.auth_file, new_state)
                return self.start_session(request, new_state)
            if await asyncio.to_thread(matches_password, password, state):
                if state == read_state(self.auth_file):
                    return self.start_session(request, state)
            state = read_state(self.auth_file)
            return page("密码错误，请重试。", 401)

    async def websocket(self, scope: Scope, receive: Receive, send: Send, token: str, session: Session) -> None:
        handler = asyncio.create_task(self.app(scope, receive, send))
        revoked = asyncio.create_task(session.revoked.wait())
        try:
            while self.active_session(token, read_state(self.auth_file)):
                done, _ = await asyncio.wait(
                    (handler, revoked), timeout=min(30, max(0, session.expires - time.monotonic())),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if handler in done:
                    await handler
                    return
                if revoked in done:
                    break
        finally:
            for task in (handler, revoked):
                task.cancel()
            await asyncio.gather(handler, revoked, return_exceptions=True)
        try:
            await send({"type": "websocket.close", "code": 1008})
        except (RuntimeError, OSError):
            pass

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        method = scope.get("method", "")
        connection = HTTPConnection(scope)
        token = connection.cookies.get(COOKIE_NAME, "")
        state = read_state(self.auth_file)
        transport_ok = self.trusted_transport(connection)
        session = self.active_session(token, state) if transport_ok else None

        if kind == "websocket":
            if session and self.same_origin(connection):
                await self.websocket(scope, receive, send, token, session)
            else:
                await send({"type": "websocket.close", "code": 1008})
            return

        async def no_store(message: dict) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        if path == "/healthz" and method == "GET":
            response = JSONResponse({"ok": True})
        elif not transport_ok:
            response = HTMLResponse(
                "请通过 HTTPS 打开控制台。", status_code=403, headers=FORM_HEADERS
            )
        elif method not in {"GET", "HEAD"} and not self.same_origin(connection):
            response = JSONResponse({"detail": "禁止跨站请求。"}, status_code=403)
        elif path == "/login" and method in {"GET", "POST"}:
            response = await self.login(Request(scope, receive), state, session)
        elif path == "/logout" and method == "POST":
            self.forget(token)
            response = RedirectResponse("/login", status_code=303)
            response.delete_cookie(COOKIE_NAME, httponly=True, secure=self.secure(connection), samesite="strict")
        elif session:
            await self.app(scope, receive, no_store)
            return
        elif path == "/api" or path.startswith(("/api/", "/assets/", "/ws/")):
            response = JSONResponse({"detail": "请登录后访问。"}, status_code=401)
        else:
            response = RedirectResponse("/login", status_code=303)
        await response(scope, receive, no_store)


def main() -> None:
    parser = argparse.ArgumentParser(description="管理 Web 控制台登录密码")
    parser.add_argument("action", choices=("set-password",))
    parser.parse_args()
    if not sys.stdin.isatty():
        parser.error("请在交互式终端中执行 set-password。")
    password = getpass.getpass("新密码: ")
    if password != getpass.getpass("确认密码: "):
        parser.error("两次密码不一致。")
    try:
        save_state(AUTH_FILE, new_password(password))
    except ValueError as exc:
        parser.error(str(exc))
    print("密码已保存。")


if __name__ == "__main__":
    main()
