from __future__ import annotations

import hashlib
import hmac
import secrets
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import Settings

COOKIE_NAME = "importdoc_session"
SESSION_SECONDS = 12 * 60 * 60
SESSION_LIMIT = 2048
LOGIN_ATTEMPTS = 8
LOGIN_WINDOW = 60
CLIENT_LIMIT = 1024
ACCESS_PATH = "/api/v1/access"
PUBLIC_ROUTES = {
    ("GET", "/api/v1/health"),
    ("GET", f"{ACCESS_PATH}/session"),
    ("POST", f"{ACCESS_PATH}/login"),
    ("POST", f"{ACCESS_PATH}/logout"),
}


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


def _response(body: dict, status: int = 200, *, retry_after: int | None = None) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return JSONResponse(body, status_code=status, headers=headers)


class Credentials(BaseModel):
    code: str = Field(max_length=256)


class AccessSessions:
    """Opaque sessions live in the API process and expire on restart."""

    def __init__(self, settings: Settings):
        code = settings.access_code.get_secret_value().strip()
        self.required = bool(code) or settings.require_login
        self.code_digest = _digest(code) if 16 <= len(code) <= 256 else None
        self.secure_cookie = settings.secure_session_cookie
        self.sessions: dict[bytes, float] = {}
        self.attempts: dict[str, tuple[int, float]] = {}

    def authenticated(self, request: Request) -> bool:
        if not self.required:
            return True
        token = request.cookies.get(COOKIE_NAME, "")
        if len(token) != 43:
            return False
        return self.sessions.get(_digest(token), 0) > time.monotonic()

    def login(self, request: Request, credentials: Credentials) -> Response:
        if not self.required:
            return _response({"authenticated": True})
        if self.code_digest is None:
            return _response({"detail": "Cổng đăng nhập đang chờ quản trị viên cấp mã sử dụng."}, 503)

        now = time.monotonic()
        client = request.client.host if request.client else "unknown"
        count, deadline = self.attempts.get(client, (0, now + LOGIN_WINDOW))
        if now >= deadline:
            count, deadline = 0, now + LOGIN_WINDOW
        if count >= LOGIN_ATTEMPTS:
            return _response(
                {"detail": "Bạn đã thử quá nhiều lần. Vui lòng đợi một chút rồi thử lại."},
                429,
                retry_after=max(1, int(deadline - now)),
            )
        if not hmac.compare_digest(_digest(credentials.code.strip()), self.code_digest):
            if client not in self.attempts and len(self.attempts) >= CLIENT_LIMIT:
                self.attempts.pop(next(iter(self.attempts)))
            self.attempts[client] = (count + 1, deadline)
            return _response({"detail": "Mã truy cập chưa đúng."}, 401)

        self.attempts.pop(client, None)
        self.revoke(request)
        self.sessions = {key: expires for key, expires in self.sessions.items() if expires > now}
        if len(self.sessions) >= SESSION_LIMIT:
            self.sessions.pop(next(iter(self.sessions)))
        token = secrets.token_urlsafe(32)
        self.sessions[_digest(token)] = now + SESSION_SECONDS
        response = _response({"authenticated": True})
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=SESSION_SECONDS,
            httponly=True,
            samesite="strict",
            secure=self.secure_cookie or request.url.scheme == "https",
        )
        return response

    def revoke(self, request: Request) -> None:
        token = request.cookies.get(COOKIE_NAME, "")
        if len(token) == 43:
            self.sessions.pop(_digest(token), None)


class AccessMiddleware:
    def __init__(self, app: ASGIApp, sessions: AccessSessions):
        self.app = app
        self.sessions = sessions

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self.sessions.required:
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}:
            await _response({"detail": "Yêu cầu đến từ một trang khác."}, 403)(scope, receive, send)
            return
        if (request.method, request.url.path) in PUBLIC_ROUTES or request.method == "OPTIONS":
            await self.app(scope, receive, send)
            return
        if not self.sessions.authenticated(request):
            await _response({"detail": "Vui lòng đăng nhập để sử dụng ImportDoc."}, 401)(scope, receive, send)
            return

        async def send_private(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_private)


def install_access_control(app: FastAPI, settings: Settings) -> None:
    sessions = AccessSessions(settings)
    app.add_middleware(AccessMiddleware, sessions=sessions)

    @app.get(f"{ACCESS_PATH}/session", include_in_schema=False)
    async def access_session(request: Request):
        return _response({
            "required": sessions.required,
            "configured": not sessions.required or sessions.code_digest is not None,
            "authenticated": sessions.authenticated(request),
        })

    @app.post(f"{ACCESS_PATH}/login", include_in_schema=False)
    async def login(request: Request, credentials: Credentials):
        return sessions.login(request, credentials)

    @app.post(f"{ACCESS_PATH}/logout", include_in_schema=False)
    async def logout(request: Request):
        sessions.revoke(request)
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.delete_cookie(
            COOKIE_NAME,
            httponly=True,
            samesite="strict",
            secure=sessions.secure_cookie or request.url.scheme == "https",
        )
        return response
