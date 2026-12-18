"""The V2 public gateway: authenticates callers and relays to the internal Agent Service.

It is the only public V2 service. A caller presents an API key with
`X-User-ID`, or a short-lived user token (`auth.py`); the gateway forwards only
the verified user ID, in the body, with the internal service token and its own
request-log id. It never forwards caller headers. Every streamed response is
wrapped in the revocation watch, which ends it when its credential is revoked.
"""
import asyncio
import logging
import re
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import httpx
from fastapi import Body, Depends, FastAPI, Path, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from hakka_common.errors import ApiError
from hakka_common.logs import RequestLogMiddleware, request_id

from . import admin, auth
from .auth import AUTH_DESCRIPTION, Caller, caller
from .error_catalog import AS_USER, documented, error
from .errors import install_error_handlers
from .revocation import RevocationWatch
from .schemas import (EXAMPLE_CURSOR, EXAMPLE_REQUEST, EXAMPLE_SESSION, EXAMPLE_SESSION_SUMMARY, STREAM_DESCRIPTION, STREAM_FRAME_SCHEMA, Health, MessagePage, PendingRequests, SessionCreated,
                      SessionCreation, SessionSettings, SessionSummary, SessionUpdate, TextAcceptance,
                      TextCancellation, TextCancellationResponse, TextPromotion, TextPromotionResponse, TextSubmission,
                      VoiceAbandon, VoiceAbandoned, VoicePass, VoicePassRequest, stream_components, stream_response)
from .settings import GatewaySettings
from .voice import VoiceRooms, configured as voice_configured, issue_pass

logger = logging.getLogger(__name__)

SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
# Agent Service error codes the gateway passes on, with the gateway's own wording (`error_catalog`).
RELAYED_ERRORS = ("session_not_found", "request_id_conflict", "pending_input_limit", "request_not_found",
                  "command_id_conflict", "invalid_history_cursor", "request_not_promotable", "voice_conflict",
                  "voice_recovery_pending")
UNAVAILABLE = error("agent_service_unavailable")


def errors(*codes: str) -> dict:
    """The documented error answers of a route acting for a user: these codes plus `AS_USER`."""
    return documented(*AS_USER, *codes)


def ok(description: str, status: int = 200, example=None) -> dict:
    """The documented success answer; `example` only where the response model carries none."""
    entry: dict = {"description": description}
    if example is not None:
        entry["content"] = {"application/json": {"example": example}}
    return {status: entry}


SessionPath = Annotated[UUID, Path(description="A session of this user, from `POST /api/v2/assistant/sessions`.",
                                   examples=[EXAMPLE_SESSION])]
RequestPath = Annotated[UUID, Path(description="The `request_id` you sent with the message.",
                                   examples=[EXAMPLE_REQUEST])]


