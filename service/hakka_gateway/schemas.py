"""Public request, response and stream-event shapes, documented in OpenAPI."""
import json
from datetime import datetime
from typing import Any, Literal, Union
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, create_model, field_validator
from pydantic.json_schema import models_json_schema

EXAMPLE_SESSION = "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11"
EXAMPLE_REQUEST = "3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d"
EXAMPLE_CURSOR = "as1.WyI4ZjE0ZTQ1Zi1jZWVhLTRlN2EtOWEzYi0yZjZjMWQ1YjBhMTEiXQ=="


class Health(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"status": "ok"}]})

    status: Literal["ok", "degraded"] = Field(description="Only this; details stay on the internal network.")


Dialect = Literal["sixian", "hailu"]
DIALECT_DESCRIPTION = (
    "The session's Hakka dialect: `sixian` (四縣, the default) or `hailu` (海陸). Translation uses it; "
    "a change applies from the session's next message. The user can also change it by asking the assistant.")


class SessionCreation(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{"dialect": "hailu"}]})

    dialect: Dialect = Field(default="sixian", description=DIALECT_DESCRIPTION)


class SessionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{"dialect": "hailu"}]})

    dialect: Dialect = Field(description=DIALECT_DESCRIPTION)


class SessionCreated(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"session_id": EXAMPLE_SESSION, "dialect": "sixian"}]})

    session_id: UUID = Field(description="The new session's ID.", examples=[EXAMPLE_SESSION])
    dialect: Dialect = Field(default="sixian", description=DIALECT_DESCRIPTION)


class SessionSettings(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{"session_id": EXAMPLE_SESSION, "dialect": "hailu"}]})

    session_id: UUID = Field(description="The session's ID.", examples=[EXAMPLE_SESSION])
    dialect: Dialect = Field(description=DIALECT_DESCRIPTION)


class TextSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "request_id": EXAMPLE_REQUEST, "session_id": EXAMPLE_SESSION, "text": "「你好」客語怎麼講？"}]})

    request_id: UUID = Field(description=(
        "Your own UUID for this message. Sending the same request ID again never runs the message twice: "
        "the stream then carries only `sync_required` with the request's current state. Reusing it for a "
        "different message or session is 409."))
    session_id: UUID = Field(description="A session of this user, from `POST /api/v2/assistant/sessions`.")
    text: str = Field(min_length=1, max_length=32000, description="The user's message, 1-32000 characters.")

    @field_validator("text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("text must not be blank")
        return value


class ReplyUnit(BaseModel):
    """One unit of a Hakka voice turn's reply, as shown and spoken (ADR-0017)."""
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"index": 0, "language": "hak", "dialect": "sixian", "text": "今晡日天時恁好。"},
        {"index": 1, "language": "zh", "dialect": "sixian", "text": "記得帶傘。", "label": "此段為華語"}]})

    index: int = Field(description="Position in the reply, from 0.")
    language: Literal["hak", "zh"] = Field(description=(
        "`hak`: the gohakka Pro translation of the assistant's Mandarin. `zh`: that translation failed (timeout, "
        "network error, error status, malformed or empty result), so this unit is the Mandarin itself, spoken in "
        "Mandarin; show its `label`."))
    dialect: Literal["sixian", "hailu"] = Field(description="The turn's dialect: the session's when the user spoke.")
    text: str = Field(description="The unit's text as shown and spoken.")
    label: str | None = Field(default=None, description="`此段為華語` on a `zh` unit; absent otherwise.")


class TextAcceptance(BaseModel):
    """A request's durable state, carried by `accepted`, `final` and `sync_required`, and by request status."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "request_id": EXAMPLE_REQUEST, "session_id": EXAMPLE_SESSION, "accepted_seq": 1,
        "run_id": "6a1f0c2e-9b7d-4e3a-8f21-5c4d3b2a1908", "status": "completed",
        "reply": "客語講「你好」……", "active_run_id": None}]})

    request_id: UUID = Field(description="The request ID you sent.")
    session_id: UUID = Field(description="The request's session.")
    accepted_seq: int = Field(description="Order of acceptance within the session, from 1.")
    run_id: str | None = Field(default=None, description="The run that answers this request, once allocated.")
    status: Literal["queued", "running", "completed", "cancelled", "failed", "interrupted"] = Field(description=(
        "`queued`/`running` are not final. `completed` carries `reply`. `cancelled`: stopped on purpose "
        "(a confirmed stop or promotion). `failed`: the assistant could not answer. `interrupted`: the outcome "
        "is unknown (for example a restart); reload history."))
    reply: str | None = Field(default=None, description="The full reply text, only when `completed`.")
    units: list[ReplyUnit] | None = Field(default=None, description=(
        "A completed Hakka voice turn's reply as its units, in order (their texts make `reply`); `null` for every "
        "other turn."), examples=[[{"index": 0, "language": "hak", "dialect": "sixian", "text": "今晡日天時恁好。"},
                                  {"index": 1, "language": "zh", "dialect": "sixian", "text": "記得帶傘。",
                                   "label": "此段為華語"}]])
    active_run_id: str | None = Field(default=None, description="The session's running run while this one is queued.")


# --- native events inside an `event` frame (documentation; the gateway relays them untouched) ------------

_EVT = {"id": "evt-1", "created_at": "2026-11-18T08:30:01.204Z", "metadata": {}}


def _native(model_name: str, event_type: str, doc: str, example: dict, /, **fields):
    """A documented native event type: the common fields, `type` fixed to ``event_type``, plus ``fields``."""
    return create_model(
        model_name, __doc__=doc,
        __config__=ConfigDict(extra="allow", json_schema_extra={"examples": [{**_EVT, "type": event_type, **example}]}),
        id=(str, Field(description="The event's ID.", examples=["evt-1"])),
        created_at=(str, Field(description="When the event was made (UTC, ISO 8601).",
                               examples=["2026-11-18T08:30:01.204Z"])),
        metadata=(dict, Field(default_factory=dict, description="Framework metadata; ignore it.", examples=[{}])),
        type=(Literal[event_type], Field(description=f"Always `{event_type}`.", examples=[event_type])),  # type: ignore[valid-type]
        **fields)


_REPLY_ID = Field(description="The reply this event belongs to; append text only within one reply and block.",
                  examples=["msg-1"])
_BLOCK_ID = Field(description="The text block within the reply.", examples=["blk-1"])
_TOOL_CALL_ID = Field(description="The tool call this event belongs to.", examples=["call-1"])
_TOOL_NAME = Field(description="The tool's name, e.g. `hakka_translate`.", examples=["hakka_translate"])


class UnitMarker(BaseModel):
    """`unit` of a Hakka voice turn's `TEXT_BLOCK_DELTA`: the unit the delta is (ADR-0017)."""
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"index": 1, "language": "zh", "dialect": "sixian", "label": "此段為華語"}]})

    index: int = Field(description="Position in the reply, from 0.", examples=[0])
    language: Literal["hak", "zh"] = Field(description=(
        "`hak`: translated. `zh`: its translation failed, so it is the Mandarin text; show `label`."),
        examples=["hak"])
    dialect: Literal["sixian", "hailu"] = Field(description="The turn's dialect.", examples=["sixian"])
    label: str | None = Field(default=None, description="`此段為華語` on a `zh` unit; absent otherwise.",
                              examples=["此段為華語"])


