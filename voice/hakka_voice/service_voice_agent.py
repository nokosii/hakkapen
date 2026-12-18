"""LiveKit media pipeline for Agent Service conversations (Morari agent/service_voice_agent.py).

Speech is recognised in stt_node, which reports each utterance to the Agent
Service through the bridge; llm_node speaks the Service's reply to the
utterance. LiveKit's own chat context and model are never used.

Room events go to the browser on the data topic EVENTS_TOPIC as JSON:
`start_of_speech`, `end_of_speech`, `final_transcript` (with `text`),
`reply_unit` (a Hakka voice turn's caption, one per unit, as it is handed to
synthesis), `reply_finished` (the turn's outcome), `voice_error` and, from
the room lifecycle (voice-agent-kit voice_idle), `voice_idle_timeout`. Each event of an utterance carries its
`request_id`.

A Hakka voice turn (#13, ADR-0017) arrives as translated units: Hakka ones are
spoken by gohakka-infra Hakka synthesis in the turn's dialect, ones left in
Mandarin (their translation failed, labelled 此段為華語) by the Mandarin voice.
A Hakka synthesis that fails on its retry too leaves the rest of the turn
silent and sends `voice_error` `tts_hakka_unavailable`.

Each utterance's trace (voice-agent-kit voice_trace, #30) is opened by the
STT adapter at its speech start, with its id as the `request_id` of its speech
events; this agent ends it as sent, dropped (false barge-in) or failed, and
notes when the reply to a sent utterance starts playing. hakkaGPT writes the
trace only as log lines. Not ported from Morari: background replies.
STT node contract: https://docs.livekit.io/agents/build/nodes/
"""

import asyncio
import json
import logging
import dataclasses
import time

import httpx
from livekit.agents import Agent, stt, utils

from gohakka_kit.voice.gohakka_stt import UNUSABLE_TRANSCRIPT, RecognitionFailure
from gohakka_kit.voice.hakka_tts import HakkaSynthesisFailed
from voice_agent_kit.voice.resumable_tts import LOG_FIELDS_SOURCE
from voice_agent_kit.voice.speech_gate import TOO_SHORT
from voice_agent_kit.voice.voice_trace import ABANDONED, DROPPED, FAILED, SENT, VoiceTraces

from .kit import false_barge_in
from .voice_bridge import TEXT_BLOCK_END, TEXT_BROKEN, ReplyUnit, VoiceBridge

logger = logging.getLogger("hakka-voice")

EVENTS_TOPIC = "hakkagpt.voice.events"
SPEECH_LOGS = {
    stt.SpeechEventType.START_OF_SPEECH: "voice_speech_started",
    stt.SpeechEventType.END_OF_SPEECH: "voice_speech_ended",
    stt.SpeechEventType.FINAL_TRANSCRIPT: "voice_speech_recognized",
}
# voice_error kind when the Agent Service cannot be reached or fails; the session then ends.
SERVICE_UNAVAILABLE = "agent_service_unavailable"
# voice_error kind once a Hakka turn falls silent; the page shows its notice.
HAKKA_TTS_UNAVAILABLE = "tts_hakka_unavailable"
# Why the live text stopped short (VoiceTurn.broken) as an interruption reason;
# anything else is a broken text stream.
BROKEN_REASONS = {
    "status_cancelled": "cancelled",
    "status_failed": "reply_failed",
    "status_interrupted": "turn_retired",
}


class HakkaReply:
    """A Hakka voice turn's reply units on their way to synthesis (Morari #131).

    llm_node adds each unit as it yields the unit's text, then ends the reply;
    the turn's tts_node takes the units in order.
    """

    def __init__(self, turn):
        self.turn = turn
        self.units = asyncio.Queue()
        self.taken = False

    def add(self, unit):
        self.units.put_nowait(unit)

    def end(self):
        self.units.put_nowait(None)


