"""The test site's login (#19): password, then TOTP or a passkey; or a passkey alone.

The front nginx asks ``GET /guard/api/auth`` before every protected location (test front end, console,
API docs) and passes the device's public ID on to the test front end. Everything under ``/guard/`` is
public and holds only what logging in needs. See ``deploy/test-site/README.md`` (Login).
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import json
import logging
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

import httpx
import segno
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from starlette.exceptions import HTTPException as StarletteHTTPException
from webauthn.helpers import base64url_to_bytes, parse_client_data_json

from hakka_common.errors import error_response
from hakka_common.logs import RequestLogMiddleware

from . import passkeys as pk
from .client_ip import client_ip, ip_list, via_https
from .crypto import (check_password, matching_step, new_token, new_totp_secret, otpauth_url, token_hash, use_code)
from .limit import LoginLimit
from .settings import GuardSettings
from .store import Device, Store

logger = logging.getLogger("hakka_guard")

STATIC = Path(__file__).parent / "static"
STEP_PATH = "/guard/api/login"
ISSUER = "hakkaGPT V2 test"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
TOUCH_EVERY = 60
PASSWORDLESS_MAX = 1000
CLIENT_ERROR_NAMES = {"NotAllowedError", "InvalidStateError", "AbortError", "SecurityError", "NotSupportedError",
                      "UnknownError", "ConstraintError", "TypeError"}
CLIENT_ERROR_FLOWS = {"login", "passwordless", "enroll", "setup"}
CLIENT_ERRORS_PER_MINUTE = 100
MESSAGES = {
    "wrong_password": "The password is wrong.",  # gitleaks:allow (an error message)
    "wrong_code": "The code is wrong or was already used.",
    "wrong_setup": "The password or the setup code is wrong.",
    "no_second_step": "Login is not set up yet.",
    "second_step_expired": "This login step expired; enter the password again.",
    "locked": "Too many failed attempts; try again later.",
    "passkey_unavailable": "Passkeys work only at this site's own HTTPS address.",
    "passkey_failed": "The passkey was not accepted.",
    "enroll_expired": "This enrolment expired; start again.",
    "setup_closed": "Setup is already done.",
    "last_second_step": "This is the last way to log in; add another one first.",
    "login_required": "Log in first.",
    "not_found": "No such page.",
    "method_not_allowed": "This method is not allowed here.",
    "invalid_request": "The request is invalid.",
    "cross_site": "Cross-site requests are refused.",
    "server_error": "Something went wrong; try again.",
    "forbidden": "Not allowed.",
}
# The login step (request, event name) in progress in this task, for the lock line.
_attempt: contextvars.ContextVar[tuple[Request, str] | None] = contextvars.ContextVar("guard_attempt", default=None)
PAGE_POLICY = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
               "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def security_headers(https: bool) -> list[tuple[str, str]]:
    headers = [("Content-Security-Policy", "frame-ancestors 'none'; object-src 'none'; base-uri 'self'"),
               ("X-Frame-Options", "DENY"), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "same-origin")]
    if https:
        headers.append(("Strict-Transport-Security", "max-age=31536000"))
    return headers


def error(status: int, code: str, headers: dict | None = None) -> JSONResponse:
    """The V2 error shape (fixed code + one sentence), tagged with the code for the event line."""
    response = error_response(status, code, MESSAGES[code], headers=headers)
    response.guard_reason = code
    return response


def locked(seconds: int) -> JSONResponse:
    return error(429, "locked", headers={"Retry-After": str(seconds)})


@dataclass
class OpenStep:
    expires_at: float
    challenge: bytes | None = None


@dataclass
class Pending:
    """Something short-lived waiting for its second half: a TOTP key to confirm, a challenge to answer."""
    expires_at: float
    secret: str = ""
    challenge: bytes = b""
    owner: str = ""


@dataclass
class Memory:
    """Short-lived state, in memory only: a restart asks for the password again."""
    steps: dict[str, OpenStep] = field(default_factory=dict)
    passwordless: OrderedDict[bytes, float] = field(default_factory=OrderedDict)
    enrolments: dict[str, Pending] = field(default_factory=dict)
    setup_totp: dict[str, Pending] = field(default_factory=dict)
    setup_passkey: dict[str, Pending] = field(default_factory=dict)
    totp_replace: dict[str, Pending] = field(default_factory=dict)
    last_used: dict[str, float] = field(default_factory=dict)
    last_written: dict[str, float] = field(default_factory=dict)
    client_errors: list[float] = field(default_factory=list)
    # device -> (monotonic time of the next try, current delay) for ends the test front end refused
    retries: dict[str, tuple[float, float]] = field(default_factory=dict)

    def sweep(self, now: float) -> None:
        for table in (self.enrolments, self.setup_totp, self.setup_passkey, self.totp_replace):
            for key in [k for k, v in table.items() if v.expires_at <= now]:
                del table[key]
        for key in [k for k, v in self.steps.items() if v.expires_at <= now]:
            del self.steps[key]
        for key in [k for k, v in self.passwordless.items() if v <= now]:
            del self.passwordless[key]


async def _json(request: Request) -> dict:
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return body if isinstance(body, dict) else {}


def _text(body: dict, name: str, limit: int = 256) -> str:
    value = body.get(name)
    return value[:limit] if isinstance(value, str) else ""


def create_guard_app(settings: GuardSettings, *, now: Callable[[], float] = time.time,
                     hook_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """Build the guard. ``now`` and ``hook_transport`` are replaced only in tests."""
    store = Store(settings.database)
    allowed_peers = ip_list(settings.allowed_peers)
    trusted = ip_list(settings.trusted_proxies)
    site = pk.Site(origin=settings.origin, rp_id=settings.rp_id, rp_name=settings.rp_name)
    memory = Memory()

    def log_event(request: Request, message: str, result: str, reason: str | None = None, **extra) -> None:
        fields = {"result": result, "client_ip": getattr(request.state, "client_ip", ""),
                  "user_agent": (request.headers.get("user-agent") or "")[:300], **extra}
        if reason:
            fields["reason"] = reason
        device = getattr(request.state, "device_id", None)
        if device:
            fields["device_id"] = device
        logger.log(logging.WARNING if message == "login_locked" else logging.INFO, message, extra=fields)

    def on_lock(ip: str, seconds: int) -> None:
        """Once, when a lock starts: the address that was locked, and the step of this very request."""
        fields = {"result": "failure", "reason": "locked", "client_ip": ip, "lock_seconds": seconds}
        current = _attempt.get()
        if current is not None:
            request, event = current
            fields.update(during=event, user_agent=(request.headers.get("user-agent") or "")[:300])
        logger.warning("login_locked", extra=fields)

    limit = LoginLimit(store, settings.max_failures, settings.lock_seconds, now=now, on_lock=on_lock)

    def refused(ip: str, status: int, code: str) -> JSONResponse:
        """A failed attempt: counted; the answer is the lock when this one started it."""
        wait = limit.failed(ip)
        return locked(wait) if wait else error(status, code)

    def logged(event: str):
        """Exactly one event line per request, whatever branch returns; exceptions too."""
        def wrap(handler):
            @functools.wraps(handler)
            async def inner(request: Request, *args, **kwargs):
                token = _attempt.set((request, event))
                try:
                    response = await handler(request, *args, **kwargs)
                except Exception:
                    log_event(request, event, "failure", "exception")
                    raise
                finally:
                    _attempt.reset(token)
                result = getattr(response, "guard_result", None) or (
                    "success" if response.status_code < 400 else "failure")
                log_event(request, event, result, getattr(response, "guard_reason", None),
                          **getattr(response, "guard_extra", {}))
                return response
            return inner
        return wrap

    # --- devices (logged-in sessions) -----------------------------------------------------------------------------------
    def passkey_available(request: Request) -> bool:
        return request.state.https and f"https://{request.headers.get('host', '')}" == settings.origin

    def current_session(request: Request) -> Device | None:
        token = request.cookies.get(settings.cookie_name)
        if not token or len(token) > 200:
            return None
        session = store.device_by_token(token_hash(token))
        if session is None:
            return None
        moment = now()
        last = max(session.last_used_at, memory.last_used.get(session.id, 0.0))
        if (moment - session.created_at >= settings.session_absolute_seconds
                or moment - last >= settings.session_idle_seconds):
            store.end_devices([session.id], moment)
            return None
        memory.last_used[session.id] = moment
        if moment - memory.last_written.get(session.id, session.last_used_at) >= TOUCH_EVERY:
            store.touch_devices({session.id: moment})
            memory.last_written[session.id] = moment
        request.state.device_id = session.id
        return session

    def start_session(request: Request, response: Response, second_step: str) -> None:
        token = new_token()
        session_id = secrets.token_hex(8)
        store.add_device(session_id, token_hash(token), second_step, now(), request.headers.get("user-agent") or "",
                          request.state.client_ip)
        request.state.device_id = session_id
        response.set_cookie(settings.cookie_name, token, max_age=settings.session_absolute_seconds, path="/",
                            httponly=True, samesite="strict", secure=request.state.https)

    def clear_session_cookie(request: Request, response: Response) -> None:
        response.delete_cookie(settings.cookie_name, path="/", httponly=True, samesite="strict",
                               secure=request.state.https)

    def step_key(request: Request) -> str | None:
        token = request.cookies.get("hakka_guard_step")
        if not token or len(token) > 200:
            return None
        key = token_hash(token)
        step = memory.steps.get(key)
        return key if step is not None and step.expires_at > now() else None

    def finish_login(request: Request, key: str | None, second_step: str) -> JSONResponse:
        if key:
            memory.steps.pop(key, None)
        response = JSONResponse({"loggedIn": True})
        response.delete_cookie("hakka_guard_step", path=STEP_PATH, httponly=True, samesite="strict",
                               secure=request.state.https)
        start_session(request, response, second_step)
        return response

    async def deliver_ends(app: FastAPI) -> None:
        """Tell the test front end which logins ended, so it revokes their V2 users; kept until it answers."""
        if not settings.testui_hook_url:
            return
        clock = time.monotonic()
        for device_id in store.pending_ends():
            # A failing one waits (2 s doubling to 60 s) without holding up the others.
            next_at, previous = memory.retries.get(device_id, (0.0, 0.0))
            if next_at > clock:
                continue
            try:
                answer = await app.state.hook.post(settings.testui_hook_url, json={"device": device_id})
                delivered = answer.status_code // 100 == 2
                fields = {"status": answer.status_code}
            except httpx.HTTPError as failure:
                delivered, fields = False, {"exc_type": type(failure).__name__}
            if delivered:
                store.end_delivered(device_id)
                memory.retries.pop(device_id, None)
                try:
                    revoked = answer.json().get("revoked", 0)
                except ValueError:
                    revoked = None
                logger.info("login_end_delivered", extra={"device_id": device_id, "revoked_users": revoked})
                continue
            delay = min(60.0, max(2.0, previous * 2))
            memory.retries[device_id] = (clock + delay, delay)
            logger.error("login_end_undelivered", extra={"device_id": device_id, "retry_in_s": int(delay), **fields})
            if "exc_type" in fields:
                return  # the test front end is unreachable: the rest would fail the same way

    async def end_sessions(app: FastAPI, ids: list[str]) -> list[str]:
        ended = store.end_devices(ids, now())
        for sid in ended:
            memory.last_used.pop(sid, None)
            memory.last_written.pop(sid, None)
        if ended:
            async with app.state.deliver_lock:
                await deliver_ends(app)
        return ended

    async def housekeeping(app: FastAPI) -> None:
        """Every 2 s: hand ended logins (also from the host command line) to the test front end, whose
        revocation must start within seconds. Every 15 s: expiry, last-use writes, cleanup."""
        tick = 0
        while True:
            await asyncio.sleep(2)
            tick += 1
            if tick % 8:
                try:
                    if store.pending_ends():
                        async with app.state.deliver_lock:
                            await deliver_ends(app)
                except Exception as failure:
                    logger.error("guard_housekeeping_failed", exc_info=failure)
                continue
            try:
                moment = now()
                memory.sweep(moment)
                fresh = {sid: at for sid, at in memory.last_used.items()
                         if at > memory.last_written.get(sid, 0.0)}
                store.touch_devices(fresh)
                memory.last_written.update(fresh)
                expired = store.expired_devices(moment, settings.session_absolute_seconds,
                                                 settings.session_idle_seconds)
                if expired:
                    logger.info("sessions_expired", extra={"count": len(expired)})
                    await end_sessions(app, expired)
                else:
                    async with app.state.deliver_lock:
                        await deliver_ends(app)
                for device_id in store.drop_old_ends(moment - 24 * 3600):
                    logger.error("login_end_abandoned", extra={"device_id": device_id})
            except Exception as failure:  # keep the loop alive; the line carries type and stack, no message
                logger.error("guard_housekeeping_failed", exc_info=failure)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        token = settings.testui_hook_token.get_secret_value()
        app.state.hook = httpx.AsyncClient(transport=hook_transport, timeout=httpx.Timeout(5.0),
                                           headers={"Authorization": f"Bearer {token}"} if token else {})
        app.state.deliver_lock = asyncio.Lock()
        task = asyncio.create_task(housekeeping(app))
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            fresh = {sid: at for sid, at in memory.last_used.items() if at > memory.last_written.get(sid, 0.0)}
            store.touch_devices(fresh)
            await app.state.hook.aclose()
            store.close()

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.state.store, app.state.memory, app.state.settings = store, memory, settings

    @app.middleware("http")
    async def guard_layer(request: Request, call_next):
        peer = request.client.host if request.client else ""
        https = via_https(peer, request.headers.get("x-forwarded-proto"), trusted)
        request.state.https = https
        request.state.client_ip = client_ip(peer, request.headers.get("x-forwarded-for"), trusted)
        request.state.device_id = None
        if not allowed_peers(peer):
            response: Response = error(403, "forbidden")
        elif request.method not in SAFE_METHODS and cross_site_write(request, https):
            response = error(403, "cross_site")
        else:
            try:
                response = await call_next(request)
            except Exception as failure:
                logger.error("guard_request_failed", exc_info=failure, extra={"path": request.url.path})
                response = error(500, "server_error")
        for name, value in security_headers(https):
            if name == "Content-Security-Policy" and name in response.headers:
                response.headers.append(name, value)
            else:
                response.headers.setdefault(name, value)
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    # Added last, so outermost: the guard layer's own refusals carry a request id too.
    app.add_middleware(RequestLogMiddleware, failure=(500, "server_error", MESSAGES["server_error"]))

    def cross_site_write(request: Request, https: bool) -> bool:
        """A write another site could have started: wrong Origin, or no JSON (plain forms cannot send it)."""
        own = f"{'https' if https else 'http'}://{request.headers.get('host', '')}"
        sent = request.headers.get("origin")
        if sent is not None and sent != own:
            return True
        if sent is None and request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return True
        return not request.headers.get("content-type", "").startswith("application/json")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, failure: StarletteHTTPException):
        if failure.status_code == 405:
            return error(405, "method_not_allowed")
        return error(404, "not_found") if failure.status_code == 404 else error(400, "invalid_request")

    @app.exception_handler(Exception)
    async def unexpected(_request, failure: Exception):
        logger.error("guard_request_failed", exc_info=failure)
        return error(500, "server_error")

    # --- pages --------------------------------------------------------------------------------------
    def page(name: str) -> FileResponse:
        response = FileResponse(STATIC / name, media_type="text/html; charset=utf-8")
        response.headers["Content-Security-Policy"] = PAGE_POLICY
        return response

    @app.get("/guard/login", include_in_schema=False)
    async def login_page():
        return page("login.html")

    @app.get("/guard/settings", include_in_schema=False)
    async def settings_page(request: Request):
        if current_session(request) is None:
            return RedirectResponse("/guard/login?next=/guard/settings", status_code=303)
        return page("settings.html")

    @app.get("/guard", include_in_schema=False)
    @app.get("/guard/", include_in_schema=False)
    async def guard_root():
        return RedirectResponse("/guard/login", status_code=303)

    @app.get("/guard/static/{name}", include_in_schema=False)
    async def static_file(name: str):
        kinds = {"guard.css": "text/css; charset=utf-8", "guard.js": "text/javascript; charset=utf-8"}
        if name not in kinds:
            return error(404, "not_found")
        response = FileResponse(STATIC / name, media_type=kinds[name])
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/guard/health", include_in_schema=False)
    async def health():
        store.db.execute("SELECT 1").fetchone()
        return {"status": "ok"}

    # --- the nginx subrequest -----------------------------------------------------------------------
    @app.get("/guard/api/auth", include_in_schema=False)
    async def auth(request: Request):
        session = current_session(request)
        if session is None:
            return Response(status_code=401)
        return Response(status_code=204, headers={"X-Guard-Device": session.id})

    @app.api_route("/guard/api/denied", methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                   include_in_schema=False)
    async def denied(request: Request):
        """nginx's answer to a request its login check refused: pages go to the login page, the rest 401."""
        method = request.headers.get("x-original-method", "GET")
        if request.query_params.get("kind") != "page" or method not in ("GET", "HEAD"):
            return error(401, "login_required")
        if (request.headers.get("sec-fetch-mode") == "navigate"
                and request.headers.get("sec-fetch-site") in ("cross-site", "same-site")):
            # Opened from another site or a home-screen icon: the SameSite=Strict cookie was not sent.
            # Reload once from here (a same-site navigation); still no cookie then -> the login page.
            response = Response('<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0">'
                                '<title>hakkaGPT V2</title>', media_type="text/html; charset=utf-8")
            response.headers["Content-Security-Policy"] = PAGE_POLICY
            return response
        original = request.headers.get("x-original-uri", "/")
        if not original.startswith("/") or original.startswith("//"):
            original = "/"
        return Response(status_code=303, headers={"Location": "/guard/login?next=" + quote(original, safe="/")})

    @app.get("/guard/api/state")
    async def state(request: Request):
        steps = store.second_steps()
        return {"setupOpen": not any(steps.values()), "passkeyAvailable": passkey_available(request),
                "loggedIn": current_session(request) is not None}

    # --- password, then the second step -------------------------------------------------------------
    @app.post("/guard/api/login")
    @logged("login_password")
    async def password_step(request: Request):
        body = await _json(request)
        ip = request.state.client_ip
        if wait := limit.admit(ip):
            return locked(wait)
        steps = store.second_steps()
        if not any(steps.values()):  # before comparing: this answer must not tell whether it was right
            limit.refund(ip)
            return error(409, "no_second_step")
        if not check_password(_text(body, "password"), store.password_hash()):
            return refused(ip, 401, "wrong_password")
        limit.refund(ip)  # a right password alone neither adds nor clears
        token = new_token()
        memory.steps[token_hash(token)] = OpenStep(expires_at=now() + settings.second_step_seconds)
        response = JSONResponse({"secondStep": [name for name, on in steps.items() if on],
                                 "secondsLeft": settings.second_step_seconds,
                                 "passkeyAvailable": passkey_available(request)})
        response.set_cookie("hakka_guard_step", token, max_age=settings.second_step_seconds, path=STEP_PATH,
                            httponly=True, samesite="strict", secure=request.state.https)
        return response

    @app.post("/guard/api/login/totp")
    @logged("login_totp")
    async def totp_step(request: Request):
        body = await _json(request)
        ip = request.state.client_ip
        if wait := limit.admit(ip):
            return locked(wait)
        key = step_key(request)
        if key is None:
            limit.refund(ip)
            return error(401, "second_step_expired")
        code, moment = _text(body, "code", 32), now()
        new_step = store.use_totp(lambda secret, last: use_code(secret, last, code, moment))
        wait = limit.succeeded(ip) if new_step is not None else limit.failed(ip)
        if wait:
            return locked(wait)
        if new_step is None:
            return error(401, "wrong_code")
        return finish_login(request, key, "totp")

    @app.post("/guard/api/login/passkey/options")
    @logged("login_passkey")
    async def passkey_step_options(request: Request):
        if not passkey_available(request):
            return error(409, "passkey_unavailable")
        key = step_key(request)
        if key is None:
            return error(401, "second_step_expired")
        options, challenge = pk.login_options(site, store.passkeys(), "second-step")
        memory.steps[key].challenge = challenge
        response = Response(options, media_type="application/json")
        response.guard_result = "start"
        return response

    async def verify_passkey_answer(request: Request, challenge: bytes | None, credential: dict,
                                    use: pk.Use) -> tuple[bool, str | None]:
        if challenge is None or not isinstance(credential, dict):
            return False, None
        stored = store.passkey(credential.get("id", "") if isinstance(credential.get("id"), str) else "")
        if stored is None:
            return False, None
        counter = pk.verify_login(site, challenge, credential, stored, use)
        if counter is None or not store.advance_passkey(stored.id, stored.sign_count, counter, now()):
            return False, stored.short_id
        return True, stored.short_id

    @app.post("/guard/api/login/passkey")
    @logged("login_passkey")
    async def passkey_step(request: Request):
        body = await _json(request)
        ip = request.state.client_ip
        if wait := limit.admit(ip):
            return locked(wait)
        if not passkey_available(request):
            limit.refund(ip)
            return error(409, "passkey_unavailable")
        key = step_key(request)
        if key is None:
            limit.refund(ip)
            return error(401, "second_step_expired")
        challenge = memory.steps[key].challenge
        memory.steps[key].challenge = None  # one answer per challenge
        ok, passkey_id = await verify_passkey_answer(request, challenge, body.get("credential"), "second-step")
        wait = limit.succeeded(ip) if ok else limit.failed(ip)
        if wait:
            return locked(wait)
        if not ok:
            response = error(401, "passkey_failed")
        else:
            response = finish_login(request, key, "passkey")
        if passkey_id:
            response.guard_extra = {"passkey_id": passkey_id}
        return response

    @app.post("/guard/api/passwordless/options")
    @logged("login_passwordless")
    async def passwordless_options(request: Request):
        if not passkey_available(request):
            return error(409, "passkey_unavailable")
        options, challenge = pk.login_options(site, store.passkeys(), "alone")
        memory.sweep(now())
        while len(memory.passwordless) >= PASSWORDLESS_MAX:
            memory.passwordless.popitem(last=False)
        memory.passwordless[challenge] = now() + settings.second_step_seconds
        response = Response(options, media_type="application/json")
        response.guard_result = "start"
        return response

    def answered_challenge(credential) -> bytes | None:
        try:
            data = credential["response"]["clientDataJSON"]
            return parse_client_data_json(base64url_to_bytes(data)).challenge
        except Exception:  # any malformed answer is simply not a challenge we issued
            return None

    @app.post("/guard/api/passwordless")
    @logged("login_passwordless")
    async def passwordless(request: Request):
        body = await _json(request)
        ip = request.state.client_ip
        if wait := limit.admit(ip):
            return locked(wait)
        if not passkey_available(request):
            limit.refund(ip)
            return error(409, "passkey_unavailable")
        credential = body.get("credential")
        asked = answered_challenge(credential)
        expires = memory.passwordless.pop(asked, None) if asked else None
        challenge = asked if expires is not None and expires > now() else None
        ok, passkey_id = await verify_passkey_answer(request, challenge, credential, "alone")
        wait = limit.succeeded(ip) if ok else limit.failed(ip)
        if wait:
            return locked(wait)
        response = finish_login(request, None, "passkey") if ok else error(401, "passkey_failed")
        if passkey_id:
            response.guard_extra = {"passkey_id": passkey_id}
        return response

    # --- first setup with the host code (only while no second step exists) ------------------------
    def setup_checked(request: Request, body: dict) -> tuple[Response | None, str]:
        """admit -> setup still open -> code and password right. Returns (refusal, code hash)."""
        ip = request.state.client_ip
        if wait := limit.admit(ip):
            return locked(wait), ""
        if any(store.second_steps().values()):
            limit.refund(ip)
            return error(409, "setup_closed"), ""
        stored = store.enroll_code()
        code = _text(body, "setupCode", 64).strip()
        code_ok = bool(stored and code and secrets.compare_digest(token_hash(code), stored[0]) and stored[1] > now())
        password_ok = check_password(_text(body, "password"), store.password_hash())
        if not (code_ok and password_ok):
            return refused(ip, 401, "wrong_setup"), ""
        return None, stored[0]

    def qr_data_uri(secret: str) -> str:
        return segno.make(otpauth_url(secret, ISSUER, "owner"), error="m").svg_data_uri(scale=5, border=2)

    @app.post("/guard/api/setup/check")
    @logged("setup_check")
    async def setup_check(request: Request):
        refusal, _ = setup_checked(request, await _json(request))
        if refusal:
            return refusal
        limit.refund(request.state.client_ip)
        return JSONResponse({"ok": True, "passkeyAvailable": passkey_available(request)})

    @app.post("/guard/api/setup/totp/start")
    @logged("totp_enroll")
    async def setup_totp_start(request: Request):
        refusal, code_hash = setup_checked(request, await _json(request))
        if refusal:
            return refusal
        limit.refund(request.state.client_ip)
        secret = new_totp_secret()
        memory.setup_totp[code_hash] = Pending(expires_at=now() + settings.enroll_code_seconds, secret=secret)
        response = JSONResponse({"secret": secret, "qr": qr_data_uri(secret)})
        response.guard_result, response.guard_extra = "start", {"via": "host_code"}
        return response

    @app.post("/guard/api/setup/totp/confirm")
    @logged("totp_enroll")
    async def setup_totp_confirm(request: Request):
        body = await _json(request)
        refusal, code_hash = setup_checked(request, body)
        if refusal:
            return refusal
        ip = request.state.client_ip
        pending = memory.setup_totp.get(code_hash)
        if pending is None:
            limit.refund(ip)
            return error(410, "enroll_expired")
        secret = pending.secret
        step = matching_step(secret, _text(body, "code", 32), now())
        if step is None:
            return refused(ip, 400, "wrong_code")
        limit.refund(ip)
        store.set_totp(secret, last_step=step)  # the confirming code cannot log in
        store.clear_enroll_code()
        memory.setup_totp.pop(code_hash, None)
        response = JSONResponse({"enrolled": "totp"})
        response.guard_extra = {"via": "host_code"}
        return response

    @app.post("/guard/api/setup/passkey/options")
    @logged("passkey_enroll")
    async def setup_passkey_options(request: Request):
        body = await _json(request)
        if not passkey_available(request):
            return error(409, "passkey_unavailable")
        refusal, code_hash = setup_checked(request, body)
        if refusal:
            return refusal
        limit.refund(request.state.client_ip)
        options, challenge = pk.registration_options(site, store.user_handle(), store.passkeys())
        memory.setup_passkey[code_hash] = Pending(expires_at=now() + settings.second_step_seconds, challenge=challenge)
        response = Response(options, media_type="application/json")
        response.guard_result, response.guard_extra = "start", {"via": "host_code"}
        return response

    @app.post("/guard/api/setup/passkey")
    @logged("passkey_enroll")
    async def setup_passkey(request: Request):
        body = await _json(request)
        if not passkey_available(request):
            return error(409, "passkey_unavailable")
        refusal, code_hash = setup_checked(request, body)
        if refusal:
            return refusal
        limit.refund(request.state.client_ip)
        pending = memory.setup_passkey.pop(code_hash, None)
        if pending is None:
            return error(410, "enroll_expired")
        credential = body.get("credential")
        made = pk.verify_registration(site, pending.challenge, credential) if isinstance(credential, dict) else None
        if made is None:
            return error(400, "passkey_failed")
        short_id = store.add_passkey(made.id, made.public_key, made.sign_count, made.transports,
                                     request.headers.get("user-agent") or "", now())
        store.clear_enroll_code()
        response = JSONResponse({"enrolled": "passkey"})
        response.guard_extra = {"via": "host_code", "passkey_id": short_id}
        return response

    # --- logged in: devices, logout, passkeys, TOTP -----------------------------------------------
    @app.get("/guard/api/me")
    async def me(request: Request):
        session = current_session(request)
        if session is None:
            return error(401, "login_required")
        devices = [{"id": s.id, "current": s.id == session.id, "userAgent": s.user_agent,
                    "createdAt": s.created_at, "lastUsedAt": max(s.last_used_at, memory.last_used.get(s.id, 0.0)),
                    "secondStep": s.second_step, "ip": s.client_ip} for s in store.devices()]
        keys = [{"id": p.short_id, "userAgent": p.user_agent, "createdAt": p.created_at, "lastUsedAt": p.last_used_at}
                for p in store.passkeys()]
        return {"device": session.id, "devices": devices, "passkeys": keys, "totp": bool(store.totp()[0]),
                "passkeyAvailable": passkey_available(request)}

    @app.post("/guard/api/logout")
    @logged("logout")
    async def logout(request: Request):
        session = current_session(request)
        response = JSONResponse({"loggedOut": True})
        if session is not None:
            await end_sessions(request.app, [session.id])
        clear_session_cookie(request, response)
        return response

    @app.post("/guard/api/devices/{device_id}/revoke")
    @logged("device_revoke")
    async def revoke_device(request: Request, device_id: str):
        session = current_session(request)
        if session is None:
            return error(401, "login_required")
        ended = await end_sessions(request.app, [device_id[:32]])
        if not ended:
            return error(404, "not_found")
        response = JSONResponse({"revoked": device_id, "self": device_id == session.id})
        response.guard_extra = {"revoked_device": device_id}
        if device_id == session.id:
            clear_session_cookie(request, response)
        return response

    @app.post("/guard/api/passkeys/options")
    @logged("passkey_enroll")
    async def enrol_options(request: Request):
        session = current_session(request)
        if session is None:
            return error(401, "login_required")
        if not passkey_available(request):
            return error(409, "passkey_unavailable")
        options, challenge = pk.registration_options(site, store.user_handle(), store.passkeys())
        token = new_token()
        memory.enrolments[token_hash(token)] = Pending(expires_at=now() + settings.second_step_seconds,
                                                       challenge=challenge, owner=session.id)
        response = JSONResponse({"options": json.loads(options), "enrollToken": token})
        response.guard_result, response.guard_extra = "start", {"via": "settings"}
        return response

    @app.post("/guard/api/passkeys")
    @logged("passkey_enroll")
    async def enrol(request: Request):
        session = current_session(request)
        if session is None:
            return error(401, "login_required")
        if not passkey_available(request):
            return error(409, "passkey_unavailable")
        body = await _json(request)
        pending = memory.enrolments.pop(token_hash(_text(body, "enrollToken")), None)
        if pending is None or pending.owner != session.id or pending.expires_at <= now():
            return error(410, "enroll_expired")
        credential = body.get("credential")
        made = pk.verify_registration(site, pending.challenge, credential) if isinstance(credential, dict) else None
        if made is None:
            return error(400, "passkey_failed")
        if store.passkey(made.id) is not None:
            return error(400, "passkey_failed")
        short_id = store.add_passkey(made.id, made.public_key, made.sign_count, made.transports,
                                     request.headers.get("user-agent") or "", now())
        response = JSONResponse({"id": short_id})
        response.guard_extra = {"via": "settings", "passkey_id": short_id}
        return response

    @app.post("/guard/api/passkeys/{short_id}/delete")
    @logged("passkey_delete")
    async def delete_passkey(request: Request, short_id: str):
        session = current_session(request)
        if session is None:
            return error(401, "login_required")
        keys = store.passkeys()
        if not any(p.short_id == short_id for p in keys):
            return error(404, "not_found")
        if len(keys) == 1 and not store.totp()[0]:
            return error(409, "last_second_step")
        store.delete_passkey(short_id)
        response = JSONResponse({"deleted": short_id})
        response.guard_extra = {"passkey_id": short_id}
        return response

    @app.post("/guard/api/totp/start")
    @logged("totp_enroll")
    async def totp_start(request: Request):
        session = current_session(request)
        if session is None:
            return error(401, "login_required")
        body = await _json(request)
        ip = request.state.client_ip
        if wait := limit.admit(ip):
            return locked(wait)
        if not check_password(_text(body, "password"), store.password_hash()):
            return refused(ip, 400, "wrong_password")
        if store.totp()[0]:  # replacing: the current key's code too (and it is used up)
            code, moment = _text(body, "code", 32), now()
            if store.use_totp(lambda secret, last: use_code(secret, last, code, moment)) is None:
                return refused(ip, 400, "wrong_code")
        limit.refund(ip)
        secret = new_totp_secret()
        memory.totp_replace[session.id] = Pending(expires_at=now() + settings.enroll_code_seconds, secret=secret)
        response = JSONResponse({"secret": secret, "qr": qr_data_uri(secret)})
        response.guard_result, response.guard_extra = "start", {"via": "settings"}
        return response

    @app.post("/guard/api/totp/confirm")
    @logged("totp_enroll")
    async def totp_confirm(request: Request):
        session = current_session(request)
        if session is None:
            return error(401, "login_required")
        body = await _json(request)
        ip = request.state.client_ip
        if wait := limit.admit(ip):
            return locked(wait)
        pending = memory.totp_replace.get(session.id)
        if pending is None or pending.expires_at <= now():
            limit.refund(ip)
            return error(410, "enroll_expired")
        step = matching_step(pending.secret, _text(body, "code", 32), now())
        if step is None:
            return refused(ip, 400, "wrong_code")
        limit.refund(ip)
        store.set_totp(pending.secret, last_step=step)
        memory.totp_replace.pop(session.id, None)
        # A new key usually means the old one may be out: every other device logs in again.
        others = [s.id for s in store.devices() if s.id != session.id]
        await end_sessions(request.app, others)
        response = JSONResponse({"enrolled": "totp", "otherDevicesEnded": len(others)})
        response.guard_extra = {"via": "settings", "ended_devices": len(others)}
        return response

    @app.post("/guard/api/webauthn-error")
    async def client_error(request: Request):
        raw = await request.body()
        if len(raw) > 1024:
            return error(400, "invalid_request")
        moment = now()
        memory.client_errors = [t for t in memory.client_errors if t > moment - 60]
        if len(memory.client_errors) >= CLIENT_ERRORS_PER_MINUTE:
            return Response(status_code=204)
        memory.client_errors.append(moment)
        try:
            body = json.loads(raw) if raw else {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = {}
        body = body if isinstance(body, dict) else {}
        name = body.get("name") if body.get("name") in CLIENT_ERROR_NAMES else "other"
        flow = body.get("flow") if body.get("flow") in CLIENT_ERROR_FLOWS else "other"
        current_session(request)
        log_event(request, "webauthn_client_error", "failure", name, flow=flow)
        return Response(status_code=204)

    return app

