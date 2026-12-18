"""HTTP-only client of the Agent Service (Morari agent/voice_bridge.py); imports no AgentScope.

One bridge per voice job (one room, one user, one session). Each utterance is
a Service request: `start` at speech start (it stops the run it expects),
`end`, then `final` with the recognised text, or `failed`/`abandoned`. The
reply is followed on the Service's live text stream, and its outcome read from
`/internal/voice/status`. A Hakka voice turn's reply arrives as translated
units (ReplyUnit), each spoken in its own language's voice (#13).
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from uuid import uuid4

import httpx

logger = logging.getLogger("hakka-voice")

ADMISSION_TIMEOUT = 5.0
# One Hakka utterance's dialect lookup, inside the recognizer's own limit.
DIALECT_LOOKUP_TIMEOUT = 1.5


@dataclass
class VoiceTurn:
    request_id: str = field(default_factory=lambda: str(uuid4()))
    command_id: str = field(default_factory=lambda: str(uuid4()))
    expected_run_id: str | None = None
    ended: bool = False
    final: bool = False
    run_id: str | None = None
    # Why the live text stopped short, when TEXT_BROKEN is yielded; logged.
    broken: str | None = None
    # The trace id of the utterance this turn answers, once its final was accepted.
    utterance_id: str | None = None


# Yielded once, the moment the live text is known to be incomplete or broken,
# so playback can stop at once rather than when the turn's outcome is known.
TEXT_BROKEN = object()
# Yielded when a text block ends, e.g. just before a tool call, so the text so
# far can be spoken now rather than when the next text arrives.
TEXT_BLOCK_END = object()


@dataclass
class ReplyUnit:
    """One unit of a Hakka voice turn's reply (ADR-0017), spoken in its own language.

    `language` is hak, or zh for a unit whose translation failed: it is the
    Mandarin the assistant wrote, spoken by the Mandarin voice, with `label`.
    """
    index: int
    language: str
    dialect: str
    text: str
    label: str | None = None

    @classmethod
    def of(cls, marker: dict, text: str) -> "ReplyUnit":
        return cls(index=marker["index"], language=marker["language"], dialect=marker["dialect"], text=text,
                   label=marker.get("label"))


@dataclass
class ReplyFinished:
    state: dict
    # True only when the Service's live stream delivered every native event up
    # to its durable final frame, for this turn's run alone.
    text_complete: bool


async def sse_frames(response):
    kind, data = None, []
    async for line in response.aiter_lines():
        if line.startswith(":"):
            # The Service's idle keepalive (about every second) lets a reader
            # notice its turn was retired while no reply text is arriving.
            yield "keepalive", None
        elif line.startswith("event:"):
            kind = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].strip())
        elif not line and data:
            yield kind, json.loads("\n".join(data))
            kind, data = None, []


class VoiceBridge:
    def __init__(self, *, url, token, user_id, session_id, transport: httpx.AsyncBaseTransport | None = None):
        self.user_id, self.session_id = str(user_id), str(session_id)
        self.client = httpx.AsyncClient(base_url=url, headers={"X-Service-Token": token}, timeout=20,
                                        transport=transport)
        self.connection_generation = 0
        self.playback_turn: VoiceTurn | None = None
        self.current: VoiceTurn | None = None
        self.ready: asyncio.Queue[VoiceTurn] = asyncio.Queue()
        self.active_run_id = None
        # The session's Hakka dialect as last read (at speech start, or for a
        # Hakka utterance's recognition), so a change applies from the next utterance.
        self.dialect = "sixian"
        # Set unless a rejoin's pass is being checked: no utterance reaches the Service meanwhile.
        # Counted, so two rejoins checked at once both have to pass.
        self._admitted = asyncio.Event()
        self._admitted.set()
        self._holds = 0

    def hold(self):
        self._holds += 1
        self._admitted.clear()

    def release(self):
        self._holds = max(self._holds - 1, 0)
        if self._holds == 0:
            self._admitted.set()

    async def admission(self, voice_pass, *, used_at: str | None = None) -> str:
        """Ask the Service whether this pass may join now: `ok`, or why not.

        For the job's first join, `used_at` is when the pass first created its
        room, which must be before the pass's expiry; a rejoin of a room the pass
        already joined is not held to it.
        """
        body = {"user_id": voice_pass.user_id, "session_id": voice_pass.session_id,
                "key_id": voice_pass.key_id, "credential_at": voice_pass.credential_at}
        if used_at is not None:
            body["expires_at"], body["used_at"] = voice_pass.expires_at, used_at
        response = await self.client.post("/internal/voice/admission", timeout=ADMISSION_TIMEOUT, json=body)
        if response.status_code == 404:
            return "session_not_found"
        response.raise_for_status()
        return response.json()["reason"]

    async def event(self, turn, event, **extra):
        payload = {"user_id": self.user_id, "session_id": self.session_id, "request_id": turn.request_id,
                   "event": event, **extra}
        # Unknown HTTP outcomes retry the identical identity, never a new input.
        for attempt in range(3):
            try:
                response = await self.client.post("/internal/voice", json=payload)
                response.raise_for_status()
                return response.json()
            except (httpx.TransportError, httpx.HTTPStatusError) as error:
                if isinstance(error, httpx.HTTPStatusError) and error.response.status_code < 500:
                    turn.final = True  # explicit refusal settles local cleanup
                    raise
                if attempt == 2:
                    raise
                await asyncio.sleep(0.1 * (attempt + 1))

    def invalidate_playback(self):
        # Synchronous: even a slow reservation request must not let a completed
        # old poll cross into TTS after speech has already started.
        self.playback_turn = None
        while not self.ready.empty():
            self.ready.get_nowait()

    def retire_connection(self):
        self.connection_generation += 1
        self.invalidate_playback()

    def can_speak(self, state):
        turn = self.playback_turn
        return bool(
            turn is not None
            and state["session_id"] == self.session_id
            and state["request_id"] == turn.request_id
            and state["run_id"] == turn.run_id
            and state["status"] == "completed"
        )

    async def start(self):
        self.invalidate_playback()
        generation = self.connection_generation
        # A rejoin under check: wait for its result (a refusal ends the room and this job).
        await self._admitted.wait()
        if self.current is not None and not self.current.final:
            await self.event(self.current, "abandoned")
        response = await self.client.post("/internal/voice/session",
                                          json={"user_id": self.user_id, "session_id": self.session_id})
        response.raise_for_status()
        if generation != self.connection_generation:
            return None  # this connection/speech was retired during the lookup
        session = response.json()
        self.active_run_id, self.dialect = session["active_run_id"], session["dialect"]
        turn = VoiceTurn(expected_run_id=self.active_run_id)
        self.current = turn
        self.playback_turn = turn
        try:
            return await self.event(turn, "start", command_id=turn.command_id,
                                    expected_run_id=turn.expected_run_id)
        except httpx.HTTPStatusError as error:
            if error.response.status_code < 500:
                self.current = None  # explicitly refused before acceptance
                self.invalidate_playback()
            raise

    async def session_dialect(self) -> str:
        """The session's dialect now, for one Hakka utterance's recognition (Spec #7 R1-3).

        If the Service cannot answer, the dialect read at this utterance's
        speech start (`start`) is used: still the session's, a moment older.
        """
        try:
            response = await self.client.post("/internal/voice/session", timeout=DIALECT_LOOKUP_TIMEOUT,
                                              json={"user_id": self.user_id, "session_id": self.session_id})
            response.raise_for_status()
            self.dialect = response.json()["dialect"]
        except httpx.HTTPError as error:
            logger.warning("voice_dialect_lookup_failed", extra={"session_id": self.session_id,
                                                                 "error": type(error).__name__,
                                                                 "dialect": self.dialect})
        return self.dialect

    async def end(self):
        if self.current is not None and not self.current.ended:
            result = await self.event(self.current, "end")
            self.current.ended = True
            return result

    async def final(self, text, language="zh", language_source="auto", dialect=None):
        """Send the utterance's final text, its language, where that came from and, for Hakka, its dialect."""
        turn = self.current
        # A reconnect or unsolicited final must never fabricate a speech start.
        if turn is None or turn.final:
            return None
        if not text.strip():
            await self.event(turn, "failed")
            turn.final = True
            return None
        extra = {"dialect": dialect} if language == "hak" and dialect is not None else {}
        result = await self.event(turn, "final", text=text, language=str(language), language_source=language_source,
                                  **extra)
        turn.final = True
        if result["failure"] is None:
            self.active_run_id = result["run_id"]
            self.ready.put_nowait(turn)
        return result

    def take_reply(self):
        """The next accepted turn to answer, if its final transcript was accepted."""
        return None if self.ready.empty() else self.ready.get_nowait()

    def owns_run(self, turn, run_id):
        if run_id is None:
            return True
        if turn.run_id is None:
            turn.run_id = run_id
            self.active_run_id = run_id
        return turn.run_id == run_id

    async def reply(self, turn):
        """Yield the turn's reply text as the assistant writes it, then ReplyFinished.

        A Hakka voice turn's text comes as ReplyUnit items instead of strings.

        Text comes from the Service's live stream of this request. It stops at
        the first sign the stream is not this turn's complete reply: a frame of
        another request or run, a delta whose text was left out, a replay gap
        (`sync_required`), a stream that ended or broke without its final
        frame, or a final frame for a turn that did not complete. Every chunk is
        yielded only while this turn still owns playback. Such a stop yields
        TEXT_BROKEN at once; the durable status is then read for the outcome.
        """
        complete, broken = False, "stream_ended"
        try:
            async with self.client.stream(
                "POST", f"/internal/text/sessions/{self.session_id}/requests/{turn.request_id}/stream",
                json={"user_id": self.user_id},
            ) as response:
                response.raise_for_status()
                async for kind, data in sse_frames(response):
                    if turn is not self.playback_turn:
                        return
                    if kind == "keepalive":
                        continue
                    if kind == "final":
                        complete = data["status"] == "completed" and self.owns_run(turn, data["run_id"])
                        broken = "foreign_frame" if data["status"] == "completed" else "status_" + data["status"]
                        break
                    if kind == "accepted":
                        if not self.owns_run(turn, data["run_id"]):
                            broken = "foreign_frame"
                            break
                        continue
                    if kind != "event":
                        broken = kind
                        break  # sync_required: the live text has a gap
                    if (data["session_id"] != self.session_id or data["request_id"] != turn.request_id
                            or not self.owns_run(turn, data["run_id"])):
                        broken = "foreign_frame"
                        break
                    event = data["event"]
                    if event["type"] == "TEXT_BLOCK_END":
                        yield TEXT_BLOCK_END
                        continue
                    if event["type"] != "TEXT_BLOCK_DELTA":
                        continue
                    if "delta" not in event:
                        broken = "delta_omitted"
                        break  # left out of an oversized frame
                    unit = event.get("unit")
                    if unit is not None:
                        # A Hakka voice turn: each delta is exactly one unit.
                        yield ReplyUnit.of(unit, event["delta"])
                    elif event["delta"]:
                        yield event["delta"]
        except httpx.HTTPError as error:
            # The stream broke; durable status below decides the outcome.
            broken = "stream_error"
            logger.warning("voice_reply_stream_broke",
                           extra={"request_id": turn.request_id, "error": type(error).__name__})
        if not complete and turn is self.playback_turn:
            turn.broken = broken
            yield TEXT_BROKEN
        while turn is self.playback_turn:
            response = await self.client.post("/internal/voice/status", json={
                "user_id": self.user_id, "session_id": self.session_id, "request_id": turn.request_id})
            response.raise_for_status()
            state = response.json()
            if turn is not self.playback_turn:
                return
            self.owns_run(turn, state["run_id"])
            self.active_run_id = state["run_id"]
            if state["status"] not in {"queued", "running"}:
                yield ReplyFinished(state, complete)
                return
            await asyncio.sleep(0.05)

    async def abandon(self, reason="abandoned"):
        if self.current is not None and not self.current.final:
            await self.event(self.current, reason)
            self.current.final = True

    async def close(self):
        self.retire_connection()
        try:
            await self.abandon()
        finally:
            await self.client.aclose()