ReplyStartEvent = _native(
    "ReplyStartEvent", "REPLY_START", "A reply starts.",
    {"session_id": EXAMPLE_SESSION, "reply_id": "msg-1", "name": "hakkaGPT", "role": "assistant"},
    session_id=(str, Field(description="The session.", examples=[EXAMPLE_SESSION])),
    reply_id=(str, _REPLY_ID),
    name=(str, Field(description="The speaker's name.", examples=["hakkaGPT"])),
    role=(str, Field(description="`assistant`.", examples=["assistant"])))
TextBlockStartEvent = _native(
    "TextBlockStartEvent", "TEXT_BLOCK_START", "A text block of the reply starts.",
    {"reply_id": "msg-1", "block_id": "blk-1"}, reply_id=(str, _REPLY_ID), block_id=(str, _BLOCK_ID))
TextBlockDeltaEvent = _native(
    "TextBlockDeltaEvent", "TEXT_BLOCK_DELTA",
    "New text of a block: append `delta`. In a Hakka voice turn each delta is one whole unit and carries `unit`.",
    {"reply_id": "msg-1", "block_id": "blk-1", "delta": "今晡日天時恁好。",
     "unit": {"index": 0, "language": "hak", "dialect": "sixian"}},
    reply_id=(str, _REPLY_ID), block_id=(str, _BLOCK_ID),
    delta=(str, Field(description="The new text; repeated words are legitimate, never de-duplicate.",
                      examples=["你好"])),
    unit=(UnitMarker | None, Field(default=None, description="Only in a Hakka voice turn: which unit this is.")))
TextBlockEndEvent = _native(
    "TextBlockEndEvent", "TEXT_BLOCK_END", "A text block ends; `text` is the whole block.",
    {"reply_id": "msg-1", "block_id": "blk-1", "text": "客語講「你好」……"},
    reply_id=(str, _REPLY_ID), block_id=(str, _BLOCK_ID),
    text=(str, Field(description="The block's whole text.", examples=["客語講「你好」……"])))
ToolCallStartEvent = _native(
    "ToolCallStartEvent", "TOOL_CALL_START", "The assistant starts calling a tool (show 'working…' if you like).",
    {"reply_id": "msg-1", "tool_call_id": "call-1", "tool_call_name": "hakka_translate"},
    reply_id=(str, _REPLY_ID), tool_call_id=(str, _TOOL_CALL_ID), tool_call_name=(str, _TOOL_NAME))
ToolResultStartEvent = _native(
    "ToolResultStartEvent", "TOOL_RESULT_START", "A tool's result starts.",
    {"reply_id": "msg-1", "tool_call_id": "call-1", "tool_call_name": "hakka_translate"},
    reply_id=(str, _REPLY_ID), tool_call_id=(str, _TOOL_CALL_ID), tool_call_name=(str, _TOOL_NAME))
ToolResultEndEvent = _native(
    "ToolResultEndEvent", "TOOL_RESULT_END", "A tool's result ends with its state.",
    {"reply_id": "msg-1", "tool_call_id": "call-1", "state": "success"},
    reply_id=(str, _REPLY_ID), tool_call_id=(str, _TOOL_CALL_ID),
    state=(Literal["success", "error", "interrupted", "denied", "running"],
           Field(description="How the tool call ended.", examples=["success"])))
ReplyNoticeEvent = _native(
    "ReplyNoticeEvent", "REPLY_NOTICE",
    "A notice about the reply: once per Hakka voice turn after its first unit left in Mandarin.",
    {"kind": "translation_unavailable"},
    kind=(Literal["translation_unavailable"], Field(description=(
        "`translation_unavailable`: at least one unit could not be translated and is shown in Mandarin."),
        examples=["translation_unavailable"])))
