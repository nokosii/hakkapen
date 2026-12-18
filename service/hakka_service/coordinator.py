"""Single-owner durable admission core behind the AgentScope execution hooks.

Ported from Morari agent/service/coordinator.py (Morari 48997079). Input is
admitted by origin (`text`, `voice`, `background`) with Morari's dispatch order
and budgets, plus Morari's voice recognition protocol (#12: accepted at speech
start, text at the final transcript). Background results, internal triggers
and timing records are not ported. Every state change locks
the session cursor row first; those acting on one run also check its owner epoch.
"""
from __future__ import annotations

from dataclasses import dataclass
from time import time
from uuid import uuid4

from sqlalchemy import case, create_engine, func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.orm import Session
from sqlalchemy.exc import NoResultFound
from voice_agent_kit.service.database_threads import DatabaseThreads, pool_options

from .identity import IdentityError, leader_id_for_user
from .session_settings import DEFAULT_DIALECT, DIALECTS
from .models import (Command, CommandState, Request, RequestState, Run, RunState, SessionCursor,
                     SessionSettings, SessionTombstone, VoiceInput, SPOKEN_LANGUAGES, LANGUAGE_SOURCES)


class PendingInputLimit(ValueError):
    """Admission refused without allocating a request id or acceptance sequence."""

    def __init__(self, limit: int):
        self.limit = limit
        super().__init__(f"Session has reached its {limit} pending input limit")


# Dispatch order within a session: voice, then promoted text, then text, then
# background results; acceptance order within each (Morari coordinator).
ORIGINS = ("text", "voice", "background")
# Seconds an utterance may wait for its speech end, then for its final transcript
# after the end (Morari coordinator); past either it fails as a timeout.
VOICE_START_TIMEOUT = 120
VOICE_FINAL_TIMEOUT = 15
# Command kind recording that a run ended before native execution began.
NOT_EXECUTED = "not_executed"


class NotPromotable(IdentityError):
    """Only text input can be promoted."""


@dataclass(frozen=True)
class Admission:
    request_id: str
    accepted_seq: int
    state: RequestState


@dataclass(frozen=True)
class Allocation:
    run_id: str
    request_id: str
    owner_epoch: int
    user_id: str
    agent_id: str
    session_id: str


@dataclass(frozen=True)
class PendingCancel:
    command_id: str
    run: Allocation


