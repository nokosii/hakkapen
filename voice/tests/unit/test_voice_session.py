"""A real AgentSession, built as production builds it, with scripted voice activity and recognition.

Speech over a reply pauses it; only a real interruption ("停", "等", a new
question) stops it; noise, fillers and echo resume it (Morari #84). The
Agent Service is an httpx mock that answers like the real one.
"""
import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest
from livekit import rtc
from livekit.agents import stt, tts
from livekit.agents.types import NOT_GIVEN
from livekit.agents.vad import VADEvent, VADEventType
from livekit.agents.voice.io import AudioInput, AudioOutput, AudioOutputCapabilities
from livekit.plugins import silero  # noqa: F401  (production's VAD; see build_agent_session)

import hakka_voice.agent as module
from hakka_voice.agent import AgentServiceRoutedLLM, build_agent_session, build_stt
from gohakka_kit.voice.gohakka_stt import Recognition, default_dialect
from voice_agent_kit.voice.resumable_tts import ResumableTTS
from hakka_voice.service_voice_agent import EVENTS_TOPIC, ServiceVoiceAgent
from hakka_voice.voice_bridge import VoiceBridge
from voice_agent_kit.voice.voice_language import SelectedLanguageAdapter

from hakka_voice import kit
from hakka_voice.kit import selection as VoiceLanguage

SESSION = "11111111-1111-1111-1111-111111111111"
REPLY = "好的，現在是下午三點十五分，今天天氣晴朗，適合出門散步。"
CHARACTER = 0.05  # seconds of reply audio per character


def frame():
    # Heard speech must be loud enough to pass the noise gate (the kit's speech_gate): -18 dBFS.
    return rtc.AudioFrame(data=b"\0\x10" * 1600, sample_rate=16000, num_channels=1, samples_per_channel=1600)


class Microphone(AudioInput):
    def __init__(self):
        super().__init__(label="microphone")

    async def __anext__(self):
        await asyncio.sleep(0.01)
        return frame()


class VADStream:
    def __init__(self):
        self.events = asyncio.Queue()

    def push_frame(self, _frame): ...
    def flush(self): ...
    def end_input(self): ...
    async def aclose(self): ...

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.events.get()


class ScriptedVAD:
    """Every stream (the session's and the STT adapter's) hears each utterance, two seconds long."""

    def __init__(self):
        self.streams = []

    def stream(self):
        self.streams.append(VADStream())
        return self.streams[-1]

    def utterance(self, *, voiced=2.0, heard=None):
        """Speech that opened on `voiced` seconds, then one window; all of it `heard` audio (`frame()` by default)."""
        def event(kind, *, silence_duration=0.0, **extra):
            return VADEvent(type=kind, samples_index=0, timestamp=time.monotonic(), speech_duration=voiced,
                            silence_duration=silence_duration, frames=[heard or frame()], **extra)

        for stream in self.streams:
            stream.events.put_nowait(event(VADEventType.START_OF_SPEECH, speaking=True))
            stream.events.put_nowait(event(VADEventType.INFERENCE_DONE, speaking=True, probability=1.0))
        return event


class ScriptedSTT(stt.STT):
    """Recognises the next scripted text, in the language the adapter asked for."""

    def __init__(self):
        super().__init__(capabilities=stt.STTCapabilities(streaming=False, interim_results=False))
        self.texts, self.languages = [], []

    async def _recognize_impl(self, buffer, *, language=NOT_GIVEN, conn_options):
        self.languages.append(language)
        return stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[
            Recognition(language=language, text=self.texts.pop(0), language_source="manual")])


class SentenceTTS(tts.TTS):
    def __init__(self):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=True), sample_rate=16000, num_channels=1)

    def synthesize(self, text, *, conn_options=None):
        raise NotImplementedError

    def stream(self, *, conn_options):
        return SentenceStream(tts=self, conn_options=conn_options)


class SentenceStream(tts.SynthesizeStream):
    async def _run(self, emitter):
        emitter.initialize(request_id="r", sample_rate=16000, num_channels=1, stream=True, mime_type="audio/pcm")
        emitter.start_segment(segment_id="s")
        async for item in self._input_ch:
            if isinstance(item, str):
                emitter.push(b"\0\0" * int(16000 * CHARACTER) * len(item))
        emitter.end_segment()