ReplyEndEvent = _native(
    "ReplyEndEvent", "REPLY_END", "A reply ends. Not the end of the turn: only the `final` frame ends a turn.",
    {"session_id": EXAMPLE_SESSION, "reply_id": "msg-1", "finished_reason": "completed", "error": None},
    session_id=(str, Field(description="The session.", examples=[EXAMPLE_SESSION])),
    reply_id=(str, _REPLY_ID),
    finished_reason=(Literal["completed", "interrupted", "exceed_max_iters", "error"],
                     Field(description="Why the reply ended.", examples=["completed"])),
    error=(dict | None, Field(default=None, description="Framework error detail when `finished_reason` is `error`.",
                              examples=[None])))


_STREAM_ID = Field(description="The data block within the reply.", examples=["blk-2"])
_MEDIA_TYPE = Field(description="The data's MIME type.", examples=["image/png"])
_DATA = Field(default=None, description="Base64 data, when inline.", examples=["iVBORw0KGgo="])
_URL = Field(default=None, description="Where the data is, when not inline.", examples=["https://example.test/a.png"])
_TOOL_CALLS = Field(description="Tool calls as stored blocks (`type` `tool_call`, `id`, `name`, `input`, `state`).",
                    examples=[[{"type": "tool_call", "id": "call-1", "name": "hakka_translate",
                                "input": "{\"text\": \"你好\"}", "state": "pending"}]])
_SKIPPABLE = " hakkaGPT does not use it today; ignore it for display."

ModelCallStartEvent = _native(
    "ModelCallStartEvent", "MODEL_CALL_START", "The assistant starts one model call. Not for display.",
    {"reply_id": "msg-1", "model_name": "google/gemini-3.7-flash"},
    reply_id=(str, _REPLY_ID), model_name=(str, Field(description="The model.", examples=["google/gemini-3.7-flash"])))
ModelCallEndEvent = _native(
    "ModelCallEndEvent", "MODEL_CALL_END", "One model call ends, with its token counts. Not for display.",
    {"reply_id": "msg-1", "input_tokens": 1200, "output_tokens": 85, "cache_input_tokens": 0,
     "cache_creation_input_tokens": 0, "finished_reason": "completed"},
    reply_id=(str, _REPLY_ID),
    input_tokens=(int, Field(description="Input tokens.", examples=[1200])),
    output_tokens=(int, Field(description="Output tokens.", examples=[85])),
    cache_input_tokens=(int, Field(description="Input tokens read from the provider's cache.", examples=[0])),
    cache_creation_input_tokens=(int, Field(description="Input tokens written to the provider's cache.",
                                            examples=[0])),
    finished_reason=(Literal["completed", "interrupted"], Field(description="How the call ended.",
                                                                examples=["completed"])))
ThinkingBlockStartEvent = _native(
    "ThinkingBlockStartEvent", "THINKING_BLOCK_START", "The model's reasoning block starts. Not for display.",
    {"reply_id": "msg-1", "block_id": "think-1"}, reply_id=(str, _REPLY_ID), block_id=(str, _BLOCK_ID))
ThinkingBlockDeltaEvent = _native(
    "ThinkingBlockDeltaEvent", "THINKING_BLOCK_DELTA", "New reasoning text. Not for display.",
    {"reply_id": "msg-1", "block_id": "think-1", "delta": "使用者想知道……"},
    reply_id=(str, _REPLY_ID), block_id=(str, _BLOCK_ID),
    delta=(str, Field(description="New reasoning text.", examples=["使用者想知道……"])))
ThinkingBlockEndEvent = _native(
    "ThinkingBlockEndEvent", "THINKING_BLOCK_END", "The reasoning block ends. Not for display.",
    {"reply_id": "msg-1", "block_id": "think-1"}, reply_id=(str, _REPLY_ID), block_id=(str, _BLOCK_ID))
DataBlockStartEvent = _native(
    "DataBlockStartEvent", "DATA_BLOCK_START", "A data block (image, audio, file) starts." + _SKIPPABLE,
    {"reply_id": "msg-1", "block_id": "blk-2", "media_type": "image/png", "name": "a.png"},
    reply_id=(str, _REPLY_ID), block_id=(str, _STREAM_ID), media_type=(str, _MEDIA_TYPE),
    name=(str | None, Field(default=None, description="The data's name.", examples=["a.png"])))
DataBlockDeltaEvent = _native(
    "DataBlockDeltaEvent", "DATA_BLOCK_DELTA", "Content of a data block." + _SKIPPABLE,
    {"reply_id": "msg-1", "block_id": "blk-2", "media_type": "image/png", "data": "iVBORw0KGgo=", "url": None},
    reply_id=(str, _REPLY_ID), block_id=(str, _STREAM_ID), media_type=(str, _MEDIA_TYPE),
    data=(str | None, _DATA), url=(str | None, _URL))
DataBlockEndEvent = _native(
    "DataBlockEndEvent", "DATA_BLOCK_END", "A data block ends." + _SKIPPABLE,
    {"reply_id": "msg-1", "block_id": "blk-2"}, reply_id=(str, _REPLY_ID), block_id=(str, _STREAM_ID))
HintBlockEvent = _native(
    "HintBlockEvent", "HINT_BLOCK", "A note for the model, not for the user: never display it.",
    {"reply_id": "msg-1", "block_id": "hint-1", "source": "system", "hint": "請用四縣腔。"},
    reply_id=(str, _REPLY_ID), block_id=(str, _BLOCK_ID),
    source=(str | None, Field(default=None, description="Where the hint came from.", examples=["system"])),
    hint=(str | list[dict], Field(description="The hint: text, or a list of text/data blocks.",
                                  examples=["請用四縣腔。"])))
