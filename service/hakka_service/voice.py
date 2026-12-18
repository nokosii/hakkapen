"""The voice worker's internal transport (#12), ported from Morari agent/service/voice.py.

The LiveKit voice worker (voice/) never imports AgentScope: it reports each
utterance here over HTTP (`start` at speech start, `end`, then `final` with the
recognised text, or `failed`/`abandoned`), follows the reply with the text
routes, and asks `/internal/voice/status` for the outcome. A voice turn is a
Coordinator request of origin `voice`, so it runs in the same session, before
queued text, and is stored in the same history.

Before taking a join, the worker asks `/internal/voice/admission` whether the
voice pass is still good: its API key live and the user not revoked since the
pass was asked for (Spec #7 R1-1).

Not ported from Morari: timing records, trace and connection rows, quick
commands and background replies.
"""
from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, NoResultFound
from sqlalchemy.orm import Session

from agentscope.app._execution import current_run
from agentscope.middleware import MiddlewareBase

from hakka_common.errors import ApiError
from hakka_common.voice_pass import REVOKED_REASON, revoked_params

from .coordinator import PendingInputLimit
from .identity import IdentityError, leader_id_for_user
from .models import SessionCursor
from .prompts import voice_answer_section
from .schemas import (VoiceAdmission, VoiceAdmissionResult, VoiceEvent, VoiceSession, VoiceSessionStatus,
                      VoiceStatus, VoiceStatusQuery)
from .session_settings import SessionSettingsStore
from .sessions import SessionAccessDenied, SessionNotFound


class VoiceAnswerMiddleware(MiddlewareBase):
    """Tells the assistant a voice turn's spoken language: it answers in that language (V2-VOICE-LANG)."""

    def __init__(self, language: str):
        self.language = language

    async def on_system_prompt(self, agent, current_prompt):
        return current_prompt + "\n\n" + voice_answer_section(self.language)


class VoiceTransport:
    def __init__(self, settings, manager, text_transport):
        self.settings, self.manager, self.text = settings, manager, text_transport
        self.core = manager.core
        self.db = self.core.db.run

    async def middlewares(self, *_args):
        # Decided while the run is assembled, never inside the system prompt
        # (Morari-work#134): only a voice turn's run gets the answer language.
        ref = current_run.get()
        if ref is None:
            return []
        language = await self.core.db.run_or_cancel(self.core.turn_language, ref.request_id)
        return [] if language is None else [VoiceAnswerMiddleware(language)]

    async def status(self, data) -> VoiceStatus:
        response = await self.text.status(data.session_id, data.request_id, data.user_id)
        request_id = str(data.request_id)
        failure = await self.db(self.core.voice_failure, request_id)
        return VoiceStatus(
            **response.model_dump(), failure=failure,
            tts_eligible=(failure is None and response.status == "completed"
                          and not self.manager.voice_recovery_pending(request_id)),
        )

    async def event(self, data: VoiceEvent) -> VoiceStatus:
        session_id, request_id = str(data.session_id), str(data.request_id)
        await self.db(self.text.sessions.require_active, session_id, data.user_id)
        identity = {"user_id": data.user_id, "agent_id": leader_id_for_user(data.user_id),
                    "session_id": session_id, "request_id": request_id}
        service = self.manager.service
        if self.manager.voice_recovery_pending(request_id):
            await self.status(data)  # ownership first, then the refusal
            raise ApiError(409, "voice_recovery_pending", "A restart ended this utterance; speak again.")
        try:
            if data.event == "start":
                await self.manager.begin_voice(
                    service, **identity, command_id=str(data.command_id),
                    expected_run_id=str(data.expected_run_id) if data.expected_run_id else None,
                    pending_limit=self.settings.voice_pending_limit)
            elif data.event == "end":
                await self.manager.end_voice(service, **identity, owner_epoch=1)
            elif data.event == "final":
                retained = await self.status(data)  # also checks the request is this user's
                if retained.failure is None:
                    if retained.status == "queued":
                        # Install the live replay before dispatch can start the run.
                        self.text.begin_replay(request_id)
                    await self.manager.finish_voice(
                        service, **identity, owner_epoch=1, text=data.text,
                        language=data.language or "zh", language_source=data.language_source or "auto",
                        dialect=data.dialect)
            elif (await self.status(data)).failure is None:
                await self.manager.abort_voice(service, **identity, owner_epoch=1, reason=data.event)
        except PendingInputLimit as error:
            raise ApiError(429, "voice_pending_limit",
                           f"This session already has {error.limit} utterances waiting.") from error
        except NoResultFound as error:
            raise ApiError(404, "request_not_found", "The request was not found.") from error
        except (IdentityError, IntegrityError) as error:
            raise ApiError(409, "voice_conflict", "The voice event conflicts with accepted input.") from error
        return await self.status(data)

    async def session(self, data: VoiceSession) -> VoiceSessionStatus:
        session_id = str(data.session_id)

        def read():
            self.text.sessions.require_active(session_id, data.user_id)
            with Session(self.core.engine) as db:
                cursor = db.get(SessionCursor, (data.user_id, leader_id_for_user(data.user_id), session_id))
                active = cursor.active_run_id if cursor else None
            return active, SessionSettingsStore(self.core.engine).dialect(session_id)
        active_run_id, dialect = await self.db(read)
        return VoiceSessionStatus(**data.model_dump(), active_run_id=active_run_id, dialect=dialect)

    async def admission(self, data: VoiceAdmission) -> VoiceAdmissionResult:
        """Whether a voice pass may join: session still the user's, key live, user not revoked since,
        and, for a first join, the pass used (its room created) before it expired."""
        def check():
            try:
                self.text.sessions.require_active(str(data.session_id), data.user_id)
            except (SessionNotFound, SessionAccessDenied):
                return "session_not_found"
            with self.core.engine.connect() as db:
                reason = db.execute(REVOKED_REASON, revoked_params(
                    key_id=data.key_id, user_id=data.user_id, credential_at=data.credential_at)).scalar()
                if reason is None and data.expires_at is not None:
                    used_at = data.used_at or db.execute(select(func.now())).scalar()
                    if used_at >= data.expires_at:
                        reason = "pass_expired"
            return reason or "ok"
        reason = await self.db(check)
        return VoiceAdmissionResult(admitted=reason == "ok", reason=reason)

    async def abandon_session(self, user_id: str, session_id: str) -> None:
        """A deleted session's unfinished utterances never become turns."""
        await self.manager.abandon_waiting_voice(user_id=user_id, agent_id=leader_id_for_user(user_id),
                                                 session_id=session_id)


def voice_router(internal) -> APIRouter:
    """The worker's routes, behind ``internal`` (the service-token dependency)."""
    router = APIRouter(dependencies=[Depends(internal)])

    @router.post("/internal/voice", response_model=VoiceStatus)
    async def voice_event(data: VoiceEvent, request: Request):
        return await request.app.state.voice.event(data)

    @router.post("/internal/voice/status", response_model=VoiceStatus)
    async def voice_status(data: VoiceStatusQuery, request: Request):
        return await request.app.state.voice.status(data)

    @router.post("/internal/voice/session", response_model=VoiceSessionStatus)
    async def voice_session(data: VoiceSession, request: Request):
        return await request.app.state.voice.session(data)

    @router.post("/internal/voice/admission", response_model=VoiceAdmissionResult)
    async def voice_admission(data: VoiceAdmission, request: Request):
        return await request.app.state.voice.admission(data)

    return router