class Coordinator:
    """Durable admission with PostgreSQL session-row serialization."""

    def __init__(self, database_url: str, *, clock=time, threads: int = 8):
        # Async callers run these methods on ``db`` threads; the pool is sized for them.
        self.db = DatabaseThreads(threads)
        # Long idle periods can leave pooled connections closed by the server.
        self.engine = create_engine(database_url, pool_pre_ping=True, **pool_options(database_url, threads))
        self._clock = clock

    def close(self) -> None:
        self.db.close()
        self.engine.dispose()

    def submit_text(self, *, user_id: str, agent_id: str, session_id: str, request_id: str, text: str,
                    pending_limit: int | None = None) -> Admission:
        return self.submit(user_id=user_id, agent_id=agent_id, session_id=session_id, request_id=request_id,
                           text=text, origin="text", pending_limit=pending_limit)

    def submit(self, *, user_id: str, agent_id: str, session_id: str, request_id: str, text: str,
               origin: str, pending_limit: int | None = None) -> Admission:
        """Accept one input durably; a resend of the same request ID returns the same admission.

        Budgets follow Morari: text counts every queued input of the session,
        voice counts only queued voice, so a full text queue never blocks speech.
        """
        self._validate_identity(user_id, agent_id, session_id, request_id)
        if origin not in ORIGINS:
            raise ValueError("unknown input origin")
        if not text:
            raise ValueError("text is required")
        with Session(self.engine) as db, db.begin():
            cursor = self._cursor(db, user_id, agent_id, session_id)
            existing = db.get(Request, request_id)
            if existing is not None:
                self._same_request(existing, user_id, agent_id, session_id, text, origin)
                return Admission(existing.request_id, existing.accepted_seq, RequestState(existing.state))
            if pending_limit is not None:
                counted = select(func.count()).select_from(Request).where(
                    Request.user_id == user_id, Request.agent_id == agent_id,
                    Request.session_id == session_id, Request.state == RequestState.QUEUED,
                )
                if origin == "voice":
                    counted = counted.where(Request.origin == "voice")
                if db.execute(counted).scalar_one() >= pending_limit:
                    raise PendingInputLimit(pending_limit)
            accepted_seq = cursor.next_accepted_seq
            cursor.next_accepted_seq += 1
            db.add(Request(request_id=request_id, user_id=user_id, agent_id=agent_id, session_id=session_id,
                           origin=origin, text=text, accepted_seq=accepted_seq))
            return Admission(request_id, accepted_seq, RequestState.QUEUED)

    def promote(self, *, user_id: str, agent_id: str, session_id: str, request_id: str,
                command_id: str, expected_run_id: str | None) -> str:
        """Move a queued text request to the front; stop the expected active run first.

        `stale` when the session's active run is no longer `expected_run_id`;
        a request already past the queue answers with its state.
        """
        self._validate_identity(user_id, agent_id, session_id, request_id)
        if not command_id:
            raise IdentityError("command_id is required")
        with Session(self.engine) as db, db.begin():
            cursor = self._cursor(db, user_id, agent_id, session_id)
            request = self._owned_request(db, user_id, agent_id, session_id, request_id)
            if request.origin != "text":
                raise NotPromotable("only a text request can be promoted")
            self._command_belongs_to_request(db, command_id, request_id)
            if request.state != RequestState.QUEUED:
                return request.state
            if cursor.active_run_id is None:
                request.promoted = True
                return "promoted"
            if expected_run_id != cursor.active_run_id:
                return "stale"
            request.promoted = True
            status = self._cancel(db, command_id, cursor.active_run_id, request_id)
            # A stopped owner has nothing left to stop: the promotion stands alone.
            return "promoted" if status == "already_terminal" else status

    # --- voice (Morari Coordinator voice protocol, without timing records) ---

    def begin_voice(self, *, user_id: str, agent_id: str, session_id: str, request_id: str,
                    command_id: str, expected_run_id: str | None,
                    pending_limit: int | None = None) -> Admission:
        """Retain one utterance at its speech start and stop the run it expects.

        Lower-priority input waits while the utterance's text is pending. Voice
        has its own budget (waiting plus queued voice), so a full text queue
        never blocks speech. A resend with the same identity returns the same
        admission; `expected_run_id` must still be the session's active run.
        """
        self._validate_identity(user_id, agent_id, session_id, request_id, command_id)
        with Session(self.engine) as db, db.begin():
            cursor = self._cursor(db, user_id, agent_id, session_id)
            existing = db.get(Request, request_id)
            if existing is not None:
                request, voice = self._voice(db, user_id, agent_id, session_id, request_id)
                if (voice.command_id, voice.expected_run_id) != (command_id, expected_run_id):
                    raise IdentityError("utterance identity was reused with different interruption intent")
                return Admission(request_id, request.accepted_seq, RequestState(request.state))
            if pending_limit is not None:
                pending = db.scalar(select(func.count()).select_from(Request).where(
                    Request.user_id == user_id, Request.agent_id == agent_id,
                    Request.session_id == session_id, Request.origin == "voice",
                    Request.state.in_([RequestState.WAITING_INPUT, RequestState.QUEUED]),
                ))
                if pending >= pending_limit:
                    raise PendingInputLimit(pending_limit)
            if cursor.active_run_id is not None and cursor.active_run_id != expected_run_id:
                raise IdentityError("active run changed; resynchronize before requesting interruption")
            self._command_belongs_to_request(db, command_id, request_id)
            request = Request(
                request_id=request_id, user_id=user_id, agent_id=agent_id, session_id=session_id,
                origin="voice", text="", accepted_seq=cursor.next_accepted_seq, state=RequestState.WAITING_INPUT,
            )
            cursor.next_accepted_seq += 1
            db.add(request)
            db.flush()
            db.add(VoiceInput(request_id=request_id, command_id=command_id, expected_run_id=expected_run_id,
                              deadline=self._clock() + VOICE_START_TIMEOUT))
            if cursor.active_run_id is not None:
                self._cancel(db, command_id, cursor.active_run_id, request_id)
            return Admission(request_id, request.accepted_seq, RequestState.WAITING_INPUT)

    def end_voice(self, *, user_id: str, agent_id: str, session_id: str, request_id: str) -> None:
        """The speech ended: its final transcript must now arrive within VOICE_FINAL_TIMEOUT."""
        with Session(self.engine) as db, db.begin():
            self._cursor(db, user_id, agent_id, session_id)
            request, voice = self._voice(db, user_id, agent_id, session_id, request_id)
            if request.state == RequestState.WAITING_INPUT:
                deadline = self._clock() + VOICE_FINAL_TIMEOUT
                voice.deadline = min(voice.deadline, deadline) if voice.deadline is not None else deadline

    def finish_voice(self, *, user_id: str, agent_id: str, session_id: str, request_id: str, text: str,
                     language: str = "zh", language_source: str = "auto",
                     dialect: str | None = None) -> Admission:
        """Give the utterance its final text; it is queued, ahead of text, unless it timed out.

        A Hakka final keeps the dialect it was recognised in; one sent without
        it gets the session's (sixian when unset). Other languages have none.
        The dialect is the worker's: it read the session's for this utterance.
        """
        if not isinstance(text, str) or not text.strip():
            raise ValueError("final transcript must contain text")
        if language not in SPOKEN_LANGUAGES or language_source not in LANGUAGE_SOURCES:
            raise ValueError("unknown voice language")
        if language != "hak":
            dialect = None
        elif dialect is not None and dialect not in DIALECTS:
            raise ValueError("unknown dialect")
        with Session(self.engine) as db, db.begin():
            self._cursor(db, user_id, agent_id, session_id)
            request, voice = self._voice(db, user_id, agent_id, session_id, request_id)
            if request.state == RequestState.WAITING_INPUT:
                if voice.deadline is not None and self._clock() >= voice.deadline:
                    voice.failure = "timeout"
                    request.state = RequestState.TERMINAL
                else:
                    request.text = text
                    if language == "hak" and dialect is None:
                        stored = db.scalar(select(SessionSettings.dialect).where(
                            SessionSettings.session_id == session_id))
                        dialect = stored if stored in DIALECTS else DEFAULT_DIALECT
                    voice.language, voice.language_source, voice.dialect = language, language_source, dialect
                    request.state = RequestState.QUEUED
            elif voice.failure is None and request.text != text:
                raise IdentityError("final transcript was reused with different text")
            return Admission(request_id, request.accepted_seq, RequestState(request.state))

    def abort_voice(self, *, user_id: str, agent_id: str, session_id: str, request_id: str, reason: str) -> None:
        """Settle a waiting utterance as `failed` (recognition failed) or `abandoned`."""
        if reason not in {"failed", "abandoned"}:
            raise ValueError("voice failure must be failed or abandoned")
        with Session(self.engine) as db, db.begin():
            self._cursor(db, user_id, agent_id, session_id)
            request, voice = self._voice(db, user_id, agent_id, session_id, request_id)
            if request.state == RequestState.WAITING_INPUT:
                voice.failure = reason
                request.state = RequestState.TERMINAL

    def voice_failure(self, request_id: str) -> str | None:
        with Session(self.engine) as db:
            return db.scalar(select(VoiceInput.failure).where(VoiceInput.request_id == request_id))

    def turn_language(self, request_id: str) -> str | None:
        """The spoken language of a voice turn's accepted final (zh, en or hak); None for other turns."""
        return self.turn_voice(request_id)[0]

    def turn_voice(self, request_id: str) -> tuple[str | None, str | None]:
        """A voice turn's spoken language and, for Hakka, its dialect; (None, None) for other turns."""
        with Session(self.engine) as db:
            row = db.execute(select(VoiceInput.language, VoiceInput.dialect)
                             .where(VoiceInput.request_id == request_id)).first()
        return (row.language, row.dialect) if row is not None else (None, None)

    def pending_voice_timeouts(self, *, user_id: str, agent_id: str, session_id: str) -> list[tuple[str, float]]:
        """Durable final-transcript deadlines as remaining seconds."""
        with Session(self.engine) as db:
            rows = db.execute(select(Request.request_id, VoiceInput.deadline).join(VoiceInput).where(
                Request.user_id == user_id, Request.agent_id == agent_id, Request.session_id == session_id,
                Request.state == RequestState.WAITING_INPUT, VoiceInput.deadline.is_not(None),
            ))
            now = self._clock()
            return [(request_id, max(0.0, deadline - now)) for request_id, deadline in rows]

    def abandon_waiting_voice(self, *, user_id: str, agent_id: str, session_id: str) -> list[str]:
        """Settle only unfinished recognition, after its session is deleted."""
        with Session(self.engine) as db, db.begin():
            self._cursor(db, user_id, agent_id, session_id)
            rows = db.execute(select(Request, VoiceInput).join(VoiceInput).where(
                Request.user_id == user_id, Request.agent_id == agent_id, Request.session_id == session_id,
                Request.state == RequestState.WAITING_INPUT,
            )).all()
            for request, voice in rows:
                voice.failure = "abandoned"
                request.state = RequestState.TERMINAL
            return [request.request_id for request, _voice in rows]

    def expire_voice_inputs(self, *, user_id: str, agent_id: str, session_id: str) -> None:
        with Session(self.engine) as db, db.begin():
            self._cursor(db, user_id, agent_id, session_id)
            self._expire_voice_inputs(db, user_id, agent_id, session_id)

    def _expire_voice_inputs(self, db: Session, user_id: str, agent_id: str, session_id: str) -> None:
        rows = db.execute(select(Request, VoiceInput).join(VoiceInput).where(
            Request.user_id == user_id, Request.agent_id == agent_id, Request.session_id == session_id,
            Request.state == RequestState.WAITING_INPUT, VoiceInput.deadline <= self._clock(),
        ))
        for request, voice in rows:
            voice.failure = "timeout"
            request.state = RequestState.TERMINAL

    def unsettled_voice(self) -> list[str]:
        """Utterances not yet terminal, for startup recovery."""
        with Session(self.engine) as db:
            return list(db.scalars(select(Request.request_id).join(VoiceInput).where(
                Request.origin == "voice", Request.state != RequestState.TERMINAL)))

    def abandon_restart_voice(self, request_ids) -> None:
        """A dead Service's recognition can never become a fresh turn; late finals are refused.

        Callers hold the exclusive startup lock. A voice turn already allocated
        a run is settled with that run, by the run recovery.
        """
        with Session(self.engine) as db, db.begin():
            for request_id in sorted(request_ids):
                request = db.get_one(Request, request_id)
                self._cursor(db, request.user_id, request.agent_id, request.session_id)
                db.refresh(request)
                if request.state == RequestState.TERMINAL:
                    continue
                voice = db.get_one(VoiceInput, request_id)
                voice.failure = "abandoned"
                voice.deadline = None
                if request.run_id is None:
                    request.state = RequestState.TERMINAL

    @classmethod
    def _voice(cls, db: Session, user_id: str, agent_id: str, session_id: str,
               request_id: str) -> tuple[Request, VoiceInput]:
        request = cls._owned_request(db, user_id, agent_id, session_id, request_id)
        if request.origin != "voice":
            raise IdentityError("request is not a voice utterance")
        return request, db.get_one(VoiceInput, request_id)

    def allocate_next(self, *, user_id: str, agent_id: str, session_id: str, owner_epoch: int) -> Allocation | None:
        self._validate_identity(user_id, agent_id, session_id, "allocation")
        if owner_epoch < 1:
            raise IdentityError("owner_epoch must be positive")
        with Session(self.engine) as db, db.begin():
            cursor = self._cursor(db, user_id, agent_id, session_id)
            if db.get(SessionTombstone, session_id) is not None:
                # A deleted session's queued input is kept but never run.
                return None
            if cursor.active_run_id is not None:
                previous = db.get_one(Run, cursor.active_run_id)
                # A native receipt can prove the owner stopped without proving
                # persistence. Preserve that recovery evidence; only the next
                # allocation replaces the cursor, never a fabricated completion.
                if previous.state != RunState.RECOVERY or not previous.owner_stopped:
                    return None
            self._expire_voice_inputs(db, user_id, agent_id, session_id)
            # An utterance still waiting for its text holds back everything after
            # it: voice comes first, so lower-priority input waits for its final.
            request = db.scalar(select(Request).where(
                Request.user_id == user_id, Request.agent_id == agent_id, Request.session_id == session_id,
                Request.state.in_([RequestState.QUEUED, RequestState.WAITING_INPUT]),
            ).order_by(case((Request.origin == "voice", 0), (Request.promoted.is_(True), 1),
                            (Request.origin == "background", 3), else_=2), Request.accepted_seq))
            if request is None or request.state == RequestState.WAITING_INPUT:
                return None
            run_id = str(uuid4())
            db.add(Run(run_id=run_id, request_id=request.request_id, user_id=user_id, agent_id=agent_id,
                       session_id=session_id, owner_epoch=owner_epoch))
            # These mappings have no ORM relationships. Flush the referenced
            # run before inserting its command so real foreign keys hold.
            db.flush()
            db.add(Command(command_id=f"dispatch:{run_id}", run_id=run_id, request_id=request.request_id,
                           kind="dispatch", state=CommandState.PENDING))
            request.state = RequestState.DISPATCHING
            request.run_id = run_id
            cursor.active_run_id = run_id
            return Allocation(run_id, request.request_id, owner_epoch, user_id, agent_id, session_id)

    def admit_run(self, *, run_id: str, request_id: str, owner_epoch: int,
                  user_id: str, agent_id: str, session_id: str) -> str:
        """Claim execution atomically; a second delivery cannot claim it again."""
        with Session(self.engine) as db, db.begin():
            cursor = self._cursor(db, user_id, agent_id, session_id)
            run = db.get(Run, run_id)
            if run is None or cursor.active_run_id != run_id or (
                run.request_id, run.owner_epoch, run.user_id, run.agent_id, run.session_id
            ) != (request_id, owner_epoch, user_id, agent_id, session_id):
                return "defer"
            request = self._request_for_run(db, run)
            if run.state == RunState.STOPPING and request.state == RequestState.DISPATCHING:
                return "withdrawn"
            if run.state != RunState.DISPATCHING:
                return "defer"
            run.state = RunState.RUNNING
            request.state = RequestState.RUNNING
            return "accepted"

    def matches_run_identity(self, *, run_id: str, request_id: str, owner_epoch: int,
                             user_id: str, agent_id: str, session_id: str) -> bool:
        with Session(self.engine) as db:
            run = db.get(Run, run_id)
            return run is not None and (
                run.request_id, run.owner_epoch, run.user_id, run.agent_id, run.session_id
            ) == (request_id, owner_epoch, user_id, agent_id, session_id)

    def request_text(self, request_id: str) -> str:
        with Session(self.engine) as db:
            return db.get_one(Request, request_id).text

    def request_origin(self, request_id: str) -> str:
        with Session(self.engine) as db:
            return db.get_one(Request, request_id).origin

    def record_shutdown(self, run_ids: list[str]) -> None:
        """Retain stop intent for the caller's locally owned asyncio runs.

        The shutdown caller cancels these tasks after this commit. This is not
        evidence that execution has stopped; the native terminal receipt
        remains required.
        """
        with Session(self.engine) as db, db.begin():
            for run_id in run_ids:
                run = db.get_one(Run, run_id)
                if run.state == RunState.TERMINAL:
                    continue
                command_id = f"shutdown:{run_id}"
                if db.get(Command, command_id) is None:
                    db.add(Command(command_id=command_id, run_id=run_id,
                                   request_id=run.request_id, kind="shutdown", state=CommandState.PENDING))

    def record_shutdown_timeout(self, run_ids: list[str]) -> None:
        """Retain uncertainty before escalating shutdown; never invent a receipt."""
        self.record_shutdown(run_ids)
        with Session(self.engine) as db, db.begin():
            for run_id in run_ids:
                run = db.get_one(Run, run_id)
                if run.state == RunState.TERMINAL:
                    continue
                run.state = RunState.RECOVERY
                run.outcome = "interrupted"
                run.persisted = False
                run.owner_stopped = False

    def request_cancel(self, *, command_id: str, expected_run_id: str, owner_epoch: int) -> str:
        if not command_id or not expected_run_id:
            raise IdentityError("command_id and expected_run_id are required")
        with Session(self.engine) as db, db.begin():
            run = db.get(Run, expected_run_id)
            if run is None or run.owner_epoch != owner_epoch:
                return "stale"
            cursor = self._cursor(db, run.user_id, run.agent_id, run.session_id)
            db.refresh(run)
            command = db.get(Command, command_id)
            if command is not None and (command.run_id != run.run_id or command.kind != "cancel"):
                raise IdentityError("command_id belongs to a different operation")
            if cursor.active_run_id != run.run_id:
                return "already_terminal" if run.state == RunState.TERMINAL else "stale"
            return self._cancel(db, command_id, run.run_id, run.request_id)

    def accept_cancel_delivery(self, *, command_id: str, expected_run_id: str, owner_epoch: int) -> str:
        """Accept one native delivery of an already-persisted stop command."""
        with Session(self.engine) as db, db.begin():
            command = db.get(Command, command_id)
            if command is not None:
                if command.run_id != expected_run_id or command.kind != "cancel":
                    raise IdentityError("command_id belongs to a different operation")
                run = self._run(db, expected_run_id, owner_epoch)
                return "duplicate" if run.state != RunState.TERMINAL else "already_terminal"
        return self.request_cancel(command_id=command_id, expected_run_id=expected_run_id, owner_epoch=owner_epoch)

    def pending_cancels(self, *, user_id: str, agent_id: str, session_id: str) -> list[PendingCancel]:
        """Retry only identified commands whose delivery remains unconfirmed."""
        with Session(self.engine) as db:
            rows = db.execute(select(Command, Run).join(Run, Command.run_id == Run.run_id).where(
                Run.user_id == user_id, Run.agent_id == agent_id, Run.session_id == session_id,
                Run.state != RunState.TERMINAL, Command.kind == "cancel",
                Command.state.in_([CommandState.PENDING, CommandState.DELIVERING]),
            )).all()
            return [PendingCancel(command.command_id, Allocation(
                run.run_id, run.request_id, run.owner_epoch, run.user_id, run.agent_id, run.session_id,
            )) for command, run in rows]

    def begin_cancel_delivery(self, *, command_id: str, expected_run_id: str, owner_epoch: int) -> bool:
        with Session(self.engine) as db, db.begin():
            run = self._run(db, expected_run_id, owner_epoch)
            command = db.get_one(Command, command_id)
            if command.run_id != run.run_id or command.kind != "cancel":
                raise IdentityError("command_id belongs to a different operation")
            if run.state == RunState.TERMINAL or command.state not in {
                CommandState.PENDING, CommandState.DELIVERING,
            }:
                return False
            command.state = CommandState.DELIVERING
            return True

    def record_cancel_delivery(self, *, command_id: str, expected_run_id: str,
                               owner_epoch: int, response: str) -> None:
        """Delivery acknowledgment never substitutes for a persisted terminal receipt."""
        if response not in {"accepted", "duplicate", "stale", "already_terminal"}:
            raise ValueError("unknown native stop response")
        with Session(self.engine) as db, db.begin():
            run = self._run(db, expected_run_id, owner_epoch)
            command = db.get_one(Command, command_id)
            if command.run_id != run.run_id or command.kind != "cancel":
                raise IdentityError("command_id belongs to a different operation")
            if command.state == CommandState.DELIVERING and response == "accepted":
                command.state = CommandState.DELIVERED

    def acknowledge_terminal(self, *, run_id: str, owner_epoch: int, outcome: str,
                             persisted: bool, owner_stopped: bool, failure_reason: dict | None = None) -> RunState:
        if outcome not in {"completed", "interrupted", "failed"}:
            raise ValueError("outcome must be completed, interrupted, or failed")
        with Session(self.engine) as db, db.begin():
            run = self._run(db, run_id, owner_epoch)
            if run.state == RunState.TERMINAL:
                if (run.outcome, run.persisted, run.owner_stopped) != (outcome, persisted, owner_stopped):
                    raise ValueError("terminal receipt conflicts with the persisted terminal receipt")
                return RunState.TERMINAL
            run.persisted = persisted
            run.owner_stopped = owner_stopped
            run.outcome = outcome
            run.failure_reason = failure_reason if outcome == "failed" else None
            cursor = self._cursor(db, run.user_id, run.agent_id, run.session_id)
            if not persisted and owner_stopped and outcome == "interrupted" and self._stopped_by_user(db, run_id):
                # The native run persists everything it did in the `finally`
                # of its execution step, so a cancelled run that never
                # persisted was stopped while it was still being prepared:
                # nothing ran and nothing was saved. The confirmed stop is the outcome.
                self._close_not_executed(db, run, cursor)
            elif not persisted:
                run.state = RunState.RECOVERY
            elif not owner_stopped:
                run.state = RunState.STOPPING
            else:
                run.state = RunState.TERMINAL
                self._request_for_run(db, run).state = RequestState.TERMINAL
                self._acknowledge_commands(db, run_id)
                if cursor.active_run_id == run_id:
                    cursor.active_run_id = None
            return RunState(run.state)

    def finalize_withdrawn_before_execution(self, *, run_id: str, request_id: str, owner_epoch: int,
                                            user_id: str, agent_id: str, session_id: str) -> RunState:
        """Close only an exact stopping allocation that never reached execution."""
        with Session(self.engine) as db, db.begin():
            run = self._run(db, run_id, owner_epoch)
            if (run.request_id, run.user_id, run.agent_id, run.session_id) != (
                request_id, user_id, agent_id, session_id,
            ):
                raise IdentityError("withdrawal source identity does not match")
            if run.state != RunState.STOPPING:
                raise ValueError("only an exact stopping allocation may be withdrawn before execution")
            run.outcome = "interrupted"
            run.owner_stopped = True
            self._close_not_executed(db, run, self._cursor(db, user_id, agent_id, session_id))
            return RunState.TERMINAL

    # Startup recovery settles what a stopped Service left behind. Callers hold
    # the exclusive startup lock, so no owner_epoch is checked: the previous
    # owner is gone. The session row lock still orders these writes against
    # input the serving process accepts meanwhile.

    def unsettled_runs(self) -> list[str]:
        with Session(self.engine) as db:
            return list(db.scalars(select(Run.run_id).where(Run.state != RunState.TERMINAL)))

    def settle_restart_run(self, run_id: str) -> None:
        """End a dead owner's run as interrupted; its persisted flag stays as recorded."""
        with Session(self.engine) as db, db.begin():
            run = db.get_one(Run, run_id)
            cursor = self._cursor(db, run.user_id, run.agent_id, run.session_id)
            db.refresh(run)
            if run.state == RunState.TERMINAL:
                return
            run.state = RunState.TERMINAL
            run.outcome = "interrupted"
            run.owner_stopped = True
            self._request_for_run(db, run).state = RequestState.TERMINAL
            if cursor.active_run_id == run_id:
                cursor.active_run_id = None
            self._acknowledge_commands(db, run_id)

    def queued_sources(self) -> list[tuple[str, str, str]]:
        """Sessions with queued input, for dispatch after recovery.

        Deleted sessions keep their retained input undispatched, and only a
        user's main assistant is ever dispatched.
        """
        with Session(self.engine) as db:
            rows = db.execute(select(Request.user_id, Request.agent_id, Request.session_id).where(
                Request.state == RequestState.QUEUED,
                ~select(SessionTombstone.session_id).where(SessionTombstone.session_id == Request.session_id).exists(),
            ).distinct()).all()
        return [tuple(row) for row in rows if row.agent_id == leader_id_for_user(row.user_id)]

    def run_state(self, run_id: str) -> RunState:
        with Session(self.engine) as db:
            return RunState(db.get_one(Run, run_id).state)

    def _cancel(self, db: Session, command_id: str, run_id: str, request_id: str) -> str:
        self._command_belongs_to_request(db, command_id, request_id)
        existing = db.get(Command, command_id)
        if existing is not None:
            if (existing.run_id, existing.request_id, existing.kind) != (run_id, request_id, "cancel"):
                raise IdentityError("command_id belongs to a different operation")
            return "duplicate"
        run = db.get_one(Run, run_id)
        if run.state == RunState.RECOVERY and run.owner_stopped:
            # The owner already reported that it stopped, so no receipt can
            # follow a stop; recovery already lets the next allocation replace it.
            db.add(Command(command_id=command_id, run_id=run_id, request_id=request_id,
                           kind="cancel", state=CommandState.ACKNOWLEDGED))
            return "already_terminal"
        prior = db.scalar(select(Command).where(
            Command.run_id == run_id, Command.kind == "cancel",
            Command.state.in_([CommandState.PENDING, CommandState.DELIVERING, CommandState.DELIVERED]),
        ))
        if prior is not None:
            db.add(Command(command_id=command_id, run_id=run_id, request_id=request_id,
                           kind="cancel", state=CommandState.COALESCED, coalesced_to=prior.command_id))
            return "already_stopping"
        db.add(Command(command_id=command_id, run_id=run_id, request_id=request_id,
                       kind="cancel", state=CommandState.PENDING))
        run.state = RunState.STOPPING
        return "accepted"

    @staticmethod
    def _stopped_by_user(db: Session, run_id: str) -> bool:
        kinds = set(db.scalars(select(Command.kind).where(Command.run_id == run_id)))
        return "cancel" in kinds and "shutdown" not in kinds

    def _close_not_executed(self, db: Session, run: Run, cursor: SessionCursor) -> None:
        """End a run that stopped before execution, with durable evidence that it never ran."""
        run.state = RunState.TERMINAL
        self._request_for_run(db, run).state = RequestState.TERMINAL
        command_id = f"{NOT_EXECUTED}:{run.run_id}"
        if db.get(Command, command_id) is None:
            db.add(Command(command_id=command_id, run_id=run.run_id, request_id=run.request_id,
                           kind=NOT_EXECUTED, state=CommandState.ACKNOWLEDGED))
            db.flush()
        self._acknowledge_commands(db, run.run_id)
        if cursor.active_run_id == run.run_id:
            cursor.active_run_id = None

    @staticmethod
    def _acknowledge_commands(db: Session, run_id: str) -> None:
        for command in db.scalars(select(Command).where(Command.run_id == run_id)):
            command.state = CommandState.ACKNOWLEDGED

    def _cursor(self, db: Session, user_id: str, agent_id: str, session_id: str) -> SessionCursor:
        # The first concurrent request may create this row. ON CONFLICT waits
        # for that transaction before the shared row can be locked.
        db.execute(postgres_insert(SessionCursor).values(
            user_id=user_id, agent_id=agent_id, session_id=session_id,
        ).on_conflict_do_nothing())
        return db.scalars(select(SessionCursor).where(
            SessionCursor.user_id == user_id, SessionCursor.agent_id == agent_id,
            SessionCursor.session_id == session_id,
        ).with_for_update().execution_options(populate_existing=True)).one()

    @staticmethod
    def _validate_identity(*parts: str) -> None:
        if any(not isinstance(part, str) or not part for part in parts):
            raise IdentityError("source identities must be non-empty strings")

    @staticmethod
    def _same_request(request: Request, user_id: str, agent_id: str, session_id: str, text: str,
                      origin: str = "text") -> None:
        if (request.origin, request.user_id, request.agent_id, request.session_id, request.text) != (
                origin, user_id, agent_id, session_id, text):
            raise IdentityError("request_id was reused with a different source identity or payload")

    @staticmethod
    def _owned_request(db: Session, user_id: str, agent_id: str, session_id: str, request_id: str) -> Request:
        request = db.get(Request, request_id)
        if request is None or (request.user_id, request.agent_id, request.session_id) != (
                user_id, agent_id, session_id):
            raise NoResultFound("request not found in this session")
        return request

    @staticmethod
    def _command_belongs_to_request(db: Session, command_id: str, request_id: str) -> None:
        command = db.get(Command, command_id)
        if command is not None and command.request_id != request_id:
            raise IdentityError("command_id belongs to a different request")

    def _run(self, db: Session, run_id: str, owner_epoch: int) -> Run:
        run = db.get_one(Run, run_id)
        self._cursor(db, run.user_id, run.agent_id, run.session_id)
        db.refresh(run)
        if run.owner_epoch != owner_epoch:
            raise IdentityError("run owner identity does not match")
        return run

    @staticmethod
    def _request_for_run(db: Session, run: Run) -> Request:
        return db.get_one(Request, run.request_id)
