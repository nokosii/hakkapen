"""Durable Coordinator tables and the ORM base every V2 Service table shares.

Ported from Morari agent/service/models.py without the background-result,
internal-trigger and timing tables. Alembic revisions under service/alembic
are written by hand; these models must match the head schema.
"""
from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from time import time

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint, event, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class RequestState(StrEnum):
    # A voice utterance accepted at its speech start, waiting for its final text.
    WAITING_INPUT = "waiting_input"
    QUEUED = "queued"
    DISPATCHING = "dispatching"
    RUNNING = "running"
    TERMINAL = "terminal"


class RunState(StrEnum):
    DISPATCHING = "dispatching"
    RUNNING = "running"
    STOPPING = "stopping"
    TERMINAL = "terminal"
    RECOVERY = "recovery"


class CommandState(StrEnum):
    PENDING = "pending"
    COALESCED = "coalesced"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    ACKNOWLEDGED = "acknowledged"


class SessionCursor(Base):
    __tablename__ = "coordinator_session_cursors"

    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    agent_id: Mapped[str] = mapped_column(String, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, primary_key=True)
    next_accepted_seq: Mapped[int] = mapped_column(Integer, default=1)
    active_run_id: Mapped[str | None] = mapped_column(String, nullable=True)


class Request(Base):
    __tablename__ = "coordinator_requests"

    request_id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[str] = mapped_column(String, nullable=False)
    agent_id: Mapped[str] = mapped_column(String, nullable=False)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    origin: Mapped[str] = mapped_column(String, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    accepted_seq: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False, default=RequestState.QUEUED)
    promoted: Mapped[bool] = mapped_column(default=False, nullable=False)
    run_id: Mapped[str | None] = mapped_column(String, nullable=True)

    __table_args__ = (UniqueConstraint("user_id", "agent_id", "session_id", "accepted_seq"),)


class Run(Base):
    __tablename__ = "coordinator_runs"

    run_id: Mapped[str] = mapped_column(String, primary_key=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("coordinator_requests.request_id"), nullable=False)
    user_id: Mapped[str] = mapped_column(String, nullable=False)
    agent_id: Mapped[str] = mapped_column(String, nullable=False)
    session_id: Mapped[str] = mapped_column(String, nullable=False)
    owner_epoch: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False, default=RunState.DISPATCHING)
    persisted: Mapped[bool] = mapped_column(default=False, nullable=False)
    owner_stopped: Mapped[bool] = mapped_column(default=False, nullable=False)
    outcome: Mapped[str | None] = mapped_column(String, nullable=True)
    failure_reason: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # UTC Unix seconds of the last change of state or owner_stopped.
    state_changed_at: Mapped[float | None] = mapped_column(Float, nullable=True, default=time)


@event.listens_for(Run.state, "set", active_history=True)
@event.listens_for(Run.owner_stopped, "set", active_history=True)
def _stamp_state_change(run, value, previous, _initiator):
    # Every ORM write of either column goes through here; the same value keeps the stamp.
    if value != previous:
        run.state_changed_at = time()


class Command(Base):
    __tablename__ = "coordinator_commands"

    command_id: Mapped[str] = mapped_column(String, primary_key=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("coordinator_runs.run_id"), nullable=False)
    request_id: Mapped[str] = mapped_column(ForeignKey("coordinator_requests.request_id"), nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    state: Mapped[str] = mapped_column(String, nullable=False)
    coalesced_to: Mapped[str | None] = mapped_column(String, nullable=True)


# The one definition of an utterance's values; schemas and the Coordinator use these.
# The spoken language of an accepted final, where it came from, and why an
# utterance never became a turn.
SPOKEN_LANGUAGES = ("zh", "en", "hak")
LANGUAGE_SOURCES = ("manual", "auto")
VOICE_FAILURES = ("failed", "abandoned", "timeout")


class VoiceInput(Base):
    """One spoken utterance (Morari VoiceInput, without its timing columns).

    Accepted at speech start with the run it may interrupt; its text arrives
    with the final transcript, before `deadline`, or it fails.
    """

    __tablename__ = "coordinator_voice_inputs"

    request_id: Mapped[str] = mapped_column(ForeignKey("coordinator_requests.request_id"), primary_key=True)
    command_id: Mapped[str] = mapped_column(String, unique=True)
    expected_run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    # UTC Unix seconds by which the final transcript must arrive.
    deadline: Mapped[float | None] = mapped_column(Float, nullable=True)
    # "failed", "abandoned" or "timeout"; None while usable.
    failure: Mapped[str | None] = mapped_column(String, nullable=True)
    # Spoken language of the accepted final (zh, en or hak); null until then.
    language: Mapped[str | None] = mapped_column(String, nullable=True)
    # "manual" when the user selected the language, "auto" when it was identified.
    language_source: Mapped[str | None] = mapped_column(String, nullable=True)
    # A Hakka final's dialect: the session's dialect its recognition used. The
    # turn's reply is translated in it and the worker speaks it in it (#13).
    dialect: Mapped[str | None] = mapped_column(String, nullable=True)


class ReplyUnitRow(Base):
    """One unit of a Hakka voice turn's reply (ADR-0017), written as soon as it is translated.

    ``reply_id`` is the native assistant message the unit's text belongs to;
    ``source`` is the Mandarin the assistant wrote, ``display`` what was shown
    and spoken: the Hakka translation, or ``source`` itself when ``language``
    is ``zh`` because its translation failed.
    """

    __tablename__ = "hakka_reply_units"

    request_id: Mapped[str] = mapped_column(ForeignKey("coordinator_requests.request_id"), primary_key=True)
    unit_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    session_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    reply_id: Mapped[str] = mapped_column(String, nullable=False)
    language: Mapped[str] = mapped_column(String, nullable=False)
    dialect: Mapped[str] = mapped_column(String, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    display: Mapped[str] = mapped_column(Text, nullable=False)


class TextReceipt(Base):
    """A request's streamed reply and, once terminal, its frozen response."""

    __tablename__ = "hakka_text_receipts"

    request_id: Mapped[str] = mapped_column(String, ForeignKey("coordinator_requests.request_id"), primary_key=True)
    reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    response: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class SessionTombstone(Base):
    """A deleted session: data is kept, the session is hidden."""

    __tablename__ = "hakka_session_tombstones"

    session_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    deleted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"),
    )


class SessionSettings(Base):
    """Per-session assistant settings the caller or the conversation can change.

    The dialect is read when a run starts, so a change applies from the next
    turn. A missing row means every default (sixian).
    """

    __tablename__ = "hakka_session_settings"

    session_id: Mapped[str] = mapped_column(String(255), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    dialect: Mapped[str] = mapped_column(String(16), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("CURRENT_TIMESTAMP"),
    )
