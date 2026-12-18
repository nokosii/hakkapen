"""Internal request and response shapes of the Agent Service."""
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from hakka_common.errors import USER_ID_PATTERN

from .models import LANGUAGE_SOURCES, SPOKEN_LANGUAGES, VOICE_FAILURES
from .session_settings import Dialect

SpokenLanguage = Literal[SPOKEN_LANGUAGES]
LanguageSource = Literal[LANGUAGE_SOURCES]
VoiceFailure = Literal[VOICE_FAILURES]


class UserIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(pattern=USER_ID_PATTERN)


class SessionCreation(UserIdentity):
    dialect: Dialect = "sixian"


class SessionUpdate(UserIdentity):
    dialect: Dialect


class SessionSummary(BaseModel):
    session_id: UUID
    title: str | None
    created_at: datetime
    activity_at: datetime


class MessagePage(BaseModel):
    items: list[dict[str, Any]]
    next_cursor: str | None
    has_more: bool


class PendingRequest(BaseModel):
    request_id: UUID
    accepted_seq: int
    text: str
    status: Literal["queued", "running"]
    run_id: str | None


class PendingRequests(BaseModel):
    requests: list[PendingRequest]
    active_run_id: str | None = None


class TextPromotionResponse(BaseModel):
    request_id: UUID
    session_id: UUID
    status: Literal["promoted", "accepted", "already_stopping", "stale", "dispatching", "running", "terminal"]


class TextCancellationResponse(BaseModel):
    session_id: UUID
    command_id: UUID
    expected_run_id: UUID
    status: Literal["accepted", "already_stopping", "already_ended", "stale"]


class SessionResponse(BaseModel):
    session_id: UUID
    dialect: Dialect = "sixian"


class TextSubmission(UserIdentity):
    request_id: UUID
    session_id: UUID
    text: str = Field(min_length=1, max_length=32000)

    @field_validator("text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


class ReplyUnit(BaseModel):
    """One unit of a Hakka voice turn's reply, as shown and spoken (ADR-0017).

    `language` is `hak`, or `zh` for a unit whose translation failed: it is
    shown and spoken in the Mandarin the assistant wrote and carries `label`.
    """
    index: int
    language: Literal["hak", "zh"]
    dialect: Dialect
    text: str
    label: str | None = None


class TextAcceptance(BaseModel):
    request_id: UUID
    session_id: UUID
    accepted_seq: int
    run_id: str | None = None
    status: Literal["queued", "running", "completed", "cancelled", "failed", "interrupted"]
    reply: str | None = None
    # A completed Hakka voice turn's reply as its units, in order; `reply` is their text.
    units: list[ReplyUnit] | None = None
    active_run_id: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"] = "ok"
    recovery: Literal["pending", "unresolved"] | None = None
    # Hakka reply translation has failed several times in a row (#13).
    translation: Literal["failing"] | None = None


class HistoryQuery(UserIdentity):
    cursor: str | None = Field(default=None, max_length=2048)
    limit: int = Field(default=50, ge=1, le=100)


class TextPromotion(UserIdentity):
    request_id: UUID
    session_id: UUID
    command_id: UUID
    expected_run_id: UUID | None = None


class TextCancellation(UserIdentity):
    session_id: UUID
    command_id: UUID
    expected_run_id: UUID


# --- voice (#12): the voice worker's internal transport ----------------------

class VoiceEvent(UserIdentity):
    """One notice of the voice worker about one utterance (Morari VoiceEvent)."""
    session_id: UUID
    request_id: UUID
    event: Literal["start", "end", "final", "failed", "abandoned"]
    command_id: UUID | None = None
    expected_run_id: UUID | None = None
    text: str | None = Field(default=None, max_length=32000)
    # The final's spoken language and where it came from (selected or identified).
    language: SpokenLanguage | None = None
    language_source: LanguageSource | None = None
    # A Hakka final's dialect: the session dialect its recognition used.
    dialect: Dialect | None = None

    @model_validator(mode="after")
    def validate_event(self):
        if self.event == "start" and (self.command_id is None or self.command_id == self.request_id):
            raise ValueError("speech start requires a separate command identity")
        if self.event == "final" and (self.text is None or not self.text.strip()):
            raise ValueError("final transcript must contain text")
        return self


class VoiceStatusQuery(UserIdentity):
    session_id: UUID
    request_id: UUID


class VoiceStatus(TextAcceptance):
    # True only for a completed reply that may be spoken.
    tts_eligible: bool = False
    failure: VoiceFailure | None = None


class VoiceSession(UserIdentity):
    session_id: UUID


class VoiceSessionStatus(VoiceSession):
    active_run_id: str | None = None
    # The session's Hakka dialect, for Hakka recognition (#13).
    dialect: Dialect = "sixian"


class VoiceAdmission(UserIdentity):
    """A voice pass's identity, from its signed metadata, for the join check."""
    session_id: UUID
    key_id: str = Field(min_length=1, max_length=64)
    credential_at: datetime
    # Sent for a first join only: an unused pass admits nobody from this time on.
    expires_at: datetime | None = None
    # When the pass was first used: its room's creation time (LiveKit's clock). Then a
    # worker taking over a call that began in time is not refused; without it, now.
    used_at: datetime | None = None


class VoiceAdmissionResult(BaseModel):
    admitted: bool
    reason: Literal["ok", "api_key_revoked", "user_revoked", "session_not_found", "pass_expired"]


class ConsoleSessionSummary(BaseModel):
    """One session in the console's cross-user list; deleted sessions are included and marked."""
    session_id: UUID
    user_id: str
    title: str | None
    created_at: datetime
    activity_at: datetime
    message_count: int
    deleted: bool
    deleted_at: datetime | None


class ConsoleSessionPage(BaseModel):
    items: list[ConsoleSessionSummary]
    has_more: bool
