"""Speech over the session's first reply, with voice activity detected from the audio itself (#34).

LiveKit's AgentSession, by default, feeds recognition silence instead of the
user's audio for the first seconds after the agent first speaks (its echo
cancellation warm-up). Recognition detects speech on its own audio here
(the kit's SelectedLanguageAdapter runs the VAD on the STT stream), so 停
said early in the first reply was never heard and the reply went on, against
the barge-in rule (integration guide: any speech but noise, fillers and echo
stops the reply). The session is built as production builds it; only the
microphone, the VAD's decision, recognition, synthesis and the Agent Service
are scripted.
"""
import asyncio
import time
from types import SimpleNamespace

import httpx
import pytest
from livekit import rtc
from livekit.agents.vad import VADEvent, VADEventType
from livekit.agents.voice.io import AudioInput

import hakka_voice.agent as module
from hakka_voice import kit
from hakka_voice.agent import AgentServiceRoutedLLM, build_agent_session
from hakka_voice.kit import selection as VoiceLanguage
from hakka_voice.service_voice_agent import ServiceVoiceAgent
from hakka_voice.voice_bridge import VoiceBridge
from voice_agent_kit.voice.resumable_tts import ResumableTTS

from .test_voice_session import REPLY, SESSION, Room, ScriptedSTT, SentenceTTS, Service, Speaker, frame, until

# About 6 s of reply audio: longer than LiveKit's 3 s warm-up.
LONG_REPLY = REPLY * 4


def silence():
    return rtc.AudioFrame(data=b"\0\0" * 1600, sample_rate=16000, num_channels=1, samples_per_channel=1600)


class SpeakingMicrophone(AudioInput):
    """Silence, except while the user speaks."""

    def __init__(self):
        super().__init__(label="microphone")
        self.speaking_until = 0.0

    def speak(self, seconds=0.5):
        self.speaking_until = time.monotonic() + seconds

    async def __anext__(self):
        await asyncio.sleep(0.01)
        return frame() if time.monotonic() < self.speaking_until else silence()


class EnergyVADStream:
    """Speech is any frame with sound in it; three silent frames end it."""

    def __init__(self):
        self.events = asyncio.Queue()
        self.speaking, self.silent = False, 0

    def _event(self, kind, **extra):
        return VADEvent(type=kind, samples_index=0, timestamp=time.monotonic(), speech_duration=0.5,
                        silence_duration=0.0, frames=[frame()], **extra)

    def push_frame(self, pushed):
        loud = any(bytes(pushed.data))
        if loud and not self.speaking:
            self.speaking, self.silent = True, 0
            self.events.put_nowait(self._event(VADEventType.START_OF_SPEECH, speaking=True))
            self.events.put_nowait(self._event(VADEventType.INFERENCE_DONE, speaking=True, probability=1.0))
        elif loud:
            self.silent = 0
        elif self.speaking:
            self.silent += 1
            if self.silent >= 3:
                self.speaking = False
                self.events.put_nowait(self._event(VADEventType.END_OF_SPEECH, speaking=False))

    def flush(self): ...
    def end_input(self): ...
    async def aclose(self): ...

    def __aiter__(self):
        return self

    async def __anext__(self):
        return await self.events.get()


class EnergyVAD:
    def stream(self):
        return EnergyVADStream()


@pytest.fixture
async def voice(monkeypatch, test_settings):
    microphone, speaker, service, room = SpeakingMicrophone(), Speaker(), Service([LONG_REPLY, "好，請說。"]), Room()
    recognizer = ScriptedSTT()
    monkeypatch.setattr(module, "build_tts", lambda settings: ResumableTTS(SentenceTTS()))
    bridge = VoiceBridge(url="http://service.invalid", token="t", user_id="1", session_id=SESSION,
                         transport=httpx.MockTransport(service))
    traces = kit.traces(SESSION)
    session = build_agent_session(test_settings, EnergyVAD(), selection=VoiceLanguage("zh"), stt=recognizer,
                                  traces=traces)
    session.input.audio, session.output.audio = microphone, speaker
    agent = ServiceVoiceAgent(bridge=bridge, llm=AgentServiceRoutedLLM(), traces=traces,
                              ctx=SimpleNamespace(room=SimpleNamespace(local_participant=room)))
    await session.start(agent=agent)
    try:
        yield SimpleNamespace(microphone=microphone, speaker=speaker, service=service, recognizer=recognizer)
    finally:
        await session.aclose()
        await bridge.close()


async def test_stop_said_as_the_first_reply_starts_stops_it(voice):
    voice.recognizer.texts.append("現在幾點")
    voice.microphone.speak()
    await until(lambda: voice.speaker.played > 0.3)
    started = time.monotonic()

    voice.recognizer.texts.append("停")
    voice.microphone.speak()
    await until(lambda: voice.speaker.finished, timeout=8)

    # Cut well inside the reply's 6 s, and well before LiveKit's 3 s warm-up would have ended.
    assert voice.speaker.finished[0][1] is True
    assert time.monotonic() - started < 2.5
    # Released once the barge-in is decided, 停 then goes to the Service as the next utterance.
    await until(lambda: ("final", "停", "zh") in voice.service.events)


async def test_echo_heard_as_the_first_reply_starts_resumes_it(voice):
    # Without the warm-up, the reply's own words coming back early are heard too: the barge-in rule
    # takes them as echo, and the reply resumes and plays to its end.
    voice.recognizer.texts.append("現在幾點")
    voice.microphone.speak()
    await until(lambda: voice.speaker.played > 0.3)

    voice.recognizer.texts.append(LONG_REPLY[:20])
    voice.microphone.speak()
    await until(lambda: voice.speaker.resumes, timeout=8)
    await until(lambda: voice.speaker.finished, timeout=15)

    assert voice.speaker.pauses
    assert voice.speaker.finished[0][1] is False
    assert [event for event in voice.service.events if event[0] == "final"] == [("final", "現在幾點", "zh")]