class Speaker(AudioOutput):
    """Plays captured audio in real time; while paused, nothing plays."""

    def __init__(self):
        super().__init__(label="speaker", capabilities=AudioOutputCapabilities(pause=True))
        self.queued = self.played = 0.0
        self.flushed = self.interrupted = False
        self.enabled = asyncio.Event()
        self.enabled.set()
        self.player = None
        self.pauses, self.resumes, self.finished = [], [], []

    async def capture_frame(self, frame):
        await super().capture_frame(frame)
        self.queued += frame.duration
        if self.player is None:
            self.on_playback_started(created_at=time.time())
            self.player = asyncio.create_task(self.play())

    def flush(self):
        super().flush()
        self.flushed = True

    def clear_buffer(self):
        self.interrupted = True

    def pause(self):
        self.enabled.clear()
        self.pauses.append(time.monotonic())

    def resume(self):
        self.enabled.set()
        self.resumes.append(time.monotonic())

    async def play(self):
        # Like LiveKit's room output, clearing ends playback even while paused.
        while not self.interrupted and not (self.flushed and self.queued <= 0):
            await asyncio.sleep(0.01)
            if self.enabled.is_set() and self.queued > 0:
                self.queued -= 0.01
                self.played += 0.01
        self.finished.append((round(self.played, 2), self.interrupted))
        self.on_playback_finished(playback_position=self.played, interrupted=self.interrupted)
        self.queued = self.played = 0.0
        self.flushed = self.interrupted = False
        self.player = None


class Service:
    """The Agent Service's voice routes: one completed reply per accepted utterance."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.events, self.finals = [], {}
        self.running = None

    async def __call__(self, request):
        body = json.loads(request.content)
        path = request.url.path
        if path == "/internal/voice/session":
            return httpx.Response(200, json={"user_id": "1", "session_id": SESSION, "active_run_id": self.running,
                                             "dialect": "sixian"})
        if path == "/internal/voice":
            self.events.append((body["event"], body.get("text"), body.get("language")))
            accepted = body["event"] == "final"
            if accepted:
                self.finals[body["request_id"]] = self.replies.pop(0)
                self.running = "run-" + body["request_id"]
            return httpx.Response(200, json=self.state(body["request_id"], "queued" if accepted else "running"))
        request_id = path.split("/")[-2] if path.endswith("/stream") else body["request_id"]
        if path.endswith("/stream"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"},
                                  content=self.stream(request_id))
        return httpx.Response(200, json=self.state(request_id, "completed"))

    def state(self, request_id, status):
        return {"session_id": SESSION, "request_id": request_id, "accepted_seq": 1,
                "run_id": "run-" + request_id, "status": status, "failure": None,
                "reply": self.finals.get(request_id) if status == "completed" else None,
                "tts_eligible": status == "completed", "active_run_id": None}

    async def stream(self, request_id):
        reply, run_id = self.finals[request_id], "run-" + request_id

        def sse(kind, data):
            return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()

        yield sse("accepted", {"request_id": request_id, "session_id": SESSION, "accepted_seq": 1,
                               "run_id": run_id, "status": "running"})
        yield sse("event", {"request_id": request_id, "session_id": SESSION, "run_id": run_id,
                            "event": {"type": "TEXT_BLOCK_DELTA", "reply_id": "m", "block_id": "b", "delta": reply}})
        self.running = None
        yield sse("final", {"request_id": request_id, "session_id": SESSION, "accepted_seq": 1,
                            "run_id": run_id, "status": "completed", "reply": reply})


async def until(condition, timeout=5):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


class Room:
    """What the agent sends on the room's data topic."""

    def __init__(self):
        self.sent = []

    async def send_text(self, payload, *, topic):
        self.sent.append((topic, json.loads(payload)))


