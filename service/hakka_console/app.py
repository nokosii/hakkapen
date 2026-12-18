"""The console's own server: the built page and three fixed reads, with the administrator key held here.

Why a server-side holder (and not a key prompt in the page): an API key is a
server-side secret (ADR-0016) and an administrator key reads every user's
conversations. Held here, it never reaches a browser, JavaScript, storage or a
URL, so a page bug cannot leak it. Access to this server itself is the job of
the test site's protection (#19, login-guard); until then it listens on
loopback only.

The browser can reach only:

- `GET /console/` and the built files under `/console/`;
- `GET /console/api/sessions`, `GET /console/api/sessions/{id}` and
  `GET /console/api/sessions/{id}/messages`, each relayed to the gateway's
  matching `/api/v2/admin/...` read with the key added.

Nothing else is proxied: no other path, no other method, no stream and no
write. Query parameters are re-validated and only the known ones are passed on.
"""
import base64
import hashlib
import logging
import re
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from hakka_common.console_limits import (CURSOR_MAX_LENGTH, MESSAGES_DEFAULT, MESSAGES_MAX, SESSIONS_DEFAULT,
                                         SESSIONS_MAX)
from hakka_common.errors import USER_ID_PATTERN, error_response
from hakka_common.logs import RequestLogMiddleware, request_id

from .settings import ConsoleSettings

logger = logging.getLogger(__name__)

BASE = "/console"
UNAVAILABLE = (503, "console_unavailable", "The console cannot read data right now; retry later.")
# Gateway answers passed on as they are: fixed codes and one sentence, never content.
RELAYED = {401, 403, 404, 422}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}
CODE = re.compile(r"^[a-z_]{1,64}$")
INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.DOTALL)


def content_security_policy(index_html: str) -> str:
    """The page loads only its own files; no remote origin or framing.

    The one inline script (the official theme switch, applied before first
    paint) is allowed by its hash only, so no other inline script can run.
    """
    hashes = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()}'"
                      for body in INLINE_SCRIPT.findall(index_html))
    return (f"default-src 'self'; script-src 'self' {hashes}".rstrip() + "; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
            "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def create_console_app(settings: ConsoleSettings, *, gateway_transport: httpx.AsyncBaseTransport | None = None
                       ) -> FastAPI:
    """Build the console server. ``gateway_transport`` replaces the network only in tests."""

    @asynccontextmanager
    async def lifespan(app):
        app.state.gateway = httpx.AsyncClient(
            base_url=settings.gateway_url, transport=gateway_transport,
            headers={"Authorization": f"Bearer {settings.admin_key.get_secret_value()}"},
            timeout=httpx.Timeout(settings.read_timeout_seconds, connect=settings.connect_timeout_seconds))
        try:
            yield
        finally:
            await app.state.gateway.aclose()

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.add_middleware(RequestLogMiddleware, failure=UNAVAILABLE)
    index = settings.static_dir / "index.html"
    policy = content_security_policy(index.read_text(encoding="utf-8") if index.is_file() else "")

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        response.headers["Content-Security-Policy"] = policy
        if request.url.path.startswith(BASE + "/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _failure):
        return error_response(422, "invalid_request", "The request is invalid.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, failure: StarletteHTTPException):
        if failure.status_code == 404:
            return error_response(404, "not_found", "No such page.")
        if failure.status_code == 405:
            return error_response(405, "method_not_allowed", "This method is not allowed here.")
        return error_response(failure.status_code, "http_error", "The request could not be served.")

    async def relay(path: str, params: dict) -> Response:
        if not settings.admin_key.get_secret_value():
            logger.error("console_admin_key_missing")
            return error_response(*UNAVAILABLE)
        headers = {"X-Request-Id": request_id()} if request_id() else {}
        try:
            response = await app.state.gateway.get(
                "/api/v2/admin" + path, params={k: v for k, v in params.items() if v is not None}, headers=headers)
        except httpx.HTTPError as failure:
            logger.error("console_gateway_unreachable", extra={"exc_type": type(failure).__name__})
            return error_response(*UNAVAILABLE)
        if response.is_success:
            return Response(response.content, media_type="application/json")
        code = None
        try:
            body = response.json()
            code = body.get("error") if isinstance(body, dict) else None
        except ValueError:
            pass
        if response.status_code in RELAYED and isinstance(code, str) and CODE.fullmatch(code):
            if response.status_code in (401, 403):
                # The held key is missing, revoked or not an administrator key: a deployment fault.
                logger.error("console_admin_key_refused", extra={"status": response.status_code, "error": code})
            return error_response(response.status_code, code, body.get("message", "The request was refused."))
        logger.error("console_gateway_refused", extra={"status": response.status_code, "error": code})
        return error_response(*UNAVAILABLE)

    @app.get(BASE + "/api/sessions")
    async def sessions(user_id: Annotated[str | None, Query(pattern=USER_ID_PATTERN)] = None,
                       limit: Annotated[int, Query(ge=1, le=SESSIONS_MAX)] = SESSIONS_DEFAULT):
        return await relay("/sessions", {"user_id": user_id, "limit": limit})

    @app.get(BASE + "/api/sessions/{session_id}")
    async def session(session_id: UUID):
        return await relay(f"/sessions/{session_id}", {})

    @app.get(BASE + "/api/sessions/{session_id}/messages")
    async def messages(session_id: UUID,
                       cursor: Annotated[str | None, Query(max_length=CURSOR_MAX_LENGTH)] = None,
                       limit: Annotated[int, Query(ge=1, le=MESSAGES_MAX)] = MESSAGES_DEFAULT):
        return await relay(f"/sessions/{session_id}/messages", {"cursor": cursor, "limit": limit})

    @app.get(BASE + "/api/{rest:path}", include_in_schema=False)
    async def unknown_read(rest: str):
        return error_response(404, "not_found", "No such page.")

    @app.get("/", include_in_schema=False)
    async def root():
        return RedirectResponse(BASE + "/", status_code=307)

    @app.get(BASE, include_in_schema=False)
    async def bare():
        return RedirectResponse(BASE + "/", status_code=307)

    @app.get(BASE + "/", include_in_schema=False)
    async def page():
        if not index.is_file():
            return error_response(*UNAVAILABLE)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    if (settings.static_dir / "assets").is_dir():
        app.mount(BASE + "/assets", StaticFiles(directory=settings.static_dir / "assets"), name="assets")

    @app.get(BASE + "/{name}", include_in_schema=False)
    async def top_file(name: str):
        # Only plain files at the build's top level (icons); never a path out of it.
        target = settings.static_dir / name
        if "/" in name or name.startswith(".") or not target.is_file() or target.name == "index.html":
            return error_response(404, "not_found", "No such page.")
        return FileResponse(target)

    return app