def create_gateway_app(settings: GatewaySettings, *, service_transport: httpx.AsyncBaseTransport | None = None,
                       probe_transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """Build the gateway. ``service_transport`` and ``probe_transport`` replace the network only in tests."""

    @asynccontextmanager
    async def lifespan(app):
        app.state.engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        app.state.service = httpx.AsyncClient(
            base_url=settings.agent_service_url, transport=service_transport,
            headers={"X-Service-Token": settings.internal_service_token.get_secret_value()},
            timeout=httpx.Timeout(settings.read_timeout_seconds, connect=settings.connect_timeout_seconds),
            limits=httpx.Limits(max_connections=settings.max_service_connections))
        app.state.revocations = RevocationWatch(app.state.engine, interval=settings.revocation_interval_seconds)
        await app.state.revocations.start()
        app.state.voice_rooms = VoiceRooms(settings, app.state.engine)
        await app.state.voice_rooms.start(app.state.revocations)
        # Health probes of LiveKit and the voice worker: short, and apart from the Agent Service's pool.
        app.state.probe = httpx.AsyncClient(timeout=httpx.Timeout(3), transport=probe_transport)
        try:
            yield
        finally:
            await app.state.probe.aclose()
            await app.state.voice_rooms.stop()
            await app.state.revocations.stop()
            await app.state.service.aclose()
            await app.state.engine.dispose()

    app = FastAPI(
        title="hakkaGPT V2 API", version="2.0.0", lifespan=lifespan,
        description="Public API of the hakkaGPT V2 assistant.\n\n" + AUTH_DESCRIPTION,
    )
    app.state.settings = settings
    app.add_middleware(RequestLogMiddleware, failure=UNAVAILABLE)
    install_error_handlers(app)
    app.include_router(auth.router)

    def forwarded_headers() -> dict:
        return {"X-Request-Id": request_id()} if request_id() else {}

    async def call_service(request: httpx.Request, *, stream: bool = False) -> httpx.Response:
        """Send to the Agent Service; turn its refusals into the gateway's own errors."""
        try:
            response = await app.state.service.send(request, stream=stream)
        except httpx.HTTPError as failure:
            logger.error("agent_service_unreachable", exc_info=failure)
            raise ApiError(*UNAVAILABLE) from failure
        if response.is_success:
            return response
        await response.aread()
        await response.aclose()
        try:
            code = response.json().get("error")
        except ValueError:
            code = None
        if code in RELAYED_ERRORS:
            raise ApiError(*error(code))
        logger.error("agent_service_refused", extra={"status": response.status_code, "error": code})
        raise ApiError(*UNAVAILABLE)

    async def components() -> dict[str, str | None]:
        """Each part this gateway depends on: None when up, else why (an exception type, never its message).

        LiveKit and the voice worker only when configured."""
        async def database():
            async with app.state.engine.connect() as db:
                await db.execute(text("SELECT 1"))
            return True

        async def agent_service():
            response = await app.state.service.get("/health", timeout=5, headers=forwarded_headers())
            return response.status_code == 200 and response.json().get("status") == "ok"

        async def probe(url):
            # The LiveKit setting may be its ws(s):// address; its HTTP root answers on the same origin.
            url = re.sub(r"^ws(s?)://", r"http\1://", url)
            response = await app.state.probe.get(url)
            return response.status_code == 200

        checks = {"database": database(), "agent_service": agent_service()}
        if voice_configured(settings):
            checks["livekit"] = probe(settings.livekit_url)
        if settings.voice_worker_health_url:
            checks["voice_worker"] = probe(settings.voice_worker_health_url)
        names = list(checks)
        results = await asyncio.gather(*checks.values(), return_exceptions=True)
        state = {"revocation_watch": None if app.state.revocations.healthy else "stopped"}
        for name, result in zip(names, results):
            state[name] = None if result is True else (
                type(result).__name__ if isinstance(result, BaseException) else "unhealthy")
        return state

    @app.get("/health", response_model=Health, summary="Health", tags=["health"],
             responses=ok("`ok` or `degraded`; always 200, so read `status`."))
    async def health():
        """`ok` when the database, the Agent Service and the revocation watch work (and, where voice is
        configured, LiveKit and the voice worker), otherwise `degraded`.

        Nothing else is shown; the log line `health_component_down` names each part that is down.
        """
        down = {name: why for name, why in (await components()).items() if why is not None}
        for name in sorted(down):
            logger.warning("health_component_down", extra={"component": name, "reason": down[name]})
        return Health(status="degraded" if down else "ok")

    @app.post("/api/v2/assistant/sessions", status_code=201, response_model=SessionCreated, tags=["sessions"],
              summary="Create a session",
              responses={**ok("The new session.", 201), **errors("invalid_request")})
    async def create_session(who: Annotated[Caller, Depends(caller)],
                             data: Annotated[SessionCreation | None, Body(openapi_examples={
                                 "hailu": {"summary": "海陸", "value": {"dialect": "hailu"}},
                                 "default": {"summary": "No body: 四縣", "value": {}}})] = None):
        """Start a new conversation for the calling user (`X-User-ID`, or the user token's user).

        The body is optional; `dialect` defaults to `sixian` (四縣).
        """
        dialect = (data or SessionCreation()).dialect
        response = await call_service(app.state.service.build_request(
            "POST", "/internal/sessions", json={"user_id": who.user_id, "dialect": dialect},
            headers=forwarded_headers()))
        return SessionCreated.model_validate(response.json())

    @app.patch("/api/v2/assistant/sessions/{session_id}", response_model=SessionSettings, tags=["sessions"],
               summary="Change a session's settings",
               responses={**ok("The session's settings after the change."),
                          **errors("session_not_found", "invalid_request")})
    async def update_session(session_id: SessionPath, data: SessionUpdate, who: Annotated[Caller, Depends(caller)]):
        """Set the session's Hakka dialect. A reply already being written keeps the old dialect;
        the change applies from the session's next message."""
        response = await call_service(app.state.service.build_request(
            "PATCH", f"/internal/sessions/{session_id}", json={"user_id": who.user_id, "dialect": data.dialect},
            headers=forwarded_headers()))
        return SessionSettings.model_validate(response.json())

    async def service_json(path: str, body: dict) -> httpx.Response:
        return await call_service(app.state.service.build_request(
            "POST", path, json=body, headers=forwarded_headers()))

    @app.get("/api/v2/assistant/sessions", response_model=list[SessionSummary], tags=["sessions"],
             summary="List sessions",
             responses={**ok("The user's sessions, newest activity first; `[]` when there are none.",
                             example=[EXAMPLE_SESSION_SUMMARY]),
                        **errors()})
    async def list_sessions(who: Annotated[Caller, Depends(caller)]):
        """The user's sessions, newest activity first. Deleted sessions are not listed."""
        return (await service_json("/internal/sessions/list", {"user_id": who.user_id})).json()

    @app.get("/api/v2/assistant/sessions/{session_id}/messages", response_model=MessagePage, tags=["sessions"],
             summary="Read a session's history",
             responses={**ok("One page of stored messages, oldest first."),
                        **errors("session_not_found", "invalid_request", "invalid_history_cursor")})
    async def session_history(
            session_id: SessionPath, who: Annotated[Caller, Depends(caller)],
            cursor: Annotated[str | None, Query(max_length=2048, description=(
                "`next_cursor` of the previous page; omit for the newest page."),
                examples=[EXAMPLE_CURSOR])] = None,
            limit: Annotated[int, Query(ge=1, le=100, description="Messages per page, 1-100.", examples=[50])] = 50):
        """Stored messages, oldest first within a page. The first page is the newest; follow `next_cursor`
        for older pages while `has_more` is true."""
        return (await service_json(f"/internal/sessions/{session_id}/history",
                                   {"user_id": who.user_id, "cursor": cursor, "limit": limit})).json()

    @app.delete("/api/v2/assistant/sessions/{session_id}", status_code=204, response_class=Response,
                tags=["sessions"], summary="Delete a session",
                responses={**ok("Deleted; no body.", 204), **errors("session_not_found", "invalid_request")})
    async def delete_session(session_id: SessionPath, who: Annotated[Caller, Depends(caller)]):
        """Remove the session from the list. Its data is kept, but it can no longer be read or used:
        every later call on it is 404, and open streams on it end without `final`. An answer already
        running is not stopped; messages still queued are kept but never answered."""
        await service_json(f"/internal/sessions/{session_id}/delete", {"user_id": who.user_id})
        return Response(status_code=204)

    @app.get("/api/v2/assistant/sessions/{session_id}/pending", response_model=PendingRequests, tags=["text"],
             summary="List unfinished messages",
             responses={**ok("The running and queued messages; `requests` is empty when nothing is pending."),
                        **errors("session_not_found", "invalid_request")})
    async def pending_text(session_id: SessionPath, who: Annotated[Caller, Depends(caller)]):
        """The running message and the queued ones, in acceptance order. A message sent while another is
        being answered waits here; at most 5 may wait per session by default (then sending is 429)."""
        return (await service_json(f"/internal/text/sessions/{session_id}/pending",
                                   {"user_id": who.user_id})).json()

    @app.get("/api/v2/assistant/sessions/{session_id}/requests/{request_id}", response_model=TextAcceptance,
             tags=["text"], summary="Read a request's status",
             responses={**ok("The request's current state."),
                        **errors("session_not_found", "request_not_found", "invalid_request")})
    async def text_status(session_id: SessionPath, request_id: RequestPath, who: Annotated[Caller, Depends(caller)]):
        """The request's current state; once `status` is final it never changes. Use it after a disconnect
        until the status is final, then reload history."""
        return (await service_json(f"/internal/text/sessions/{session_id}/requests/{request_id}",
                                   {"user_id": who.user_id})).json()

    @app.get("/api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream", tags=["text"],
             summary="Re-follow a request's stream", response_class=StreamingResponse,
             responses={**stream_response("The event stream."),
                        **errors("session_not_found", "request_not_found", "invalid_request")})
    async def follow_request(session_id: SessionPath, request_id: RequestPath, who: Annotated[Caller, Depends(caller)]):
        """Follow a request again, for example after a disconnect. An unfinished request's stream starts with
        `accepted` and replays all of its live text so far, so discard what you rendered before; a finished
        one gets only `final`. When the text so far cannot be replayed whole, the stream is only
        `sync_required`: read the status until it is final, then reload history."""
        response = await call_service(app.state.service.build_request(
            "POST", f"/internal/text/sessions/{session_id}/requests/{request_id}/stream",
            json={"user_id": who.user_id}, headers=forwarded_headers()), stream=True)
        return relayed_stream(response, who)

    @app.post("/api/v2/assistant/text/promote", response_model=TextPromotionResponse, tags=["text"],
              summary="Answer a queued message next",
              responses={**ok("What happened; see `status`."),
                         **errors("session_not_found", "request_not_found", "request_not_promotable",
                                  "command_id_conflict", "invalid_request")})
    async def promote_text(data: TextPromotion, who: Annotated[Caller, Depends(caller)]):
        """Move a queued message to the front. If `expected_run_id` is still the running answer, that answer
        is stopped (its outcome becomes `cancelled`) and this message is answered next."""
        return (await service_json("/internal/text/promote",
                                   {**data.model_dump(mode="json"), "user_id": who.user_id})).json()

    @app.post("/api/v2/assistant/text/cancel", response_model=TextCancellationResponse, tags=["text"],
              summary="Stop the running answer",
              responses={**ok("What happened; see `status`. Not yet a confirmed stop."),
                         **errors("session_not_found", "command_id_conflict", "invalid_request")})
    async def cancel_text(data: TextCancellation, who: Annotated[Caller, Depends(caller)]):
        """Stop the run `expected_run_id`. Show "stopped" only when the request's outcome is `cancelled`
        (its `final` event or status): `accepted` means the stop is under way, not done. The next queued
        message then starts."""
        return (await service_json("/internal/text/cancel",
                                   {**data.model_dump(mode="json"), "user_id": who.user_id})).json()

    def relayed_stream(response: httpx.Response, who: Caller) -> StreamingResponse:
        """Relay a stream from the Agent Service; it ends when ``who``'s credential is revoked."""
        async def relay():
            try:
                async for chunk in response.aiter_raw():
                    yield chunk
            except httpx.HTTPError as failure:
                # The client sees the stream end without `final` and recovers from status/history.
                logger.warning("agent_service_stream_broken", extra={"exc_type": type(failure).__name__})
            finally:
                await response.aclose()
        return StreamingResponse(app.state.revocations.guarded(who, relay()), media_type="text/event-stream",
                                 headers=SSE_HEADERS)

    @app.post(
        "/api/v2/assistant/text/stream", tags=["text"], summary="Send a message and stream the reply",
        description=STREAM_DESCRIPTION, response_class=StreamingResponse,
        responses={**stream_response("The event stream."),
                   **errors("session_not_found", "request_id_conflict", "pending_input_limit", "invalid_request")},
    )
    async def stream_text(data: TextSubmission, who: Annotated[Caller, Depends(caller)]):
        body = {**data.model_dump(mode="json"), "user_id": who.user_id}
        response = await call_service(app.state.service.build_request(
            "POST", "/internal/text/stream", json=body, headers=forwarded_headers()), stream=True)
        return relayed_stream(response, who)

    @app.post("/api/v2/assistant/voice/pass", status_code=201, response_model=VoicePass, tags=["voice"],
              summary="Get a voice pass",
              responses={**ok("The voice pass.", 201),
                         **errors("session_not_found", "invalid_request", "voice_unavailable")})
    async def voice_pass(data: VoicePassRequest, who: Annotated[Caller, Depends(caller)]):
        """A LiveKit token that lets this user join a new voice room for the session; the hakkaGPT voice
        assistant joins it too. Speech is recognised, answered by the same assistant as text, spoken back,
        and stored in the session's history. Room events arrive on the data topic `hakkagpt.voice.events`.

        The pass works only for this user and session, and must be used within 10 minutes. Revoking the
        user or the API key ends the room within 10 seconds; a pass issued before a revocation is refused
        when it is used, rejoins included."""
        if not voice_configured(settings):
            raise ApiError(*error("voice_unavailable"))
        # The session must be this user's and not deleted (404 otherwise).
        await service_json("/internal/voice/session", {"user_id": who.user_id, "session_id": str(data.session_id)})
        issued = await issue_pass(settings, app.state.engine, user_id=who.user_id, session_id=str(data.session_id),
                                  voice_language=data.voice_language, key_id=who.key_id, credential_at=who.since)
        logger.info("voice_pass_issued", extra={"user_id": who.user_id, "key_id": who.key_id,
                                                "token_id": who.token_id, "room": issued["room"]})
        return VoicePass(**issued)

    @app.post("/api/v2/assistant/voice/abandon", response_model=VoiceAbandoned, tags=["voice"],
              summary="Abandon an utterance",
              responses={**ok("The utterance's state after the call; `failure` says whether it was dropped."),
                         **errors("session_not_found", "request_not_found", "voice_conflict", "voice_recovery_pending",
                                  "invalid_request")})
    async def voice_abandon(data: VoiceAbandon, who: Annotated[Caller, Depends(caller)]):
        """Drop an utterance that started but has not become a turn yet (for example the user cancelled it
        in the page). Input queued behind it no longer waits. An utterance that already has its text is
        unaffected; stop its answer with `POST /text/cancel`."""
        response = await service_json("/internal/voice", {**data.model_dump(mode="json"), "user_id": who.user_id,
                                                          "event": "abandoned"})
        return VoiceAbandoned.model_validate(response.json())

    app.include_router(admin.admin_router(call_service, forwarded_headers))

    default_openapi = app.openapi

    def openapi():
        if app.openapi_schema is None:
            schema = default_openapi()
            components = schema.setdefault("components", {}).setdefault("schemas", {})
            components.update(stream_components())
            components["StreamFrame"] = STREAM_FRAME_SCHEMA
        return app.openapi_schema
    app.openapi = openapi

    return app
