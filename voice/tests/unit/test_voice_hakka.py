"""A Hakka voice turn in a real AgentSession (#13): units in their own voices, captions, synthesis failure.

The Agent Service is an httpx mock that answers a Hakka final as the real one
does (hakka_reply.py): one TEXT_BLOCK_DELTA per translated unit with its
marker, and the same units in the status. Hakka synthesis is a fake that
records what it was asked, or the production client against a failing server; Mandarin goes to the session's (scripted) xAI voice.
"""
import asyncio
import json
import urllib.parse
from types import SimpleNamespace

import httpx
import pytest
from livekit import rtc
from livekit.agents import stt
from livekit.agents.types import NOT_GIVEN
from livekit.agents.vad import VADEventType

import hakka_voice.agent as module
from hakka_voice.agent import AgentServiceRoutedLLM, build_agent_session
from gohakka_kit.voice.gohakka_stt import Recognition
from gohakka_kit.voice.hakka_tts import HakkaTTS
from voice_agent_kit.voice.resumable_tts import ResumableTTS
from hakka_voice.service_voice_agent import ServiceVoiceAgent
from hakka_voice.voice_bridge import VoiceBridge
from hakka_voice.kit import selection as VoiceLanguage

from .test_voice_session import (CHARACTER, SESSION, Microphone, Room, SentenceStream, SentenceTTS, Speaker,
                                 ScriptedVAD, until)

LABEL = "此段為華語"
UNITS = [
    {"index": 0, "language": "hak", "dialect": "hailu", "text": "客：第一句。"},
    {"index": 1, "language": "zh", "dialect": "hailu", "text": "第二句。", "label": LABEL},
    {"index": 2, "language": "hak", "dialect": "hailu", "text": "客：第三句。"},
]


class HakkaSTT(stt.STT):
    """Recognises each utterance as Hakka in the session dialect it was given."""

    def __init__(self, dialect):
        super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False))
        self.dialect = dialect

    async def _recognize_impl(self, buffer, *, language=NOT_GIVEN, conn_options):
        return stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[
            Recognition(language="hak", text="今晡日天時仰般", language_source="auto", dialect=self.dialect)])


class HakkaService:
    """The Agent Service's voice routes answering a Hakka final with UNITS; `streamed` False leaves the
    stream without text, so the worker speaks the stored units."""

    def __init__(self, *, streamed=True):
        self.streamed = streamed
        self.finals = []

    async def __call__(self, request):
        body = json.loads(request.content)
        path = request.url.path
        if path == "/internal/voice/session":
            return httpx.Response(200, json={"user_id": "1", "session_id": SESSION, "active_run_id": None,
                                             "dialect": "hailu"})
        if path == "/internal/voice":
            if body["event"] == "final":
                self.finals.append(body)
            return httpx.Response(200, json=self.state(body["request_id"],
                                                       "queued" if body["event"] == "final" else "running"))
        if path.endswith("/stream"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  content=self.stream(path.split("/")[-2]))
        return httpx.Response(200, json=self.state(body["request_id"], "completed"))

    def state(self, request_id, status):
        done = status == "completed"
        return {"session_id": SESSION, "request_id": request_id, "accepted_seq": 1, "run_id": "run-" + request_id,
                "status": status, "failure": None, "tts_eligible": done, "active_run_id": None,
                "reply": "".join(unit["text"] for unit in UNITS) if done else None,
                "units": [{"label": None, **unit} for unit in UNITS] if done else None}

    async def stream(self, request_id):
        run_id = "run-" + request_id

        def sse(kind, data):
            return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()

        yield sse("accepted", {"request_id": request_id, "session_id": SESSION, "accepted_seq": 1,
                               "run_id": run_id, "status": "running"})
        if self.streamed:
            for unit in UNITS:
                marker = {key: value for key, value in unit.items() if key != "text"}
                yield sse("event", {"request_id": request_id, "session_id": SESSION, "run_id": run_id, "event": {
                    "type": "TEXT_BLOCK_DELTA", "reply_id": "m", "block_id": "b", "delta": unit["text"],
                    "unit": marker}})
                await asyncio.sleep(0.05)
        yield sse("final", self.state(request_id, "completed"))


class FakeHakkaTTS:
    """Hakka synthesis: CHARACTER seconds of audio per character."""

    def __init__(self):
        self.calls = []

    async def speak(self, text, *, dialect, log_fields=None):
        self.calls.append((text, dialect))
        samples = int(16000 * CHARACTER) * len(text)
        yield rtc.AudioFrame(data=b"\0\0" * samples, sample_rate=16000, num_channels=1, samples_per_channel=samples)

    async def aclose(self): ...


class MandarinVoice(SentenceTTS):
    """The xAI voice: records the text it is given."""

    def __init__(self):
        super().__init__()
        self.texts = []

    def stream(self, *, conn_options):
        return RecordingStream(tts=self, conn_options=conn_options)


