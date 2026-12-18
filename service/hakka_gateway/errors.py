"""The gateway's error handlers: every public error is a fixed code and one sentence (ADR-0016).

Unhandled exceptions are answered by `RequestLogMiddleware` with the gateway's
fixed 503; these handlers cover refusals, validation and routing errors, so no
FastAPI or Starlette default body (which can echo input or field locations) is
ever returned.
"""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from hakka_common.errors import ApiError, error_response

from . import admin
from .auth import refusal_for
from .error_catalog import error

HTTP_ERRORS = {404: error("not_found")[1:], 405: error("method_not_allowed")[1:]}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_request, failure: ApiError):
        headers = {"WWW-Authenticate": "Bearer"} if failure.status == 401 else None
        return error_response(failure.status, failure.code, failure.message, headers)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, _failure):
        # Only an administrator learns that an admin read was malformed.
        if admin.is_admin_path(request.url.path):
            refusal = await admin.refusal(request, request.headers.get("authorization"))
        else:
            refusal = await refusal_for(request)
        if refusal is not None:
            return await api_error(request, refusal)
        return error_response(*error("invalid_request"))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, failure: StarletteHTTPException):
        code, message = HTTP_ERRORS.get(failure.status_code, ("http_error", "The request could not be served."))
        return error_response(failure.status_code, code, message)
