"""Per-utterance trace lines from the real voice session, in the worker's own JSON log format (#30).

Each utterance ends in one `voice_utterance_trace` line (sent, dropped,
failed, interrupted or abandoned) with only the allowed fields; a sent
utterance whose reply starts playing adds one `voice_reply_playback` with the
same id. No recognised text ever reaches a log line.
"""
import asyncio
import io
import json
import logging
from types import SimpleNamespace

import httpx
import pytest
from livekit.agents import stt
from livekit.agents.cli.log import JsonFormatter
from livekit.agents.vad import VADEventType
from voice_agent_kit.voice.voice_idle import VoiceRoomLifecycle
from voice_agent_kit.voice.voice_trace import PLAYBACK_FIELDS, TRACE_FIELDS

from .test_voice_session import SESSION, until, voice  # noqa: F401 (fixture)

FORMATTER_FIELDS = {"level", "name", "message", "timestamp"}
QUESTION = "現在幾點"


@pytest.fixture
def lines():
    """Every hakka-voice log line, formatted as the worker's JSON log handler formats it."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("hakka-voice")
    logger.addHandler(handler)
    previous = logger.level
    logger.setLevel(logging.INFO)  # setLevel, not .level: it clears the logger's cached level checks
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    logger.removeHandler(handler)
    logger.setLevel(previous)


def traces(lines):
    return [line for line in lines() if line["message"] == "voice_utterance_trace"]


def playbacks(lines):
    return [line for line in lines() if line["message"] == "voice_reply_playback"]


def assert_clean(lines):
    for line in traces(lines):
        assert set(line) - FORMATTER_FIELDS == set(TRACE_FIELDS), line
        assert line["session_id"] == SESSION and line["speech_started_at"].endswith("+00:00")
    for line in playbacks(lines):
        assert set(line) - FORMATTER_FIELDS == set(PLAYBACK_FIELDS), line
    assert not any(QUESTION in json.dumps(line, ensure_ascii=False) for line in lines())


async def test_a_sent_utterance_whose_reply_plays_has_a_sent_line_then_a_playback_line(voice, lines):
    await voice.ask()
    await until(lambda: playbacks(lines))
    [sent] = traces(lines)
    assert (sent["outcome"], sent["reason"], sent["language"]) == ("sent", None, "zh")
    assert sent["sent_at"] and sent["speech_ended_at"]
    [playback] = playbacks(lines)
    assert playback["utterance_id"] == sent["utterance_id"]
    assert playback["playback_started_at"] >= sent["sent_at"]
    assert_clean(lines)


@pytest.mark.parametrize(("heard", "reason"), [({"voiced": 0.1}, "too_short")])
async def test_noise_ends_dropped_and_never_has_a_playback_line(voice, lines, heard, reason):
    voice.service.replies.clear()
    await voice.say(None, **heard)
    await until(lambda: traces(lines))
    await asyncio.sleep(0.2)
    [dropped] = traces(lines)
    assert (dropped["outcome"], dropped["reason"], dropped["sent_at"]) == ("dropped", reason, None)
    assert playbacks(lines) == []
    assert_clean(lines)


async def test_a_filler_over_a_reply_ends_dropped_while_the_reply_keeps_its_own_line(voice, lines):
    await voice.ask()
    await voice.say("嗯嗯")
    await until(lambda: len(traces(lines)) == 2)
    sent, dropped = traces(lines)
    assert (sent["outcome"], dropped["outcome"], dropped["reason"]) == ("sent", "dropped", "filler")
    assert sent["utterance_id"] != dropped["utterance_id"]
    assert [line["utterance_id"] for line in playbacks(lines)] == [sent["utterance_id"]]
    assert_clean(lines)


async def test_a_blank_recognition_ends_failed(voice, lines):
    voice.service.replies.clear()
    await voice.say(" ")
    await until(lambda: traces(lines))
    [failed] = traces(lines)
    assert (failed["outcome"], failed["reason"]) == ("failed", "blank")
    assert_clean(lines)


async def test_a_failed_recognition_ends_failed_with_its_kind(voice, lines, monkeypatch):
    from gohakka_kit.voice.gohakka_stt import STT_UNAVAILABLE, RecognitionFailure

    async def failing(buffer, *, language, conn_options):
        return stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[
            RecognitionFailure(language=language, text=" ", kind=STT_UNAVAILABLE)])
    monkeypatch.setattr(voice.recognizer, "_recognize_impl", failing)
    await voice.say(None)
    await until(lambda: traces(lines))
    [failed] = traces(lines)
    assert (failed["outcome"], failed["reason"]) == ("failed", STT_UNAVAILABLE)
    assert playbacks(lines) == []
    assert_clean(lines)


async def test_a_refused_utterance_ends_failed_refused(voice, lines):
    def refuse(request):
        return httpx.Response(429, json={"error": "voice_pending_limit", "message": "Too many."})
    voice.bridge.client._transport = httpx.MockTransport(
        lambda request: refuse(request) if request.url.path == "/internal/voice" else voice.service(request))
    await voice.say(QUESTION)
    await until(lambda: traces(lines))
    [failed] = traces(lines)
    assert (failed["outcome"], failed["reason"]) == ("failed", "refused")
    assert_clean(lines)


class Room:
    def __init__(self):
        self.name, self.remote_participants = "hakka-room", {}

    def on(self, *_args): ...
    def off(self, *_args): ...


async def test_an_utterance_open_when_the_user_leaves_ends_interrupted(voice, lines):
    voice.vad.utterance()  # speech started, not ended
    await until(lambda: voice.agent.hearing)
    lifecycle = VoiceRoomLifecycle(ctx=SimpleNamespace(room=Room()), session=voice.session, bridge=voice.bridge,
                                   send_event=voice.agent.send_event, admit=None, traces=voice.traces)
    lifecycle._participant_left(SimpleNamespace(identity="1"))
    [interrupted] = traces(lines)
    assert (interrupted["outcome"], interrupted["reason"]) == ("interrupted", "participant_left")
    await lifecycle.close()
    assert_clean(lines)


async def test_an_utterance_open_when_the_session_closes_ends_abandoned(voice, lines):
    voice.vad.utterance()
    await until(lambda: voice.agent.hearing)
    await voice.session.aclose()
    await voice.traces.close()
    [abandoned] = traces(lines)
    assert abandoned["outcome"] == "abandoned"
    assert playbacks(lines) == []
    assert_clean(lines)


async def test_a_trace_line_that_cannot_be_written_leaves_the_voice_working(voice, lines, monkeypatch):
    class Broken:
        def utterance(self, record):
            raise OSError("log pipe closed")

        def playback(self, record):
            raise OSError("log pipe closed")
    monkeypatch.setattr(voice.traces, "_writer", Broken())
    await voice.ask()
    await until(lambda: voice.speaker.finished)
    assert voice.service.events[:3] == [("start", None, None), ("end", None, None), ("final", QUESTION, "zh")]
    failures = [line for line in lines() if line["message"] == "voice_trace_write_failed"]
    assert [line["record"] for line in failures] == ["utterance", "playback"]
    assert_clean(lines)


async def test_an_agent_service_failure_at_speech_start_ends_the_utterance_failed(voice, lines):
    def broken(request):
        if request.url.path == "/internal/voice":
            return httpx.Response(503, json={"error": "unavailable"})
        return voice.service(request)
    voice.bridge.client._transport = httpx.MockTransport(broken)
    voice.vad.utterance()
    await until(lambda: traces(lines))
    [failed] = traces(lines)
    assert (failed["outcome"], failed["reason"]) == ("failed", "agent_service_unavailable")
    assert_clean(lines)
    voice.bridge.client._transport = httpx.MockTransport(voice.service)  # let teardown abandon cleanly