class ServiceVoiceAgent(Agent):
    def __init__(self, *, bridge: VoiceBridge, ctx, llm, hakka_tts=None, traces: VoiceTraces | None = None):
        super().__init__(instructions="Voice transport for the hakkaGPT Agent Service.", llm=llm)
        self.bridge, self.ctx = bridge, ctx
        self.hakka_tts = hakka_tts
        # The STT adapter's traces when the session is built with them (agent.build_agent_session).
        self._traces = traces
        # The latest reply's units when it is a Hakka voice turn's, else None.
        self.hakka = None
        # Text of the latest reply sent to TTS; speech that repeats it is echo.
        self.reply_text = ""
        # The turn whose reply was last sent to TTS, for log identifiers.
        self.spoken_turn = None
        # True from the start of heard speech until its final text is handled.
        self.hearing = False

    async def send_event(self, payload: dict) -> None:
        await self.ctx.room.local_participant.send_text(json.dumps(payload, ensure_ascii=False), topic=EVENTS_TOPIC)

    @property
    def traces(self) -> VoiceTraces:
        # The session's STT adapter opens every utterance's trace; the agent must end them in the same one.
        if self._traces is None:
            self._traces = self.session.stt.traces
        return self._traces

    async def on_enter(self):
        # SDK START_OF_SPEECH changes user state but does not itself stop audio.
        # Explicit interruption avoids the legacy VAD duration threshold.
        self.session.on("user_state_changed", self._user_state_changed)
        self.session.on("agent_state_changed", self._agent_state_changed)
        # Speech over a playing reply is never too short for recognition (the kit's speech gate).
        self.session.stt.reply_playing = lambda: self._reply_playing() is not None

    def _agent_state_changed(self, event):
        # LiveKit reports "speaking" from a reply's first audio frame: the
        # reply to the spoken turn's utterance has started playing.
        if event.new_state == "speaking" and self.spoken_turn is not None:
            self.traces.playback(self.spoken_turn.utterance_id)

    def _reply_playing(self):
        # LiveKit reports "speaking" from the reply's first audio frame until
        # its speech ends. Before that, speech is handled as it always was.
        speech = self.session.current_speech
        if speech is None or speech.interrupted or self.session.agent_state != "speaking":
            return None
        return speech

    def _user_state_changed(self, event):
        # Speech over a playing reply is held by stt_node until its text decides.
        if event.new_state == "speaking" and self._reply_playing() is None:
            self._interrupt("user_speech")

    def _fields(self, turn=None, **extra):
        """Log fields that join a line to the Service's session and request."""
        fields = {"session_id": self.bridge.session_id, "user_id": self.bridge.user_id}
        if turn is not None:
            fields.update(request_id=turn.request_id, run_id=turn.run_id)
        return {**fields, **extra}

    def _interrupt(self, reason, **detail):
        speech = self.session.current_speech
        if speech is not None and not speech.interrupted and not speech.done():
            logger.info("voice_playback_interrupted", extra=self._fields(
                self.spoken_turn, reason=reason, audible=self.session.agent_state == "speaking", **detail))
        self.session.interrupt(force=True)

    def _log_speech(self, event, *, over_reply):
        message = SPEECH_LOGS.get(event.type)
        if message is None:
            return
        fields = self._fields(over_reply=over_reply)
        turn = self.bridge.current
        if not over_reply and turn is not None and not turn.final and (
                event.type != stt.SpeechEventType.START_OF_SPEECH):
            fields["request_id"] = turn.request_id
        if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
            alternative = event.alternatives[0] if event.alternatives else None
            # Never the recognised text itself: user content stays out of logs.
            fields["characters"] = len(alternative.text.strip()) if alternative else 0
            if isinstance(alternative, RecognitionFailure):
                fields["stt_failure"] = alternative.kind
            if getattr(alternative, "dropped", None):
                fields["dropped"] = alternative.dropped
        logger.info(message, extra=fields)

    async def on_exit(self):
        self.session.off("user_state_changed", self._user_state_changed)
        self.session.off("agent_state_changed", self._agent_state_changed)
        self.session.stt.reply_playing = lambda: False
        self.bridge.invalidate_playback()

    async def stt_node(self, audio, model_settings):
        try:
            events = Agent.default.stt_node(self, audio, model_settings)
            async for event in self._hold_over_reply(events):
                result = None
                trace = self.traces.get(event.request_id)
                try:
                    if event.type == stt.SpeechEventType.START_OF_SPEECH:
                        self.bridge.invalidate_playback()
                        # Let LiveKit interrupt local playback before network I/O,
                        # so speaking stops immediately rather than after a round trip.
                        yield event
                        result = await self.bridge.start()
                    elif event.type == stt.SpeechEventType.END_OF_SPEECH:
                        result = await self.bridge.end()
                    elif event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
                        alternative = event.alternatives[0] if event.alternatives else None
                        transcript = alternative.text if alternative else ""
                        language = alternative.language if alternative else "zh"
                        language_source = getattr(alternative, "language_source", "auto")
                        dialect = getattr(alternative, "dialect", None)
                        # A failed recognition carries blank text, so the bridge
                        # ends the utterance as failed before the notice goes out.
                        turn = self.bridge.current
                        try:
                            result = await self.bridge.final(transcript, language, language_source, dialect)
                        finally:
                            self.hearing = False
                        self._finish_trace(trace, alternative, turn, result)
                        if turn is not None and turn.final:
                            logger.info("voice_transcript_sent", extra=self._fields(
                                turn, run_id=None if result is None else result["run_id"],
                                failure="blank" if result is None else result["failure"]))
                        if isinstance(alternative, RecognitionFailure):
                            await self.report_failure(alternative.kind)
                        if result is None or result["failure"] is not None:
                            continue
                        result = {**result, "text": transcript, "language": language}
                except httpx.HTTPStatusError as error:
                    if error.response.status_code >= 500:
                        self._service_failed(trace, event)
                        await self.report_failure(SERVICE_UNAVAILABLE)
                        raise
                    if trace is not None:
                        trace.pending_reason = "refused"
                        if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
                            self.traces.finish(trace, FAILED, "refused")
                    await self.report_refusal(error)
                    continue
                except httpx.TransportError:
                    self._service_failed(trace, event)
                    await self.report_failure(SERVICE_UNAVAILABLE)
                    raise
                if result is not None:
                    await self.send_event({"type": event.type.value, **result})
                if event.type != stt.SpeechEventType.START_OF_SPEECH:
                    yield event
        except Exception:
            await self.bridge.abandon("failed")
            raise
        finally:
            # The speech stream ended (shutdown, a closed session): nothing still open goes on.
            self.traces.end_open(ABANDONED)
            await self.bridge.abandon()

    def _service_failed(self, trace, event):
        """The Agent Service failed (5xx or unreachable) on this utterance's start, end or final.

        The speech stream ends with the error, so the utterance ends here as failed.
        """
        self.traces.finish(trace, FAILED, SERVICE_UNAVAILABLE)

    def _finish_unsent(self, trace, alternative, dropped_reason):
        """End an utterance that opened no turn: failed recognition, nothing recognised, or dropped."""
        if isinstance(alternative, RecognitionFailure):
            self.traces.finish(trace, FAILED, alternative.kind)
        elif getattr(alternative, "dropped", None):
            # Dropped as noise (gate or hallucination): its text is blank on purpose.
            self.traces.finish(trace, DROPPED, alternative.dropped)
        elif alternative is None or not alternative.text.strip():
            self.traces.finish(trace, FAILED, "blank")
        else:
            self.traces.finish(trace, DROPPED, dropped_reason)

    def _finish_trace(self, trace, alternative, turn, result):
        """End an utterance not held over a reply: sent, dropped, or why it failed."""
        if trace is None:
            return
        if isinstance(alternative, RecognitionFailure) or getattr(alternative, "dropped", None):
            self._finish_unsent(trace, alternative, None)
        elif result is None:
            blank = alternative is None or not alternative.text.strip()
            self.traces.finish(trace, FAILED, "blank" if blank else trace.pending_reason or "not_accepted")
        elif result["failure"] is not None:
            self.traces.finish(trace, FAILED, result["failure"])
        else:
            if turn is not None:
                turn.utterance_id = trace.utterance_id
            self.traces.finish(trace, SENT)

    async def _hold_over_reply(self, events):
        """Hold speech that starts over a playing reply until its final text.

        The reply's audio pauses at once and nothing reaches LiveKit or the
        Service. Starting a Service utterance would cancel the reply's run, so
        none is opened yet. A false barge-in resumes the audio where it paused
        and is dropped; a real one stops the reply, then releases the held
        events so the utterance proceeds as if it had started unopposed.
        """
        held, speech, paused_at, reply = [], None, 0.0, None
        try:
            async for event in events:
                if event.type == stt.SpeechEventType.START_OF_SPEECH:
                    self.hearing = True
                if not held:
                    if (event.type == stt.SpeechEventType.START_OF_SPEECH
                            and (speech := self._reply_playing()) is not None):
                        self.session.output.audio.pause()
                        held, paused_at = [event], time.monotonic()
                        # A false barge-in has no request of its own: its lines
                        # carry the identifiers of the reply it paused.
                        reply = self.spoken_turn
                        self._log_speech(event, over_reply=True)
                        logger.info("voice_playback_paused", extra=self._fields(reply, reason="speech_over_reply"))
                        continue
                    event = self._unheld_short(event)
                    self._log_speech(event, over_reply=False)
                    yield event
                    continue
                held.append(event)
                self._log_speech(event, over_reply=True)
                if event.type != stt.SpeechEventType.FINAL_TRANSCRIPT:
                    continue
                text = event.alternatives[0].text if event.alternatives else ""
                reason = false_barge_in(text, self.reply_text)
                if reason is None:
                    self.bridge.invalidate_playback()
                    self._interrupt("barge_in")
                    # Resume only once the interrupted audio is cleared, or its buffered tail would play.
                    await speech.wait_for_playout()
                self.session.output.audio.resume()
                paused_seconds = round(time.monotonic() - paused_at, 3)
                logger.info("voice_barge_in_decided", extra=self._fields(
                    reply, interrupted=reason is None, reason=reason or "real_speech", paused_seconds=paused_seconds))
                if reason is not None:
                    self.hearing = False  # dropped: it opens no turn
                    # Its own trace, never the reply's request.
                    self._finish_unsent(self.traces.get(event.request_id),
                                        event.alternatives[0] if event.alternatives else None, reason)
                    logger.info("voice_playback_resumed", extra=self._fields(reply, paused_seconds=paused_seconds))
                released, held = (held if reason is None else []), []
                for item in released:
                    yield item
        finally:
            self.hearing = False
            if held:
                self.session.output.audio.resume()
                logger.info("voice_playback_resumed", extra=self._fields(
                    reply, reason="speech_abandoned", paused_seconds=round(time.monotonic() - paused_at, 3)))

    def _unheld_short(self, event):
        """A final too short for the gate, recognised for a reply that did not hold it, as a dropped one."""
        alternative = event.alternatives[0] if event.alternatives else None
        if event.type != stt.SpeechEventType.FINAL_TRANSCRIPT or getattr(alternative, "short_seconds", None) is None:
            return event
        logger.info("voice_utterance_dropped", extra=self._fields(
            reason=TOO_SHORT, voiced_seconds=alternative.short_seconds, language=alternative.language,
            language_source=alternative.language_source, over_reply=False))
        dropped = dataclasses.replace(alternative, text=UNUSABLE_TRANSCRIPT, dropped=TOO_SHORT)
        return stt.SpeechEvent(type=event.type, request_id=event.request_id, alternatives=[dropped])

    async def report_refusal(self, error):
        try:
            code = error.response.json().get("error", "voice_refused")
        except ValueError:
            code = "voice_refused"
        await self.send_event({"type": "voice_error", "session_id": self.bridge.session_id,
                               "status": error.response.status_code, "kind": code})

    async def report_failure(self, kind, **extra):
        """A voice_error of `kind`, for example a failed recognition."""
        await self.send_event({"type": "voice_error", "session_id": self.bridge.session_id, "kind": kind, **extra})

    def stop_speaking(self, reason, **detail):
        # Non-blocking: LiveKit cancels this speech, this node included, at its
        # next await. Called only while this turn still owns playback, so it
        # never cuts off a newer turn.
        self._interrupt(reason, **detail)

    async def tts_node(self, text, model_settings):
        # The TTS stream is created in this task, and reads its log identifiers
        # once its first sentence is spoken, after llm_node took the turn.
        LOG_FIELDS_SOURCE.set(lambda: self._fields(self.spoken_turn))
        # Run once the reply's first text is out, so llm_node has already marked
        # a Hakka voice turn.
        hakka = self.hakka
        if hakka is not None and hakka.turn is self.spoken_turn and not hakka.taken:
            hakka.taken = True
            async for frame in self._speak_hakka(hakka, model_settings):
                yield frame
            return
        async for frame in Agent.default.tts_node(self, text, model_settings):
            yield frame

    async def _speak_hakka(self, hakka, model_settings):
        """Speak a Hakka voice turn's units in order, each in its own language's voice.

        Hakka units go to Hakka synthesis in the unit's dialect, units left in
        Mandarin to xAI. The text LiveKit passes to tts_node is the same units'
        text and is not needed. Each unit is synthesised as soon as it arrives,
        so the first plays once ready and the next is made while it plays. A
        Hakka synthesis that fails twice leaves the rest of the turn silent.
        """
        audio = asyncio.Queue()

        async def synthesize():
            try:
                while (unit := await hakka.units.get()) is not None:
                    if unit.language != "hak":
                        async for frame in Agent.default.tts_node(self, _once(unit.text), model_settings):
                            audio.put_nowait(frame)
                        continue
                    fields = self._fields(hakka.turn, unit=unit.index)
                    try:
                        async for frame in self.hakka_tts.speak(unit.text, dialect=unit.dialect, log_fields=fields):
                            audio.put_nowait(frame)
                    except HakkaSynthesisFailed:
                        logger.warning("voice_hakka_tts_failed", extra=fields)
                        await self.report_failure(HAKKA_TTS_UNAVAILABLE, request_id=hakka.turn.request_id)
                        return
            except Exception as error:
                audio.put_nowait(error)
            finally:
                audio.put_nowait(None)

        synthesis = asyncio.create_task(synthesize())
        try:
            while (item := await audio.get()) is not None:
                if isinstance(item, Exception):
                    raise item
                yield item
        finally:
            await utils.aio.cancel_and_wait(synthesis)

    async def _caption(self, turn, unit):
        """The browser's caption of one unit: its text, language and, for Mandarin, its label."""
        event = {"type": "reply_unit", "request_id": turn.request_id, "index": unit.index,
                 "language": unit.language, "dialect": unit.dialect, "text": unit.text}
        if unit.label:
            event["label"] = unit.label
        await self.send_event(event)

    async def llm_node(self, chat_ctx, tools, model_settings):
        # STT is the only submitter. LiveKit's chat context is never sent as input.
        turn = self.bridge.take_reply()
        if turn is None:
            return
        spoken = self.reply_text = ""
        self.spoken_turn = turn
        self.hakka = hakka = None
        try:
            async for item in self.bridge.reply(turn):
                if isinstance(item, ReplyUnit):
                    # A Hakka voice turn: tts_node speaks each unit in its
                    # language's voice; the text goes on as any reply text.
                    if hakka is None:
                        self.hakka = hakka = HakkaReply(turn)
                    hakka.add(item)
                    await self._caption(turn, item)
                    spoken += item.text
                    self.reply_text += item.text
                    yield item.text
                    continue
                if isinstance(item, str):
                    # The bridge yields live text only for this turn's own
                    # request and run, and only while the turn owns playback.
                    spoken += item
                    self.reply_text += item
                    yield item
                    continue
                if item is TEXT_BLOCK_END:
                    if spoken:
                        # LiveKit's default markdown filter holds a trailing 。
                        # or ! back until more text comes; a line break releases
                        # it, and ends the sentence for TTS, before a tool call.
                        yield "\n"
                    continue
                if item is TEXT_BROKEN:
                    if spoken and self.bridge.playback_turn is turn:
                        # Incomplete or broken live text: stop what is playing
                        # now and speak nothing more. No reply_finished follows.
                        self.stop_speaking(BROKEN_REASONS.get(turn.broken, "text_broken"), detail=turn.broken)
                        return
                    continue
                result = item.state
                # Two independent gates. tts_eligible is the server's answer: it
                # stops a reply whose service died being spoken after a restart.
                # can_speak is evaluated now, after send_event yielded control,
                # because a new speech start or a departing connection can have
                # retired this turn meanwhile. Only a clean live stream may be
                # spoken; one that carried no text (the reply finished before
                # it was followed) leaves the stored reply to speak whole.
                speakable = result["tts_eligible"] and item.text_complete
                if not speakable and spoken and self.bridge.playback_turn is turn:
                    self.stop_speaking("text_broken", detail="not_speakable")
                    return
                await self.send_event({"type": "reply_finished", **result})
                rest = result["reply"] if speakable and not spoken else ""
                if rest and self.bridge.can_speak(result):
                    self.reply_text += rest
                    units = result.get("units")
                    if not units:
                        yield rest
                        continue
                    # A Hakka voice turn's stored reply: the same units as its stream.
                    self.hakka = hakka = HakkaReply(turn)
                    for marker in units:
                        unit = ReplyUnit.of(marker, marker["text"])
                        hakka.add(unit)
                        await self._caption(turn, unit)
                        yield unit.text
        except Exception as error:
            if spoken and self.bridge.playback_turn is turn:
                self.stop_speaking("reply_failed", detail=type(error).__name__)
            raise
        finally:
            if hakka is not None:
                hakka.end()


async def _once(text):
    yield text