ToolCallDeltaEvent = _native(
    "ToolCallDeltaEvent", "TOOL_CALL_DELTA", "More of a tool call's input (JSON text). Not for display.",
    {"reply_id": "msg-1", "tool_call_id": "call-1", "delta": "{\"text\": \"你好\"}"},
    reply_id=(str, _REPLY_ID), tool_call_id=(str, _TOOL_CALL_ID),
    delta=(str, Field(description="More input JSON text.", examples=["{\"text\": \"你好\"}"])))
ToolCallEndEvent = _native(
    "ToolCallEndEvent", "TOOL_CALL_END", "A tool call's input is complete; the tool runs next.",
    {"reply_id": "msg-1", "tool_call_id": "call-1"}, reply_id=(str, _REPLY_ID), tool_call_id=(str, _TOOL_CALL_ID))
ToolResultTextDeltaEvent = _native(
    "ToolResultTextDeltaEvent", "TOOL_RESULT_TEXT_DELTA",
    "Text of a tool's result. Optional to display; the stored history has the whole result.",
    {"reply_id": "msg-1", "tool_call_id": "call-1", "delta": "你好"},
    reply_id=(str, _REPLY_ID), tool_call_id=(str, _TOOL_CALL_ID),
    delta=(str, Field(description="More result text.", examples=["你好"])))
ToolResultDataDeltaEvent = _native(
    "ToolResultDataDeltaEvent", "TOOL_RESULT_DATA_DELTA", "Data of a tool's result." + _SKIPPABLE,
    {"reply_id": "msg-1", "tool_call_id": "call-1", "block_id": "blk-3", "media_type": "image/png",
     "data": "iVBORw0KGgo=", "url": None},
    reply_id=(str, _REPLY_ID), tool_call_id=(str, _TOOL_CALL_ID), block_id=(str, _STREAM_ID),
    media_type=(str, _MEDIA_TYPE), data=(str | None, _DATA), url=(str | None, _URL))
ExceedMaxItersEvent = _native(
    "ExceedMaxItersEvent", "EXCEED_MAX_ITERS",
    "The assistant hit its step limit; the reply ends without finishing. The turn's outcome is in `final`.",
    {"reply_id": "msg-1", "name": "hakkaGPT"},
    reply_id=(str, _REPLY_ID), name=(str, Field(description="The assistant's name.", examples=["hakkaGPT"])))
RequireUserConfirmEvent = _native(
    "RequireUserConfirmEvent", "REQUIRE_USER_CONFIRM", "Tool calls that wait for the user's confirmation." + _SKIPPABLE,
    {"reply_id": "msg-1", "tool_calls": _TOOL_CALLS.examples[0]},
    reply_id=(str, _REPLY_ID), tool_calls=(list[dict], _TOOL_CALLS))
RequireExternalExecutionEvent = _native(
    "RequireExternalExecutionEvent", "REQUIRE_EXTERNAL_EXECUTION",
    "Tool calls to be run outside the assistant." + _SKIPPABLE,
    {"reply_id": "msg-1", "tool_calls": _TOOL_CALLS.examples[0]},
    reply_id=(str, _REPLY_ID), tool_calls=(list[dict], _TOOL_CALLS))
UserConfirmResultEvent = _native(
    "UserConfirmResultEvent", "USER_CONFIRM_RESULT", "The user's answers to `REQUIRE_USER_CONFIRM`." + _SKIPPABLE,
    {"reply_id": "msg-1", "confirm_results": [{"confirmed": True, "tool_call": _TOOL_CALLS.examples[0][0]}]},
    reply_id=(str, _REPLY_ID),
    confirm_results=(list[dict], Field(description="Each `{confirmed, tool_call, rules}`.",
                                       examples=[[{"confirmed": True, "tool_call": _TOOL_CALLS.examples[0][0]}]])))
ExternalExecutionResultEvent = _native(
    "ExternalExecutionResultEvent", "EXTERNAL_EXECUTION_RESULT",
    "Results of `REQUIRE_EXTERNAL_EXECUTION`." + _SKIPPABLE,
    {"reply_id": "msg-1", "execution_results": [{"type": "tool_result", "id": "call-1", "name": "hakka_translate",
                                                 "output": "你好", "state": "success"}]},
    reply_id=(str, _REPLY_ID),
    execution_results=(list[dict], Field(description="Tool results as stored blocks (`type` `tool_result`).",
                                         examples=[[{"type": "tool_result", "id": "call-1", "name": "hakka_translate",
                                                     "output": "你好", "state": "success"}]])))
UserInterruptEvent = _native(
    "UserInterruptEvent", "USER_INTERRUPT",
    "The run was interrupted (a stop or a promotion). Show 'stopped' only on a `cancelled` outcome in `final`.",
    {"reply_id": "msg-1"}, reply_id=(str, _REPLY_ID))
CustomEvent = _native(
    "CustomEvent", "CUSTOM", "A framework extension event." + _SKIPPABLE,
    {"name": "progress", "value": {"step": 1}},
    name=(str, Field(description="The custom event's name.", examples=["progress"])),
    value=(dict, Field(description="Its value.", examples=[{"step": 1}])))


class OtherNativeEvent(BaseModel):
    """A native event type not listed here (a later AgentScope version): ignore it for display."""
    model_config = ConfigDict(extra="allow", json_schema_extra={"examples": [{**_EVT, "type": "FUTURE_EVENT"}]})

    id: str = Field(description="The event's ID.", examples=["evt-9"])
    type: str = Field(description="The native event type, uppercase.", examples=["FUTURE_EVENT"])