@pytest.fixture
async def voice(monkeypatch, test_settings):
    vad, speaker, service, room = ScriptedVAD(), Speaker(), Service([REPLY, "好，請說。"]), Room()
    recognizer = ScriptedSTT()
    selection = VoiceLanguage("zh")
    monkeypatch.setattr(module, "build_tts", lambda settings: ResumableTTS(SentenceTTS()))
    bridge = VoiceBridge(url="http://service.invalid", token="t", user_id="1", session_id=SESSION,
                         transport=httpx.MockTransport(service))
    # As the worker builds them: one trace log line per utterance (#30).
    traces = kit.traces(SESSION)
    session = build_agent_session(test_settings, vad, selection=selection, stt=recognizer, traces=traces)
    session.input.audio, session.output.audio = Microphone(), speaker
    agent = ServiceVoiceAgent(bridge=bridge, llm=AgentServiceRoutedLLM(), traces=traces,
                              ctx=SimpleNamespace(room=SimpleNamespace(local_participant=room)))
    await session.start(agent=agent)

    async def say(text, **heard):
        if text is not None:
            recognizer.texts.append(text)
        event = vad.utterance(**heard)
        await asyncio.sleep(0.3)
        for stream in vad.streams:
            stream.events.put_nowait(event(VADEventType.END_OF_SPEECH, silence_duration=0.5))

    async def ask():
        await say("現在幾點")
        # The reply is playing before anything is heard over it.
        await until(lambda: speaker.played > 0.3)

    voice = SimpleNamespace(session=session, speaker=speaker, service=service, say=say, ask=ask, agent=agent,
                            room=room, recognizer=recognizer, selection=selection, vad=vad, traces=traces,
                            bridge=bridge)
    try:
        yield voice
    finally:
        await session.aclose()
        await bridge.close()


async def test_the_session_is_configured_as_morari(test_settings):
    vad = silero.VAD.load()
    recognizer = build_stt(test_settings, classify=None, dialect=default_dialect)
    session = build_agent_session(test_settings, vad, selection=VoiceLanguage("en"), stt=recognizer)
    # Silero detects speech, for the session and for the recognition adapter.
    assert session.vad is vad and vad.model == "silero"
    assert isinstance(session.stt, SelectedLanguageAdapter) and session.stt._vad is vad
    options = session.options
    # The end of an utterance is decided by its recognition result.
    assert options.turn_handling["turn_detection"] == "stt"
    # LiveKit's own interruption is off: ServiceVoiceAgent decides every barge-in.
    interruption = options.turn_handling["interruption"]
    assert interruption["min_duration"] == float("inf")
    assert interruption["resume_false_interruption"] is False
    assert options.preemptive_generation["enabled"] is False
    # Recognition hears the user from the first reply on (#34; test_voice_first_reply).
    assert options.aec_warmup_duration is None


@pytest.mark.parametrize("heard", ["嗯", "好", " ", "呃嗯", "嗯哼", "現在是下午三點十五分"])
async def test_noise_filler_or_echo_pauses_then_resumes_the_reply(voice, heard):
    await voice.ask()
    speaker, service = voice.speaker, voice.service
    events_before = list(service.events)
    started = time.monotonic()
    await voice.say(heard)

    await until(lambda: speaker.resumes)
    assert speaker.pauses[0] - started < 1
    # The paused reply finishes whole; this speech never reached the Service.
    await until(lambda: speaker.finished)
    assert speaker.finished == [(pytest.approx(len(REPLY) * CHARACTER, abs=0.05), False)]
    assert service.events == events_before


@pytest.mark.parametrize("heard", ["等一下，我想問明天的天氣", "停", "等", "幫我查高鐵時刻"])
async def test_a_real_interruption_stops_the_reply_and_is_answered(voice, heard):
    await voice.ask()
    speaker, service = voice.speaker, voice.service
    await voice.say(heard)

    await until(lambda: len(speaker.finished) == 2)
    first, second = speaker.finished
    assert first[1] is True and first[0] < len(REPLY) * CHARACTER
    assert second == (pytest.approx(len("好，請說。") * CHARACTER, abs=0.05), False)
    assert service.events[3:] == [("start", None, None), ("end", None, None), ("final", heard, "zh")]
    assert speaker.pauses and speaker.resumes and speaker.enabled.is_set()


