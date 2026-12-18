"""Real speech services, nothing replaced: xAI synthesis and gohakka-infra recognition (#12).

Each run spends 2 xAI syntheses and 3 gohakka-infra recognitions. The keys come
only from the explicit, git-ignored env file HAKKAGPT_V2_E2E_ENV_FILE
(XAI_API_KEY, XAI_VOICE, GOHAKKA_ASR_URL, GOHAKKA_ASR_TOKEN); without them
these tests fail rather than skip. Speech made by the production synthesis is
recognised by the production recogniser, so both are checked by meaning.
"""
import os
import socket
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest
from dotenv import dotenv_values
from livekit import rtc
from livekit.agents.utils import http_context

from hakka_voice.agent import build_tts
from hakka_voice.config import VoiceSettings
from gohakka_kit.voice.gohakka_stt import GohakkaSTT, Recognition, RecognitionFailure

pytestmark = pytest.mark.e2e

NAMES = ("XAI_API_KEY", "XAI_VOICE", "GOHAKKA_ASR_URL", "GOHAKKA_ASR_TOKEN")


@pytest.fixture(scope="module")
def settings():
    path = os.environ.get("HAKKAGPT_V2_E2E_ENV_FILE")
    if not path or not Path(path).is_file():
        pytest.fail("HAKKAGPT_V2_E2E_ENV_FILE must name the V2 e2e env file (run make v2-voice-e2e)")
    values = dotenv_values(path)
    missing = [name for name in NAMES if not values.get(name)]
    if missing:
        pytest.fail("the V2 e2e env file lacks " + ", ".join(missing))
    chosen = {name: values[name] for name in NAMES}
    chosen["GOHAKKA_ASR_URL"] = reachable_from_host(chosen["GOHAKKA_ASR_URL"])
    return VoiceSettings(HAKKAGPT_INTERNAL_SERVICE_TOKEN="unused", **chosen)


def reachable_from_host(url: str) -> str:
    """The env file is written for containers: `host.docker.internal` is this host's loopback here."""
    parts = urlsplit(url)
    try:
        socket.getaddrinfo(parts.hostname, parts.port)
    except socket.gaierror:
        if parts.hostname != "host.docker.internal":
            raise
        return urlunsplit(parts._replace(netloc=f"127.0.0.1:{parts.port}" if parts.port else "127.0.0.1"))
    return url


async def synthesize(settings, text) -> list[rtc.AudioFrame]:
    tts = build_tts(settings)
    frames = []
    try:
        # Outside a worker job, LiveKit plugins need their HTTP context opened explicitly.
        async with http_context.open(), tts.stream() as stream:
            stream.push_text(text)
            stream.end_input()
            async for audio in stream:
                frames.append(audio.frame)
    finally:
        await tts.aclose()
    assert frames, "xAI returned no audio"
    return frames


async def recognize(settings, frames, language):
    recognizer = GohakkaSTT(url=settings.gohakka_asr_url, token=settings.gohakka_asr_token.get_secret_value())
    try:
        event = await recognizer.recognize(frames, language=language)
    finally:
        await recognizer.aclose()
    return event.alternatives[0]


@pytest.mark.parametrize(("language", "text", "words"), [
    ("zh", "今天天氣很好，我們一起去公園散步吧。", ("天氣", "公園", "散步")),
    ("en", "The weather is lovely today, let's take a walk in the park.", ("weather", "park", "walk")),
])
async def test_xai_speech_is_recognised_by_gohakka_whisper(settings, language, text, words):
    frames = await synthesize(settings, text)
    seconds = sum(frame.duration for frame in frames)
    assert 1.5 < seconds < 20, seconds
    result = await recognize(settings, frames, language)
    assert isinstance(result, Recognition) and not isinstance(result, RecognitionFailure), result
    assert result.language == language
    heard = result.text.lower()
    assert sum(word in heard for word in words) >= 2, heard
    if language == "zh":
        # Mandarin comes back in Traditional characters.
        assert "气" not in heard and "们" not in heard


async def test_silence_is_recognised_as_nothing_usable(settings):
    silence = [rtc.AudioFrame(data=b"\0\0" * 16000, sample_rate=16000, num_channels=1, samples_per_channel=16000)]
    result = await recognize(settings, silence, "zh")
    # The server answered (a failed call would be a RecognitionFailure); Whisper hears nothing
    # usable in silence, at most a short hallucination.
    assert not isinstance(result, RecognitionFailure), result
    assert len(result.text.strip()) <= 8, result