# Every AgentScope event type (agentscope.event.EventType) plus hakkaGPT's REPLY_NOTICE, in stream order.
NATIVE_EVENTS = (ReplyStartEvent, ModelCallStartEvent, ThinkingBlockStartEvent, ThinkingBlockDeltaEvent,
                 ThinkingBlockEndEvent, TextBlockStartEvent, TextBlockDeltaEvent, TextBlockEndEvent,
                 DataBlockStartEvent, DataBlockDeltaEvent, DataBlockEndEvent, HintBlockEvent, ToolCallStartEvent,
                 ToolCallDeltaEvent, ToolCallEndEvent, ToolResultStartEvent, ToolResultTextDeltaEvent,
                 ToolResultDataDeltaEvent, ToolResultEndEvent, ModelCallEndEvent, ReplyNoticeEvent,
                 RequireUserConfirmEvent, UserConfirmResultEvent, RequireExternalExecutionEvent,
                 ExternalExecutionResultEvent, ExceedMaxItersEvent, UserInterruptEvent, CustomEvent, ReplyEndEvent)
NativeEvent = Union[NATIVE_EVENTS + (OtherNativeEvent,)]  # noqa: UP007 (built from the tuple)


class StreamEventFrame(BaseModel):
    """Data of an `event` frame: one native AgentScope event of this request's run."""
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"request_id": EXAMPLE_REQUEST, "session_id": EXAMPLE_SESSION, "run_id": "6a1f0c2e-9b7d-4e3a-8f21-5c4d3b2a1908",
         "event": model.model_config["json_schema_extra"]["examples"][0]} for model in NATIVE_EVENTS]})

    request_id: UUID = Field(description="The request ID you sent.")
    session_id: UUID = Field(description="The request's session.")
    run_id: str = Field(description="The run answering the request.")
    event: NativeEvent = Field(description=(
        "The native event. Types are uppercase, e.g. `REPLY_START`, `TEXT_BLOCK_START`, `TEXT_BLOCK_DELTA` "
        "(`delta` holds new text), `TEXT_BLOCK_END`, `REPLY_END`. Append a delta only within its "
        "`reply_id` and `block_id`; repeated words are legitimate. Tool activity arrives as `TOOL_CALL_*` and "
        "`TOOL_RESULT_*` events. A frame too large to send leaves out its largest fields and lists them under "
        "`truncated.omitted`; history has the full content. In a Hakka voice turn each `TEXT_BLOCK_DELTA` is "
        "one translated unit and carries `unit` (`index`, `language` `hak` or `zh`, `dialect`, and `label` "
        "`此段為華語` on a unit left in Mandarin because its translation failed); the first such unit is "
        "followed by one `REPLY_NOTICE` event with `kind` `translation_unavailable`."),
        examples=[{"type": "TEXT_BLOCK_DELTA", "id": "evt-1", "reply_id": "msg-1", "block_id": "blk-1",
                   "delta": "你好"}])


STREAM_DESCRIPTION = """\
Server-sent events (`StreamFrame`), each an `event:` line and a single JSON `data:` line:

| Event | Data | What to do |
| --- | --- | --- |
| `accepted` | `TextAcceptance` | The message is accepted; `queued` is not completion. |
| `event` | `StreamEventFrame` | Render text deltas of this request's run. |
| `final` | `TextAcceptance` | The turn is over; its `status` is the outcome. |
| `sync_required` | `TextAcceptance` | Live text is not available (a resend, or the stream fell behind): discard live text, read the request status until it is final, then reload history. |

A comment line `: keepalive` arrives at least every second while nothing else happens.

**After a disconnect** keep the request ID: re-follow it with
`GET /api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream` (it replays the whole live text
so far, so discard what you had), or read `GET .../requests/{request_id}` until its status is final.
A message is never run twice: resending it returns only `sync_required`.
"""


_RUN = "6a1f0c2e-9b7d-4e3a-8f21-5c4d3b2a1908"
_QUEUED = {"request_id": EXAMPLE_REQUEST, "session_id": EXAMPLE_SESSION, "accepted_seq": 1, "run_id": None,
           "status": "queued", "reply": None, "active_run_id": None}
_RUNNING = {**_QUEUED, "run_id": _RUN, "status": "running"}
_COMPLETED = {**_RUNNING, "status": "completed", "reply": "你好"}
_DELTA = {"request_id": EXAMPLE_REQUEST, "session_id": EXAMPLE_SESSION, "run_id": _RUN,
          "event": {"type": "TEXT_BLOCK_DELTA", "reply_id": "msg-1", "block_id": "blk-1", "delta": "你好"}}
FRAME_EXAMPLES = {"accepted": _QUEUED, "event": _DELTA, "final": _COMPLETED, "sync_required": _RUNNING}


def _frame_example(kind: str) -> dict:
    return {"examples": [{"event": kind, "data": FRAME_EXAMPLES[kind]}]}


class AcceptedFrame(BaseModel):
    """`event: accepted`."""
    model_config = ConfigDict(json_schema_extra=_frame_example("accepted"))
    event: Literal["accepted"] = Field(description="The SSE `event:` line: `accepted`.")
    data: TextAcceptance = Field(description="The SSE `data:` line, one JSON object. The request's state when accepted; `queued` is not completion.")


class EventFrame(BaseModel):
    """`event: event`."""
    model_config = ConfigDict(json_schema_extra=_frame_example("event"))
    event: Literal["event"] = Field(description="The SSE `event:` line: `event`.")
    data: StreamEventFrame = Field(description="The SSE `data:` line, one JSON object. One native event of the request's run.")