async def test_a_turn_sends_its_room_events_in_the_hakkagpt_namespace(voice):
    await voice.ask()
    await until(lambda: voice.speaker.finished)
    await until(lambda: any(event["type"] == "reply_finished" for _topic, event in voice.room.sent))
    assert {topic for topic, _event in voice.room.sent} == {EVENTS_TOPIC} == {"hakkagpt.voice.events"}
    events = [event for _topic, event in voice.room.sent]
    assert [event["type"] for event in events] == [
        "start_of_speech", "end_of_speech", "final_transcript", "reply_finished"]
    assert len({event["request_id"] for event in events}) == 1
    final = events[2]
    assert (final["text"], final["language"], final["session_id"]) == ("現在幾點", "zh", SESSION)
    assert (events[3]["status"], events[3]["reply"]) == ("completed", REPLY)


async def test_each_utterance_is_recognised_in_the_language_selected_at_its_start(voice):
    await voice.say("What time is it")
    await until(lambda: voice.recognizer.languages)
    voice.selection.set("en", 1)
    await until(lambda: voice.speaker.finished)
    await voice.say("And tomorrow")
    await until(lambda: len(voice.recognizer.languages) == 2)
    assert voice.recognizer.languages == ["zh", "en"]
    await until(lambda: len(voice.service.events) == 6)
    assert [language for _event, _text, language in voice.service.events if language] == ["zh", "en"]


async def test_a_blank_recognition_opens_no_turn(voice):
    voice.service.replies.clear()
    await voice.say(" ")
    await until(lambda: len(voice.service.events) == 3)
    assert voice.service.events == [("start", None, None), ("end", None, None), ("failed", None, None)]


def quiet():
    """Near silence the VAD took for speech: -66 dBFS."""
    return rtc.AudioFrame(data=b"\x10\0" * 1600, sample_rate=16000, num_channels=1, samples_per_channel=1600)


@pytest.mark.parametrize(("heard", "reason"), [({"voiced": 0.1}, "too_short"), ({"heard": quiet()}, "too_quiet")])
async def test_noise_is_never_recognised_and_opens_no_turn(voice, heard, reason, caplog):
    caplog.set_level("INFO", logger="hakka-voice")
    voice.service.replies.clear()
    await voice.say(None, **heard)
    await until(lambda: len(voice.service.events) == 3)
    assert voice.service.events == [("start", None, None), ("end", None, None), ("failed", None, None)]
    assert voice.recognizer.languages == []
    assert not any(event["type"] in ("final_transcript", "voice_error") for _topic, event in voice.room.sent)
    [dropped] = [record for record in caplog.records if record.getMessage() == "voice_utterance_dropped"]
    assert dropped.reason == reason and dropped.language == "zh"
    [recognized] = [record for record in caplog.records if record.getMessage() == "voice_speech_recognized"]
    assert (recognized.dropped, recognized.characters) == (reason, 0)


async def test_quiet_noise_over_a_reply_resumes_it_without_recognition(voice):
    await voice.ask()
    events_before = list(voice.service.events)
    await voice.say(None, heard=quiet())
    await until(lambda: voice.speaker.resumes)
    await until(lambda: voice.speaker.finished)
    assert voice.speaker.finished == [(pytest.approx(len(REPLY) * CHARACTER, abs=0.05), False)]
    assert voice.service.events == events_before
    assert voice.recognizer.languages == ["zh"]


async def test_short_noise_over_a_reply_is_recognised_then_resumes_it(voice, caplog):
    # Over a reply nothing is too short: its text decides (the kit's speech_gate).
    caplog.set_level("INFO", logger="hakka-voice")
    await voice.ask()
    events_before = list(voice.service.events)
    await voice.say(" ", voiced=0.1)
    await until(lambda: voice.speaker.finished)
    assert voice.speaker.finished == [(pytest.approx(len(REPLY) * CHARACTER, abs=0.05), False)]
    assert voice.service.events == events_before
    assert voice.recognizer.languages == ["zh", "zh"]
    assert not any(record.getMessage() == "voice_utterance_dropped" for record in caplog.records)


async def test_stop_cut_short_by_the_browser_over_a_reply_still_interrupts_it(voice):
    # The test site's 停 arrived with 0.16 s voiced over a playing reply (#25 QA):
    # 0.06 s opened it, then one 0.1 s window.
    await voice.ask()
    await voice.say("停", voiced=0.06)
    await until(lambda: len(voice.speaker.finished) == 2)
    first, _second = voice.speaker.finished
    assert first[1] is True and first[0] < len(REPLY) * CHARACTER
    assert voice.service.events[3:] == [("start", None, None), ("end", None, None), ("final", "停", "zh")]


