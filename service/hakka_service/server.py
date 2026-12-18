"""The internal Agent Service: the native AgentScope runtime behind token-authenticated routes.

Ported from Morari agent/service/server.py and runtime.py (Morari 48997079).
Native AgentScope HTTP routers are never mounted; only `/internal/*` and
`/health` are served, and `/internal/*` accepts only the internal service token.
"""
import hmac
from uuid import UUID
from contextlib import AsyncExitStack, asynccontextmanager

from agentscope.app import create_app
from agentscope.app.message_bus import RedisMessageBus
from agentscope.app.workspace_manager import LocalWorkspaceManager
from uuid import UUID

from typing import Annotated

from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from redis.asyncio import ConnectionPool, Redis
from redis.maint_notifications import MaintNotificationsConfig
from sqlalchemy import text
from starlette.exceptions import HTTPException as StarletteHTTPException

from hakka_common.console_limits import (CURSOR_MAX_LENGTH, MESSAGES_DEFAULT, MESSAGES_MAX, SESSIONS_DEFAULT,
                                         SESSIONS_MAX)
from hakka_common.errors import ApiError, USER_ID_PATTERN, error_response as error
from hakka_common.logs import RequestLogMiddleware
from voice_agent_kit.service.diagnostics import observe_setup_failure
from voice_agent_kit.service.health import health_status

from .console import ConsoleReader
from .coordinator import Coordinator
from .manager import ServiceManager
from .assistant import HakkaAssistant
from .schemas import (ConsoleSessionPage, ConsoleSessionSummary, HealthResponse, HistoryQuery, MessagePage,
                      PendingRequests, SessionCreation, SessionResponse, SessionSummary, SessionUpdate, TextAcceptance,
                      TextCancellation, TextCancellationResponse, TextPromotion, TextPromotionResponse, TextSubmission,
                      UserIdentity)
from .sessions import InvalidHistoryCursor, SessionAccessDenied, SessionNotFound
from .settings import ServiceSettings
from .storage import ServiceStorage, storage_engine
from .text import TextTransport
from .voice import VoiceTransport, voice_router
from .titles import OpenRouterTitleModel


IDENTITY_HEADERS = ("X-User-ID", "X-On-Behalf-Of")
UNAVAILABLE = (503, "agent_service_unavailable", "The Agent Service is unavailable; keep the request ID and retry.")
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def redis_pool(url: str) -> ConnectionPool:
    # The pool checks a connection before handing it out and reconnects one the
    # server closed, but redis-py skips that check while maintenance
    # notifications are on. Commands are never retried: a retry could repeat a
    # lock whose reply was lost.
    return ConnectionPool.from_url(
        url, decode_responses=True, maint_notifications_config=MaintNotificationsConfig(enabled=False),
    )


@asynccontextmanager
async def managed_service(*, core, storage, message_bus, workspace_manager, extra_middlewares, extra_tools):
    """Compose the native app's lifespan with the execution hooks; yield the bound manager."""
    manager = ServiceManager(core)

    @observe_setup_failure("middleware_assembly")
    async def middlewares(*args):
        return await extra_middlewares(*args)

    @observe_setup_failure("tool_assembly")
    async def tools(*args):
        return await extra_tools(*args)

    native = create_app(
        storage=storage, message_bus=message_bus, workspace_manager=workspace_manager,
        execution_hooks=manager, extra_agent_middlewares=middlewares, extra_agent_tools=tools,
        enable_scheduler=False, enable_channel_worker=False, enable_index_worker=False,
    )
    async with native.router.lifespan_context(native):
        manager.bind(native.state.chat_service, storage)
        async with manager:
            yield manager


