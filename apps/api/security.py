"""Security middleware (contract section 10): Host allowlist, bearer token, body limit, headers.

Pure ASGI so it covers HTTP and WebSocket alike and never buffers responses.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from app_core import token_matches

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

ALLOWED_HOSTS = frozenset({"127.0.0.1", "localhost"})
TOKEN_EXEMPT = frozenset({"/api/health", "/api/docs", "/api/openapi.json", "/api/docs/oauth2-redirect"})
MAX_BODY_BYTES = 64 * 1024
SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (
        b"content-security-policy",
        b"default-src 'self'; connect-src 'self' ws://127.0.0.1:* ws://localhost:*; img-src 'self' data:; "
        b"style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; script-src 'self' https://cdn.jsdelivr.net; "
        b"frame-ancestors 'none'",
    ),
]


def _header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            return str(value.decode("latin-1"))
    return None


def host_allowed(scope: Scope) -> bool:
    host = (_header(scope, b"host") or "").strip().lower()
    if host.startswith("["):
        return False
    return host.rsplit(":", 1)[0] in ALLOWED_HOSTS


async def send_error(send: Send, status: int, code: str, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})


class _BodyTooLarge(Exception):
    pass


class HostGuard:
    """Outermost: reject any Host other than 127.0.0.1/localhost (blocks DNS rebinding)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and not host_allowed(scope):
            if scope["type"] == "http":
                await send_error(send, 400, "bad_host", "Host header must be 127.0.0.1 or localhost")
            else:
                await send({"type": "websocket.close", "code": 1008, "reason": "bad host"})
            return
        await self.app(scope, receive, send)


class ApiGuard:
    """Bearer token on /api/* (except health and docs), request body limit, security headers."""

    def __init__(self, app: ASGIApp, token: str, max_body: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.token = token
        self.max_body = max_body

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)  # WebSocket checks its ?token= itself
            return
        path: str = scope["path"]
        if path.startswith("/api") and path not in TOKEN_EXEMPT and scope["method"] != "OPTIONS":
            auth = _header(scope, b"authorization") or ""
            presented = auth[7:] if auth[:7].lower() == "bearer " else None
            if not token_matches(self.token, presented):
                await send_error(send, 401, "unauthorized", "missing or invalid local token")
                return
        length = _header(scope, b"content-length")
        if length is not None and length.isdigit() and int(length) > self.max_body:
            await send_error(send, 413, "payload_too_large", f"request body exceeds {self.max_body} bytes")
            return

        received = 0
        started = False

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body:
                    raise _BodyTooLarge
            return message

        async def send_with_headers(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message["headers"] = [*message.get("headers", []), *SECURITY_HEADERS]
            await send(message)

        try:
            await self.app(scope, limited_receive, send_with_headers)
        except _BodyTooLarge:
            if not started:
                await send_error(send, 413, "payload_too_large", f"request body exceeds {self.max_body} bytes")