async def test_short_speech_seen_over_a_reply_that_did_not_hold_it_is_still_too_short(voice, caplog):
    # The adapter saw a reply playing at the speech start, but by the time the
    # agent decided, none was (it had just stopped): one decision, too short.
    caplog.set_level("INFO", logger="hakka-voice")
    voice.service.replies.clear()
    voice.session.stt.reply_playing = lambda: True
    await voice.say("好", voiced=0.06)
    await until(lambda: len(voice.service.events) == 3)
    assert voice.service.events == [("start", None, None), ("end", None, None), ("failed", None, None)]
    assert voice.recognizer.languages == ["zh"]
    assert not any(event["type"] == "final_transcript" for _topic, event in voice.room.sent)
    [dropped] = [record for record in caplog.records if record.getMessage() == "voice_utterance_dropped"]
    assert (dropped.reason, dropped.voiced_seconds, dropped.over_reply) == ("too_short", 0.16, False)
    [recognized] = [record for record in caplog.records if record.getMessage() == "voice_speech_recognized"]
    assert (recognized.dropped, recognized.characters) == ("too_short", 0)


async def test_the_agent_unlinks_its_reply_from_the_adapter_on_exit(voice):
    assert voice.session.stt.reply_playing() is False
    await voice.ask()
    assert voice.session.stt.reply_playing() is True
    await voice.agent.on_exit()
    assert voice.session.stt.reply_playing() is False


async def test_a_short_word_just_long_enough_is_recognised(voice):
    # The shortest real single syllable measured was 0.32 s voiced (the kit's speech_gate).
    await voice.say("好", voiced=0.2)
    await until(lambda: len(voice.service.events) >= 3)
    assert voice.service.events[2] == ("final", "好", "zh")


async def test_a_failed_recognition_sends_a_voice_error_event(voice, monkeypatch):
    from gohakka_kit.voice.gohakka_stt import STT_UNAVAILABLE, RecognitionFailure

    async def failing(buffer, *, language, conn_options):
        return stt.SpeechEvent(type=stt.SpeechEventType.FINAL_TRANSCRIPT, alternatives=[
            RecognitionFailure(language=language, text=" ", kind=STT_UNAVAILABLE)])
    monkeypatch.setattr(voice.recognizer, "_recognize_impl", failing)
    voice.recognizer.texts.append("unused")
    await voice.say("unused")
    await until(lambda: any(event["type"] == "voice_error" for _topic, event in voice.room.sent))
    errors = [event for topic, event in voice.room.sent if event["type"] == "voice_error"]
    assert errors == [{"type": "voice_error", "session_id": SESSION, "kind": STT_UNAVAILABLE}]
    assert {topic for topic, _event in voice.room.sent} == {EVENTS_TOPIC}
    await until(lambda: len(voice.service.events) == 3)
    assert voice.service.events[-1] == ("failed", None, None)


async def test_a_refused_utterance_sends_a_voice_error_with_the_refusal(voice):
    def refuse(request):
        return httpx.Response(429, json={"error": "voice_pending_limit", "message": "Too many."})
    voice.agent.bridge.client._transport = httpx.MockTransport(
        lambda request: refuse(request) if request.url.path == "/internal/voice" else voice.service(request))
    await voice.say("現在幾點")
    await until(lambda: any(event["type"] == "voice_error" for _topic, event in voice.room.sent))
    [error] = [event for _topic, event in voice.room.sent if event["type"] == "voice_error"]
    assert (error["status"], error["kind"]) == (429, "voice_pending_limit")


def test_the_worker_reports_its_jobs_not_the_hosts_cpu_as_load(test_settings):
    # A busy shared host must not stop LiveKit from dispatching rooms to the worker.
    load = module.job_load(test_settings)
    assert load(SimpleNamespace(active_jobs=[])) == 0.0
    assert load(SimpleNamespace(active_jobs=[object()] * 5)) == 5 / test_settings.max_jobs
    assert load(SimpleNamespace(active_jobs=[object()] * 500)) == 1.0
    server = module.create_server(test_settings)
    assert server.load_fnc is not None and server.load_fnc.__qualname__.startswith("job_load")