class FinalFrame(BaseModel):
    """`event: final`."""
    model_config = ConfigDict(json_schema_extra=_frame_example("final"))
    event: Literal["final"] = Field(description="The SSE `event:` line: `final`.")
    data: TextAcceptance = Field(description="The SSE `data:` line, one JSON object. The request's final state; `status` is the outcome.")


class SyncRequiredFrame(BaseModel):
    """`event: sync_required`."""
    model_config = ConfigDict(json_schema_extra=_frame_example("sync_required"))
    event: Literal["sync_required"] = Field(description="The SSE `event:` line: `sync_required`.")
    data: TextAcceptance = Field(description="The SSE `data:` line, one JSON object. The request's current state; live text is not available, so reload from status and history.")


STREAM_FRAMES = (AcceptedFrame, EventFrame, FinalFrame, SyncRequiredFrame)


def stream_components() -> dict:
    """Component schemas of the stream frames, for the OpenAPI document."""
    _, top = models_json_schema([(model, "serialization") for model in STREAM_FRAMES],
                                ref_template="#/components/schemas/{model}")
    return top.get("$defs", {})


def sse_text(*kinds: str) -> str:
    """Example stream text: one SSE frame per kind, as sent on the wire."""
    return "".join(f"event: {kind}\ndata: {json.dumps(FRAME_EXAMPLES[kind], ensure_ascii=False, separators=(',', ':'))}\n\n"
                   for kind in kinds)


def stream_response(description: str) -> dict:
    """The `200 text/event-stream` response of a stream route, with an example of each outcome."""
    return {200: {"description": description, "content": {"text/event-stream": {
        "schema": {"$ref": "#/components/schemas/StreamFrame"},
        "examples": {
            "answered": {"summary": "Accepted, streamed, finished",
                         "value": sse_text("accepted", "event", "final")},
            "sync_required": {"summary": "Live text not available: read the status, then reload history",
                              "value": sse_text("sync_required")},
        }}}}}


STREAM_FRAME_SCHEMA = {
    "description": "One server-sent event of a text stream; `event` names the kind.",
    "examples": [{"event": kind, "data": data} for kind, data in FRAME_EXAMPLES.items()],
    "oneOf": [{"$ref": f"#/components/schemas/{model.__name__}"} for model in STREAM_FRAMES],
    "discriminator": {"propertyName": "event", "mapping": {
        "accepted": "#/components/schemas/AcceptedFrame", "event": "#/components/schemas/EventFrame",
        "final": "#/components/schemas/FinalFrame", "sync_required": "#/components/schemas/SyncRequiredFrame"}},
}


EXAMPLE_RUN = "6a1f0c2e-9b7d-4e3a-8f21-5c4d3b2a1908"
EXAMPLE_COMMAND = "0e9d8c7b-6a5f-4e3d-9c2b-1a0f9e8d7c6b"
EXAMPLE_TIME = "2026-11-18T08:30:00Z"


EXAMPLE_SESSION_SUMMARY = {"session_id": EXAMPLE_SESSION, "title": "你好的客語說法", "created_at": EXAMPLE_TIME,
                           "activity_at": "2026-11-18T08:31:12Z"}


class SessionSummary(BaseModel):
    """One session in the user's list."""
    model_config = ConfigDict(json_schema_extra={"examples": [EXAMPLE_SESSION_SUMMARY]})

    session_id: UUID = Field(description="The session's ID.")
    title: str | None = Field(description=(
        "Set automatically after the session's first successful reply, from the first message, and never "
        "changed afterwards. `null` until then."))
    created_at: datetime = Field(description="When the session was created (UTC).")
    activity_at: datetime = Field(description=(
        "The latest successful reply (UTC), or `created_at` before there is one. The list is newest first by this."))


class MessagePage(BaseModel):
    """One page of a session's stored messages, oldest first."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "items": [
            {"id": "msg-1", "name": "user", "role": "user", "created_at": "2026-11-18T08:30:00.120",
             "content": [{"type": "text", "text": "「你好」客語怎麼講？"}]},
            {"id": "msg-2", "name": "hakkaGPT", "role": "assistant", "created_at": "2026-11-18T08:30:02.480",
             "finished_reason": "completed", "content": [{"type": "text", "text": "客語講「你好」……"}]}],
        "next_cursor": EXAMPLE_CURSOR, "has_more": True}]})

    items: list[dict[str, Any]] = Field(description=(
        "Stored AgentScope messages, oldest first. Each has `id`, `role` (`user` or `assistant`), `name`, "
        "`created_at` (as stored, without a time zone) and `content`, a list of blocks: `text` (`text`), "
        "`thinking`, `tool_call`, `tool_result` and `hint` (a note for the model, not for display). An "
        "assistant message has `finished_reason` (`completed`, `interrupted`, `error`, ...). A Hakka voice turn's "
        "reply shows the translated text and lists its units under `units`, as in `TextAcceptance.units`; "
        "show the `label` (`此段為華語`) of a unit left in Mandarin."))
    next_cursor: str | None = Field(description="Pass as `cursor` to read the page before this one; `null` on the first page.",
                                    examples=[EXAMPLE_CURSOR])
    has_more: bool = Field(description="Whether older messages exist.")


class PendingRequest(BaseModel):
    """One unfinished text message."""
    model_config = ConfigDict(json_schema_extra={"examples": [
        {"request_id": EXAMPLE_REQUEST, "accepted_seq": 3, "text": "「你好」客語怎麼講？", "status": "running",
         "run_id": "6a1f0c2e-9b7d-4e3a-8f21-5c4d3b2a1908"}]})

    request_id: UUID = Field(description="The request ID you sent.")
    accepted_seq: int = Field(description="Order of acceptance within the session, from 1.")
    text: str = Field(description="The message as sent.")
    status: Literal["queued", "running"] = Field(description="`running` is the one being answered now.")
    run_id: str | None = Field(description="The run answering it, once allocated; use it as `expected_run_id`.")


class PendingRequests(BaseModel):
    """The session's unfinished messages in acceptance order."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "requests": [
            {"request_id": EXAMPLE_REQUEST, "accepted_seq": 3, "text": "「你好」客語怎麼講？", "status": "running",
             "run_id": EXAMPLE_RUN},
            {"request_id": "7d6c5b4a-3f2e-4d1c-8b0a-9f8e7d6c5b4a", "accepted_seq": 4, "text": "那「謝謝」呢？",
             "status": "queued", "run_id": None}],
        "active_run_id": EXAMPLE_RUN}]})

    requests: list[PendingRequest] = Field(description="Running and queued messages, oldest first.")
    active_run_id: str | None = Field(default=None, description="The run being answered now, if any.")