def create_service_app(settings: ServiceSettings, *, extra_middlewares=None, title_model=None,
                       translate_transport=None) -> FastAPI:
    """Build the Service.

    Test seams only: ``extra_middlewares`` (extra run middlewares) and
    ``title_model`` replace the model; ``translate_transport`` is an httpx
    transport for gohakka Pro.
    """

    async def middlewares(*args):
        items = [*await app.state.assistant.middlewares(*args), *await app.state.voice.middlewares(*args),
                 *await app.state.text.middlewares(*args)]
        if extra_middlewares is not None:
            items.extend(await extra_middlewares(*args))
        return items

    async def tools(*args):
        return await app.state.assistant.tools(*args)

    @asynccontextmanager
    async def lifespan(app):
        async with AsyncExitStack() as resources:
            core = Coordinator(settings.coordinator_database_url, threads=settings.database_threads)
            resources.callback(core.close)
            pool = redis_pool(settings.redis_url)
            resources.push_async_callback(pool.aclose)
            engine = storage_engine(settings.database_url)
            resources.push_async_callback(engine.dispose)
            storage = ServiceStorage(settings.database_url, settings=settings, engine=engine)
            app.state.assistant = HakkaAssistant(settings, core.engine, core.db.run, turn_voice=core.turn_voice,
                                                 translate_transport=translate_transport)
            # Fail startup before advertising readiness if dependencies are absent.
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
            async with Redis(connection_pool=pool) as redis:
                await redis.ping()
            message_bus = RedisMessageBus(connection_pool=pool)
            async with managed_service(
                core=core, storage=storage, message_bus=message_bus,
                workspace_manager=LocalWorkspaceManager(settings.workspace_dir),
                extra_middlewares=middlewares, extra_tools=tools,
            ) as manager:
                app.state.manager = manager
                transport = TextTransport(settings, manager, message_bus=message_bus,
                                          title_model=title_model or OpenRouterTitleModel(settings),
                                          run_dialect=app.state.assistant.run_dialect,
                                          translate_transport=translate_transport)
                app.state.text = transport
                app.state.voice = VoiceTransport(settings, manager, transport)
                try:
                    await manager.recover_on_startup(message_bus)
                    yield
                finally:
                    await transport.close()
                    del app.state.text
                    del app.state.voice
                    del app.state.manager

    app = FastAPI(lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.add_middleware(RequestLogMiddleware, failure=UNAVAILABLE)

    @app.get("/health", response_model=HealthResponse, response_model_exclude_none=True)
    async def health():
        recovery = app.state.manager.recovery_status
        # Hakka voice replies falling back to Mandarin unit after unit (#13).
        text = getattr(app.state, "text", None)
        translation = "failing" if text is not None and text.translation_health.failing else None
        return HealthResponse(status=health_status(recovery=recovery, translation=translation), recovery=recovery,
                              translation=translation)

    async def internal(request: Request):
        expected = settings.internal_service_token.get_secret_value()
        if not expected or not hmac.compare_digest(
                request.headers.get("X-Service-Token", "").encode(), expected.encode()):
            raise ApiError(401, "invalid_service_token", "A valid service token is required.")
        if any(name in request.headers for name in IDENTITY_HEADERS):
            raise ApiError(403, "identity_header_rejected", "User identity headers are not accepted.")
        if not app.state.manager.startup_registered:
            raise ApiError(UNAVAILABLE[0], UNAVAILABLE[1], "The Agent Service is starting.")

    @app.exception_handler(ApiError)
    async def api_error(_request, failure: ApiError):
        return error(failure.status, failure.code, failure.message)

    @app.exception_handler(SessionNotFound)
    async def session_not_found(_request, _failure):
        return error(404, "session_not_found", "The session was not found.")

    @app.exception_handler(SessionAccessDenied)
    async def session_access_denied(_request, _failure):
        # Another user's session is reported exactly like a missing one.
        return error(404, "session_not_found", "The session was not found.")

    @app.exception_handler(InvalidHistoryCursor)
    async def invalid_history_cursor(_request, _failure):
        return error(422, "invalid_history_cursor", "The history cursor is invalid.")

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _failure):
        return error(422, "invalid_request", "The request body is invalid.")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request, failure: StarletteHTTPException):
        return error(failure.status_code, "http_error", "The request could not be served.")

    @app.post("/internal/sessions", response_model=SessionResponse, dependencies=[Depends(internal)])
    async def create_session(data: SessionCreation):
        return await app.state.text.create_session(data.user_id, data.dialect)

    @app.patch("/internal/sessions/{session_id}", response_model=SessionResponse, dependencies=[Depends(internal)])
    async def update_session(session_id: UUID, data: SessionUpdate):
        return await app.state.text.set_dialect(str(session_id), data.user_id, data.dialect)

    @app.post("/internal/text/stream", response_model=None, dependencies=[Depends(internal)])
    async def stream_text(data: TextSubmission):
        events = await app.state.text.open_stream(data)
        return StreamingResponse(events, media_type="text/event-stream", headers=SSE_HEADERS)

    async def db(function, *args, **kwargs):
        return await app.state.manager.core.db.run(function, *args, **kwargs)

    @app.post("/internal/sessions/list", response_model=list[SessionSummary], dependencies=[Depends(internal)])
    async def list_sessions(data: UserIdentity):
        return await db(app.state.text.sessions.list_sessions, data.user_id)

    @app.post("/internal/sessions/{session_id}/history", response_model=MessagePage,
              dependencies=[Depends(internal)])
    async def session_history(session_id: UUID, data: HistoryQuery):
        return await db(app.state.text.sessions.history, str(session_id), data.user_id,
                        cursor=data.cursor, limit=data.limit)

    @app.post("/internal/sessions/{session_id}/delete", status_code=204, response_model=None,
              dependencies=[Depends(internal)])
    async def delete_session(session_id: UUID, data: UserIdentity):
        await db(app.state.text.sessions.delete_session, str(session_id), data.user_id)
        await app.state.voice.abandon_session(data.user_id, str(session_id))

    @app.post("/internal/text/sessions/{session_id}/requests/{request_id}", response_model=TextAcceptance,
              dependencies=[Depends(internal)])
    async def text_status(session_id: UUID, request_id: UUID, data: UserIdentity):
        return await app.state.text.status(session_id, request_id, data.user_id)

    @app.post("/internal/text/sessions/{session_id}/requests/{request_id}/stream", response_model=None,
              dependencies=[Depends(internal)])
    async def follow_request(session_id: UUID, request_id: UUID, data: UserIdentity):
        events = await app.state.text.follow_stream(session_id, request_id, data.user_id)
        return StreamingResponse(events, media_type="text/event-stream", headers=SSE_HEADERS)

    @app.post("/internal/text/sessions/{session_id}/pending", response_model=PendingRequests,
              dependencies=[Depends(internal)])
    async def pending_text(session_id: UUID, data: UserIdentity):
        return await app.state.text.pending(session_id, data.user_id)

    @app.post("/internal/text/promote", response_model=TextPromotionResponse, dependencies=[Depends(internal)])
    async def promote_text(data: TextPromotion):
        return await app.state.text.promote(data)

    @app.post("/internal/text/cancel", response_model=TextCancellationResponse, dependencies=[Depends(internal)])
    async def cancel_text(data: TextCancellation):
        return await app.state.text.cancel(data)

    app.include_router(voice_router(internal))

    # Read-only console (#16): explicit GET reads across every user, for the gateway's
    # administrator routes only. Ownership comes from storage; nothing is written.
    def console() -> ConsoleReader:
        return ConsoleReader(app.state.manager.core.engine)

    @app.get("/internal/console/sessions", response_model=ConsoleSessionPage, dependencies=[Depends(internal)])
    async def console_sessions(
            user_id: Annotated[str | None, Query(pattern=USER_ID_PATTERN)] = None,
            limit: Annotated[int, Query(ge=1, le=SESSIONS_MAX)] = SESSIONS_DEFAULT):
        return await db(console().sessions, user_id=user_id, limit=limit)

    @app.get("/internal/console/sessions/{session_id}", response_model=ConsoleSessionSummary,
             dependencies=[Depends(internal)])
    async def console_session(session_id: UUID):
        return await db(console().session, str(session_id))

    @app.get("/internal/console/sessions/{session_id}/messages", response_model=MessagePage,
             dependencies=[Depends(internal)])
    async def console_history(
            session_id: UUID,
            cursor: Annotated[str | None, Query(max_length=CURSOR_MAX_LENGTH)] = None,
            limit: Annotated[int, Query(ge=1, le=MESSAGES_MAX)] = MESSAGES_DEFAULT):
        return await db(console().history, str(session_id), cursor=cursor, limit=limit)

    return app
