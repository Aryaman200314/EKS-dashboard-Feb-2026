"""Shared access boundary for HTML, JSON and websocket traffic."""

import base64
import binascii
import secrets

from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse

import config

HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}


def identify(header):
    if config.DEMO:
        return "demo"
    scheme, _, encoded = header.partition(" ")
    if scheme.lower() != "basic":
        return None
    try:
        user, _, password = base64.b64decode(encoded, validate=True).partition(b":")
    except (ValueError, binascii.Error):
        return None
    for name, expected in (("admin", config.ADMIN), ("viewer", config.VIEWER)):
        if (
            expected
            and user == name.encode()
            and secrets.compare_digest(password, expected.encode())
        ):
            return name
    return None


def origin_ok(conn):
    origin = conn.headers.get("origin")
    # Browser requests must be same origin. CLI clients can send an explicit intent header.
    if origin is None:
        return conn.headers.get("x-dashboard-request") == "1" and not conn.headers.get(
            "sec-fetch-site"
        )
    scheme = {"ws": "http", "wss": "https"}.get(conn.url.scheme, conn.url.scheme)
    return origin == f"{scheme}://{conn.headers.get('host')}"


class Access:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        websocket = scope["type"] == "websocket"
        if scope["type"] != "http" and not websocket:
            return await self.app(scope, receive, send)
        conn = HTTPConnection(scope)
        role = identify(conn.headers.get("authorization", ""))
        conn.state.role = role
        write = websocket or scope.get("method") not in {"GET", "HEAD", "OPTIONS"}
        if websocket and (role != "admin" or not origin_ok(conn)):
            return await send({"type": "websocket.close", "code": 1008})
        if not websocket and scope["path"] not in {"/healthz", "/readyz"}:
            error = None
            if not role:
                if config.ADMIN or config.VIEWER:
                    error = JSONResponse(
                        {"error": "Sign in required."},
                        401,
                        headers={
                            "WWW-Authenticate": 'Basic realm="EKS dashboard", charset="UTF-8"'
                        },
                    )
                else:
                    error = JSONResponse(
                        {"error": "Configure dashboard credentials before accessing inventory."},
                        503,
                    )
            elif write and (role != "admin" or not origin_ok(conn)):
                error = JSONResponse(
                    {"error": "Administrator and same-origin request required."}, 403
                )
            if error:
                error.headers.update(HEADERS)
                return await error(scope, receive, send)

        async def guarded_send(message):
            if message["type"] == "http.response.start":
                message["headers"].extend(
                    (key.lower().encode(), value.encode()) for key, value in HEADERS.items()
                )
            await send(message)

        await self.app(scope, receive, guarded_send)