class TextPromotion(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "session_id": EXAMPLE_SESSION, "request_id": "7d6c5b4a-3f2e-4d1c-8b0a-9f8e7d6c5b4a",
        "command_id": EXAMPLE_COMMAND, "expected_run_id": EXAMPLE_RUN}]})

    session_id: UUID = Field(description="The session.")
    request_id: UUID = Field(description="A queued message of this session, to answer next.")
    command_id: UUID = Field(description=(
        "Your own UUID for this promotion. Sending it again repeats nothing; reusing it for another "
        "operation is 409."))
    expected_run_id: UUID | None = Field(default=None, description=(
        "The `active_run_id` you saw. The running answer is stopped only if it is still this run; "
        "otherwise the result is `stale`. Omit when nothing was running."))


class TextPromotionResponse(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "request_id": "7d6c5b4a-3f2e-4d1c-8b0a-9f8e7d6c5b4a", "session_id": EXAMPLE_SESSION,
        "status": "accepted"}]})

    request_id: UUID = Field(description="The promoted message's request ID, as sent.")
    session_id: UUID = Field(description="The session, as sent.")
    status: Literal["promoted", "accepted", "already_stopping", "stale", "dispatching", "running", "terminal"] = \
        Field(description=(
            "`accepted`: the running answer is being stopped and this message goes next. `already_stopping`: a "
            "stop was already under way; this message goes next. `promoted`: nothing was running; it goes next. "
            "`stale`: the running answer is no longer `expected_run_id`; nothing changed, reload the pending "
            "list. `dispatching`/`running`/`terminal`: the message has already left the queue."))


class TextCancellation(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "session_id": EXAMPLE_SESSION, "command_id": EXAMPLE_COMMAND, "expected_run_id": EXAMPLE_RUN}]})

    session_id: UUID = Field(description="The session.")
    command_id: UUID = Field(description=(
        "Your own UUID for this stop. Sending it again repeats nothing; reusing it for another operation is 409."))
    expected_run_id: UUID = Field(description="The run to stop: `run_id` of the running request.")


class TextCancellationResponse(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "session_id": EXAMPLE_SESSION, "command_id": EXAMPLE_COMMAND, "expected_run_id": EXAMPLE_RUN,
        "status": "accepted"}]})

    session_id: UUID = Field(description="The session, as sent.")
    command_id: UUID = Field(description="This stop's command ID, as sent.")
    expected_run_id: UUID = Field(description="The run asked to stop, as sent.")
    status: Literal["accepted", "already_stopping", "already_ended", "stale"] = Field(description=(
        "`accepted`: the stop is under way; the request's `final` (or status) becomes `cancelled` once the run "
        "has really stopped. `already_stopping`: a stop was already under way. `already_ended`: the run had "
        "already finished; its own outcome stands. `stale`: no such run in this session."))


class UserTokenIssued(BaseModel):
    """A new short-lived user token (`POST /api/v2/auth/tokens`)."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "token": "hkt_EXAMPLE-not-a-real-token", "token_type": "Bearer", "user_id": "user-42",
        "expires_at": "2026-11-18T08:15:00Z", "expires_in": 900}]})

    token: str = Field(description="Send as `Authorization: Bearer <token>`. Shown only in this response.",
                       examples=["hkt_EXAMPLE-not-a-real-token"])
    token_type: str = Field(default="Bearer", description="Always `Bearer`.", examples=["Bearer"])
    user_id: str = Field(description="The only user this token acts for.", examples=["user-42"])
    expires_at: datetime = Field(description="When the token stops working (UTC).",
                                 examples=["2026-11-18T08:15:00Z"])
    expires_in: int = Field(description="Seconds until `expires_at`.", examples=[900])


class UserRevoked(BaseModel):
    """The result of `POST /api/v2/auth/users/revoke`."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "user_id": "user-42", "revoked_at": "2026-11-18T08:15:00Z"}]})

    user_id: str = Field(description="The revoked user.", examples=["user-42"])
    revoked_at: datetime = Field(description="Tokens of this user issued up to this time (UTC) no longer work.",
                                 examples=["2026-11-18T08:15:00Z"])


# --- voice (#12) ---------------------------------------------------------------

# What a user can select (the worker's hakka_voice.voice_pass.SELECTIONS mirrors it), and why an
# utterance never became a turn (mirrors hakka_service.models.VOICE_FAILURES).
VoiceLanguage = Literal["zh", "hak", "en", "auto"]
VoiceFailure = Literal["failed", "abandoned", "timeout"]


class VoicePassRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "session_id": EXAMPLE_SESSION, "voice_language": "zh"}]})

    session_id: UUID = Field(description="A session of this user; voice turns are stored in its history.")
    voice_language: VoiceLanguage = Field(default="zh", description=(
        "The language the user starts speaking in: `zh` (華語), `hak` (客語), `en` (English) or `auto` "
        "(identified per utterance). The assistant answers each utterance in the language it was spoken in; a "
        "客語 utterance is recognised, its reply translated and spoken in the session's dialect. "
        "Change it during the call with the room RPC `hakkagpt.voice.set_language`."))


class VoicePass(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "token": "eyJhbGciOiJIUzI1NiJ9.example.signature", "url": "wss://voice.example.test",
        "room": f"hakka-user-42-{EXAMPLE_SESSION}-1a2b3c4d", "session_id": EXAMPLE_SESSION,
        "voice_language": "zh", "expires_at": "2026-11-18T10:10:00Z"}]})

    token: str = Field(description=(
        "The LiveKit access token. Join the room with it (for example `room.connect(url, token)` of "
        "`livekit-client`) before `expires_at`; it works only for this user, this session and this room."))
    url: str = Field(description="The LiveKit server URL to connect to.")
    room: str = Field(description="The room the pass admits to: `hakka-<user ID>-<session ID>-<suffix>`.")
    session_id: UUID = Field(description="The session the voice turns go to.")
    voice_language: VoiceLanguage = Field(description="The starting language, as requested.")
    expires_at: datetime = Field(description=(
        "The pass must be used to join by then (10 minutes by default); an unused pass then stops working. "
        "Revoking the user or the API key also ends it, and ends rooms already joined within 10 seconds."))


class VoiceAbandon(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "session_id": EXAMPLE_SESSION, "request_id": EXAMPLE_REQUEST}]})

    session_id: UUID = Field(description="The session of the utterance.")
    request_id: UUID = Field(description="The utterance's `request_id`, from its `start_of_speech` room event.")


class VoiceAbandoned(BaseModel):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "request_id": EXAMPLE_REQUEST, "session_id": EXAMPLE_SESSION, "accepted_seq": 3, "status": "interrupted",
        "failure": "abandoned"}]})

    request_id: UUID = Field(description="The utterance's request ID.")
    session_id: UUID = Field(description="The utterance's session.")
    accepted_seq: int = Field(description="Order of acceptance within the session, from 1.")
    status: Literal["queued", "running", "completed", "cancelled", "failed", "interrupted"] = Field(description=(
        "The utterance's turn state, as for a text request. An utterance still waiting for its text reads as "
        "`queued`; one that never became a turn (see `failure`) ends `interrupted`."))
    failure: VoiceFailure | None = Field(default=None, description=(
        "Why the utterance never became a turn: `abandoned` (by this call or the voice worker), `failed` "
        "(recognition failed) or `timeout`; empty when it did become one."))


class AdminSessionSummary(BaseModel):
    """One session of any user, for the read-only console; deleted sessions are included and marked."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "session_id": EXAMPLE_SESSION, "user_id": "user-42", "title": "你好的客語說法", "created_at": EXAMPLE_TIME,
        "activity_at": "2026-11-18T08:31:12Z", "message_count": 4, "deleted": False, "deleted_at": None}]})

    session_id: UUID = Field(description="The session's ID.")
    user_id: str = Field(description="The user who owns the session, as stored.")
    title: str | None = Field(description="The session's title; `null` before one was set.")
    created_at: datetime = Field(description="When the session was created (UTC).")
    activity_at: datetime = Field(description=(
        "The latest stored message (UTC), or `created_at` before there is one. The list is newest first by this."))
    message_count: int = Field(description="How many messages are stored.")
    deleted: bool = Field(description="Whether the user deleted the session; its data is kept.")
    deleted_at: datetime | None = Field(description="When it was deleted (UTC); `null` when it was not.",
                                        examples=["2026-11-18T09:00:00Z"])


class AdminSessionPage(BaseModel):
    """Sessions of every user, newest activity first."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "items": [{"session_id": EXAMPLE_SESSION, "user_id": "user-42", "title": "你好的客語說法",
                   "created_at": EXAMPLE_TIME, "activity_at": "2026-11-18T08:31:12Z", "message_count": 4,
                   "deleted": False, "deleted_at": None}],
        "has_more": False}]})

    items: list[AdminSessionSummary] = Field(description="The sessions, newest activity first.")
    has_more: bool = Field(description="Whether more sessions exist beyond `limit`.")


_STORED = {"id": "msg-1", "name": "user", "role": "user", "created_at": "2026-11-18T08:30:00.120",
           "content": [{"type": "text", "text": "「你好」客語怎麼講？"}]}


class AdminMessagePage(BaseModel):
    """One page of a session's stored messages for the console, oldest first, verbatim."""
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "items": [{**_STORED, "raw_json": _STORED, "user_display": _STORED}],
        "next_cursor": None, "has_more": False}]})

    items: list[dict[str, Any]] = Field(description=(
        "Each stored AgentScope message exactly as kept (see `MessagePage` for its fields), plus `raw_json` (the "
        "stored message) and `user_display` (what the user's own history shows, where error and interruption "
        "texts are rewritten). A message that cannot be presented is only `raw_json`, `presentation_error` and "
        "`user_display: null`; its neighbours are unaffected."))
    next_cursor: str | None = Field(description="Pass as `cursor` to read the page before this one; `null` on the first page.",
                                    examples=[EXAMPLE_CURSOR])
    has_more: bool = Field(description="Whether older messages exist.")