class RecordingStream(SentenceStream):
    async def _run(self, emitter):
        emitter.initialize(request_id="r", sample_rate=16000, num_channels=1, stream=True, mime_type="audio/pcm")
        emitter.start_segment(segment_id="s")
        async for item in self._input_ch:
            if isinstance(item, str):
                self._tts.texts.append(item)
                emitter.push(b"\0\0" * int(16000 * CHARACTER) * len(item))
        emitter.end_segment()


async def call(monkeypatch, test_settings, *, service, hakka_tts):
    vad, speaker, room, mandarin = ScriptedVAD(), Speaker(), Room(), MandarinVoice()
    monkeypatch.setattr(module, "build_tts", lambda settings: ResumableTTS(mandarin))
    bridge = VoiceBridge(url="http://service.invalid", token="t", user_id="1", session_id=SESSION,
                         transport=httpx.MockTransport(service))
    session = build_agent_session(test_settings, vad, selection=VoiceLanguage("auto"), stt=HakkaSTT("hailu"))
    session.input.audio, session.output.audio = Microphone(), speaker
    agent = ServiceVoiceAgent(bridge=bridge, llm=AgentServiceRoutedLLM(), hakka_tts=hakka_tts,
                              ctx=SimpleNamespace(room=SimpleNamespace(local_participant=room)))
    await session.start(agent=agent)
    event = vad.utterance()
    await asyncio.sleep(0.3)
    for stream in vad.streams:
        stream.events.put_nowait(event(VADEventType.END_OF_SPEECH, silence_duration=0.5))
    return SimpleNamespace(session=session, bridge=bridge, speaker=speaker, room=room, mandarin=mandarin,
                           events=lambda: [payload for _topic, payload in room.sent])


@pytest.mark.parametrize("streamed", [True, False])
async def test_hakka_units_are_spoken_by_hakka_synthesis_and_a_mandarin_unit_by_the_mandarin_voice(
        monkeypatch, test_settings, streamed):
    service, hakka_tts = HakkaService(streamed=streamed), FakeHakkaTTS()
    voice = await call(monkeypatch, test_settings, service=service, hakka_tts=hakka_tts)
    try:
        await until(lambda: voice.speaker.finished, timeout=10)
        # The final told the Service the dialect the speech was recognised in.
        assert [(final["language"], final["dialect"]) for final in service.finals] == [("hak", "hailu")]
        assert hakka_tts.calls == [("客：第一句。", "hailu"), ("客：第三句。", "hailu")]
        assert "".join(voice.mandarin.texts) == "第二句。"
        total = sum(len(unit["text"]) for unit in UNITS) * CHARACTER
        assert voice.speaker.finished == [(pytest.approx(total, abs=0.1), False)]
        # Captions: one per unit, in order, the Mandarin one labelled; the outcome lists the same units.
        events = voice.events()
        captions = [event for event in events if event["type"] == "reply_unit"]
        assert [{key: event[key] for key in ("index", "language", "dialect", "text", "label") if key in event}
                for event in captions] == UNITS
        finished = next(event for event in events if event["type"] == "reply_finished")
        assert [unit["text"] for unit in finished["units"]] == [unit["text"] for unit in UNITS]
        assert finished["units"][1]["label"] == LABEL
    finally:
        await voice.session.aclose()
        await voice.bridge.close()


async def test_hakka_synthesis_failing_twice_silences_the_rest_and_says_so(monkeypatch, test_settings):
    # The production client against a gohakka-infra that fails every request: it asks twice, then gives up.
    requests = []

    def failing(request):
        requests.append(dict(urllib.parse.parse_qsl(request.content.decode())))
        return httpx.Response(503, json={"error": "worker_unavailable"})
    service = HakkaService()
    hakka_tts = HakkaTTS(url="http://gohakka.invalid", token="t", sample_rate=16000,
                         transport=httpx.MockTransport(failing))
    voice = await call(monkeypatch, test_settings, service=service, hakka_tts=hakka_tts)
    try:
        await until(lambda: any(event["type"] == "voice_error" for event in voice.events()), timeout=10)
        await until(lambda: any(event["type"] == "reply_finished" for event in voice.events()), timeout=10)
        await asyncio.sleep(0.5)
        errors = [event for event in voice.events() if event["type"] == "voice_error"]
        request_id = service.finals[0]["request_id"]
        assert [(error["kind"], error["request_id"]) for error in errors] == [("tts_hakka_unavailable", request_id)]
        # Only the first unit was tried, twice; nothing after it was synthesised or played.
        assert [(request["gen_text"], request["dialect_id"]) for request in requests] == [("客：第一句。", "hailu")] * 2
        assert voice.mandarin.texts == []
        assert voice.speaker.played == 0 and all(played == 0 for played, _ in voice.speaker.finished)
    finally:
        await voice.session.aclose()
        await voice.bridge.close()
        await hakka_tts.aclose()
