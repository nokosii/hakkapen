"""Read-only administrator reads for the monitoring console (#16, Spec #7 V2-ADMIN).

Only an administrator API key (`hakka_gateway.cli issue --admin`) is admitted:

- no credential, or an unknown or revoked key: 401 `invalid_api_key`;
- an ordinary API key or a user token: 403 `admin_key_required`.

Every route is a GET that relays one explicit read of the Agent Service's
`/internal/console/*`. There is no write, no stream and no arbitrary-path
proxy; adding one is a new decision (Morari ADR-0010 boundary, kept here).
Responses are `Cache-Control: no-store`.
"""
from typing import Annotated, Awaitable, Callable
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response

from hakka_common.console_limits import (CURSOR_MAX_LENGTH, MESSAGES_DEFAULT, MESSAGES_MAX, SESSIONS_DEFAULT,
                                         SESSIONS_MAX)
from hakka_common.errors import ApiError, USER_ID_PATTERN

from . import keys, tokens
from .auth import INVALID_KEY, bearer
from .error_catalog import AS_ADMIN, documented, error
from .schemas import EXAMPLE_CURSOR, EXAMPLE_SESSION, AdminMessagePage, AdminSessionPage, AdminSessionSummary

PREFIX = "/api/v2/admin"
ADMIN_REQUIRED = error("admin_key_required")
NO_STORE = {"Cache-Control": "no-store"}


async def refusal(request: Request, authorization: str | None) -> ApiError | None:
    """The refusal for this credential, or None for a live administrator key."""
    credential = bearer(authorization)
    if credential is None:
        return ApiError(*INVALID_KEY)
    engine = request.app.state.engine
    if credential.startswith(tokens.TOKEN_PREFIX):
        # A live user token is a known caller without administrator rights; a dead one is no credential.
        return ApiError(*ADMIN_REQUIRED) if await tokens.verify(engine, credential) else ApiError(*INVALID_KEY)
    grant = await keys.verify(engine, credential)
    if grant is None:
        return ApiError(*INVALID_KEY)
    return None if grant.admin else ApiError(*ADMIN_REQUIRED)


async def administrator(request: Request,
                        authorization: Annotated[str | None, Header(description="`Bearer <administrator API key>`.",
                                                                     examples=["Bearer hkg_example_api_key"])]
                        = None) -> None:
    failure = await refusal(request, authorization)
    if failure is not None:
        raise failure


def is_admin_path(path: str) -> bool:
    return path == PREFIX or path.startswith(PREFIX + "/")


def answers(description: str, *codes: str) -> dict:
    """The documented answers of an administrator read: its success and these error codes plus `AS_ADMIN`."""
    return {200: {"description": description}, **documented(*AS_ADMIN, *codes)}


SessionPath = Annotated[UUID, Path(description="Any user's session, deleted or not.",
                                   examples=[EXAMPLE_SESSION])]


ServiceCall = Callable[[httpx.Request], Awaitable[httpx.Response]]


def admin_router(call_service: ServiceCall, forwarded_headers: Callable[[], dict]) -> APIRouter:
    """The console reads; ``call_service`` is the gateway's relay with its error mapping."""
    router = APIRouter(prefix=PREFIX, tags=["admin"], dependencies=[Depends(administrator)])

    async def read(request: Request, path: str, params: dict) -> dict:
        service = request.app.state.service
        response = await call_service(service.build_request(
            "GET", path, params={k: v for k, v in params.items() if v is not None}, headers=forwarded_headers()))
        return response.json()

    @router.get("/sessions", response_model=AdminSessionPage, summary="List every user's sessions",
                responses=answers("The sessions."))
    async def list_sessions(
            request: Request, response: Response,
            user_id: Annotated[str | None, Query(pattern=USER_ID_PATTERN, description="Only this user's sessions.",
                                                       examples=["user-42"])]
            = None,
            limit: Annotated[int, Query(ge=1, le=SESSIONS_MAX,
                                        description=f"Sessions per answer, 1-{SESSIONS_MAX}.",
                                        examples=[SESSIONS_DEFAULT])] = SESSIONS_DEFAULT):
        """Sessions of every user (or of `user_id`), newest stored activity first, deleted ones included."""
        response.headers.update(NO_STORE)
        return await read(request, "/internal/console/sessions", {"user_id": user_id, "limit": limit})

    @router.get("/sessions/{session_id}", response_model=AdminSessionSummary, summary="Read one session",
                responses=answers("The session.", "session_not_found"))
    async def read_session(request: Request, response: Response, session_id: SessionPath):
        """One session of any user, deleted or not."""
        response.headers.update(NO_STORE)
        return await read(request, f"/internal/console/sessions/{session_id}", {})

    @router.get("/sessions/{session_id}/messages", response_model=AdminMessagePage,
                summary="Read a session's stored messages",
                responses=answers("One page of stored messages, oldest first.", "session_not_found",
                                  "invalid_history_cursor"))
    async def read_messages(
            request: Request, response: Response, session_id: SessionPath,
            cursor: Annotated[str | None, Query(max_length=CURSOR_MAX_LENGTH, description=(
                "`next_cursor` of the previous page; omit for the newest page."),
                examples=[EXAMPLE_CURSOR])] = None,
            limit: Annotated[int, Query(ge=1, le=MESSAGES_MAX,
                                        description=f"Messages per page, 1-{MESSAGES_MAX}.",
                                        examples=[MESSAGES_DEFAULT])] = MESSAGES_DEFAULT):
        """Stored messages exactly as kept, oldest first within a page, tool calls and tool results included.
        Deleted sessions are readable. The first page is the newest; follow `next_cursor` while `has_more`."""
        response.headers.update(NO_STORE)
        return await read(request, f"/internal/console/sessions/{session_id}/messages",
                          {"cursor": cursor, "limit": limit})

    return router
