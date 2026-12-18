"""JSON log lines with a per-HTTP-request id (the structured-logging standard).

One JSON object per line: ``ts`` (UTC), ``level``, ``logger``, ``layer``,
``message`` (a snake_case event name) and the event's fields. Exceptions carry
their type and stack locations, never their message: driver and provider
messages can quote credentials or user text (Morari's diagnostics rule).
User text, keys and tokens are never logged.
"""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import re
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_context: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("hakka_log_context", default={})
# color_message: uvicorn's own coloured copy of a line's message.
_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime", "color_message"}
_FIXED = frozenset({"ts", "level", "logger", "layer", "message"})
_PROTECTED = _FIXED | {"request_id"}
_MAX_VALUE = 300
_STRUCTURED = "_hakka_structured"
REQUEST_ID_HEADER = "x-request-id"
_REQUEST_ID = re.compile(r"[\w.:-]{1,128}", re.ASCII)


def stack_locations(error: BaseException | None) -> list[str]:
    """``file:line:function`` of each frame, innermost last; no source text, no values."""
    frames = []
    trace = error.__traceback__ if error is not None else None
    while trace is not None:
        code = trace.tb_frame.f_code
        frames.append(f"{Path(code.co_filename).name}:{trace.tb_lineno}:{code.co_name}")
        trace = trace.tb_next
    return frames[-16:]


class JsonFormatter(logging.Formatter):
    def __init__(self, layer: str):
        super().__init__()
        self.layer = layer

    def format(self, record: logging.LogRecord) -> str:
        data: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname, "logger": record.name, "layer": self.layer,
            "message": record.getMessage(),
        }
        data.update({k: v for k, v in _context.get().items() if k not in _FIXED})
        data.update({k: v for k, v in record.__dict__.items()
                     if k not in _RESERVED and k not in _PROTECTED and not k.startswith("_")})
        if record.exc_info and record.exc_info[1] is not None:
            data.setdefault("exc_type", type(record.exc_info[1]).__name__)
            data.setdefault("stack", stack_locations(record.exc_info[1]))
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=_json_default)


def _json_default(value: Any) -> str:
    if isinstance(value, bytes | bytearray):
        return f"<bytes:{len(value)}>"
    text = str(value)
    return text if len(text) <= _MAX_VALUE else text[:_MAX_VALUE] + "…"


def setup_logging(layer: str, level: str = "INFO") -> None:
    """Replace earlier structured handlers on the root logger with one JSON stdout handler."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _STRUCTURED, False):
            root.removeHandler(handler)
            handler.close()
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(layer))
    setattr(handler, _STRUCTURED, True)
    root.addHandler(handler)
    numeric = logging.getLevelName(level.upper())
    root.setLevel(numeric if isinstance(numeric, int) else logging.INFO)


def request_id() -> str | None:
    return _context.get().get("request_id")


def detached_task(coro, *, name: str) -> asyncio.Task:
    """Start a task that outlives the current request without carrying its log id."""
    token = _context.set({})
    try:
        return asyncio.create_task(coro, name=name)
    finally:
        _context.reset(token)


class RequestLogMiddleware:
    """Pure ASGI, so streamed responses pass through untouched.

    Each HTTP request gets an id (a plain incoming ``X-Request-Id``, else a new
    UUID), echoed in the response and attached to every line logged meanwhile.
    An unhandled exception is logged here, inside the id, as ``request_failed``
    and answered with ``failure`` (status, code, sentence). A response of 500 or
    more is logged as one ``http_error`` line.
    """

    def __init__(self, app, *, failure: tuple[int, str, str]):
        self.app = app
        self.failure = failure
        self.logger = logging.getLogger("hakka.http")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        given = next((value.decode("latin-1") for name, value in scope["headers"]
                      if name == REQUEST_ID_HEADER.encode()), "")
        current = given if _REQUEST_ID.fullmatch(given) else str(uuid.uuid4())
        token = _context.set({**_context.get(), "request_id": current})
        start, status = time.monotonic(), None

        async def tagged(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = {**message, "headers": [*message.get("headers", []),
                                                   (b"x-request-id", current.encode())]}
            await send(message)
        try:
            await self.app(scope, receive, tagged)
        except Exception as error:
            self.logger.error("request_failed", exc_info=error,
                              extra={"method": scope["method"], "path": scope["path"]})
            if status is None:
                await self._fail(tagged)
            # Once a response has started (a stream), the connection just ends.
        finally:
            if status is None or status >= 500:
                self.logger.error("http_error", extra={
                    "method": scope["method"], "path": scope["path"], "status": status or 500,
                    "duration_ms": int((time.monotonic() - start) * 1000)})
            _context.reset(token)

    async def _fail(self, send):
        status, code, message = self.failure
        body = json.dumps({"error": code, "message": message}, ensure_ascii=False).encode()
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})
