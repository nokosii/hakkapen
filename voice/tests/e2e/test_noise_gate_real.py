"""Real noise and real short words through the worker's own recognition pipeline (#25).

Each clip goes through SelectedLanguageAdapter as the worker builds it: Silero
VAD with the worker's defaults, the noise gate (voice-agent-kit speech_gate) and real
gohakka-infra recognition. Noise must leave no usable final (so no turn and no
caption); short words must be recognised. tests/e2e/fixtures/gate holds the
clips; see fixtures/README.md for where each comes from.

Each run spends at most 14 gohakka-infra recognitions: the noise the gate stops
is never sent.
"""
import logging
import wave
from pathlib import Path

import numpy as np
import pytest
from livekit import rtc
from livekit.agents.stt import SpeechEventType
from livekit.plugins import silero

from hakka_voice.kit import false_barge_in
from gohakka_kit.voice.gohakka_stt import GohakkaSTT, RecognitionFailure
from hakka_voice.kit import selected_language_adapter, selection as VoiceLanguage

from .test_hakka_real import classifier  # noqa: F401 (fixture)
from .test_speech_real import settings  # noqa: F401 (fixture)

pytestmark = pytest.mark.e2e

GATE = Path(__file__).parent / "fixtures" / "gate"
REPLY = "好的，現在是下午三點十五分，今天天氣晴朗，適合出門散步。"


def samples(name, gain_db=0.0) -> np.ndarray:
    with wave.open(str(GATE / f"{name}.wav")) as source:
        assert (source.getnchannels(), source.getsampwidth(), source.getframerate()) == (1, 2, 16000)
        pcm = np.frombuffer(source.readframes(source.getnframes()), dtype=np.int16)
    if gain_db:
        pcm = (pcm.astype(np.float32) * 10 ** (gain_db / 20)).astype(np.int16)
    return pcm


async def finals(settings, pcm, language, *, classify=None, dialect="sixian", reply_playing=False):
    """Every final the pipeline gives for `pcm` with half a second of silence before and one after."""
    async def session_dialect():
        return dialect

    recognizer = GohakkaSTT(url=settings.gohakka_asr_url, token=settings.gohakka_asr_token.get_secret_value(),
                            classify=classify, dialect=session_dialect)
    adapter = selected_language_adapter(stt=recognizer, vad=silero.VAD.load(), voice_language=VoiceLanguage(language))
    adapter.reply_playing = lambda: reply_playing
    audio = np.concatenate([np.zeros(8000, dtype=np.int16), pcm, np.zeros(16000, dtype=np.int16)])
    stream = adapter.stream()
    try:
        # 20 ms frames, as a room delivers them.
        for start in range(0, len(audio), 320):
            chunk = audio[start:start + 320]
            stream.push_frame(rtc.AudioFrame(data=chunk.tobytes(), sample_rate=16000, num_channels=1,
                                             samples_per_channel=len(chunk)))
        stream.end_input()
        return [event.alternatives[0] async for event in stream
                if event.type == SpeechEventType.FINAL_TRANSCRIPT]
    finally:
        await stream.aclose()
        await recognizer.aclose()


def usable(results):
    return [result for result in results if result.text.strip()]


@pytest.mark.parametrize(("name", "gain_db"), [
    # Recognised, then dropped as a subtitle phrase or a sound word; what Whisper
    # wrote for them on 2026-11-20 (it varies from call to call).
    ("knock", 0),  # 字幕志願者 李宗盛, the incident's phrase
    ("clock_tick", 0),  # 字幕志願者 楊棟梁
    ("cough", 0),  # 咳咳咳, or another drawn-out sound such as 噢噢噢噢噢
    ("cough_2", 0),  # 咳咳
    ("sneeze", 0),  # Achoo!
    # Never recognised.
    ("cough_short", 0),  # the gate: too short
    ("cough", -40),  # near silence
    ("keyboard", 0),  # the VAD hears no speech
])
async def test_noise_gives_no_turn_and_no_caption(settings, name, gain_db, caplog):
    caplog.set_level(logging.INFO, logger="hakka-voice")
    results = await finals(settings, samples(name, gain_db), "zh")
    assert not usable(results), [result.text for result in results]
    assert not any(isinstance(result, RecognitionFailure) for result in results), results
    # Every utterance the VAD opened was dropped, each with its one log line.
    dropped = [record for record in caplog.records if record.getMessage() == "voice_utterance_dropped"]
    assert [record.reason for record in dropped] == [result.dropped for result in results]


async def test_silence_opens_no_utterance(settings):
    assert await finals(settings, np.zeros(32000, dtype=np.int16), "zh") == []


@pytest.mark.parametrize(("name", "language", "words"), [
    ("zh_hao", "zh", ("好",)), ("zh_dui", "zh", ("對",)), ("zh_ting", "zh", ("停",)),
    ("human_shi", "zh", ("是",)),
    # Hakka 停 is sometimes heard as another word by the Hakka model; it must still be recognised.
    ("hak_hao", "hak", ("好",)), ("hak_dui", "hak", ("對",)), ("hak_ting", "hak", ()),
])
async def test_short_words_are_recognised(settings, name, language, words):
    [result] = await finals(settings, samples(name), language)
    assert result.dropped is None and not isinstance(result, RecognitionFailure), result
    assert result.text.strip() and (not words or any(word in result.text for word in words)), result.text


async def test_stop_said_over_a_reply_interrupts_it_with_auto_language(settings, classifier):  # noqa: F811
    [result] = await finals(settings, samples("zh_ting"), "auto", classify=classifier)
    assert result.dropped is None and result.language_source == "auto", result
    assert "停" in result.text and false_barge_in(result.text, REPLY) is None, result.text


def stop_cut_short():
    """zh_ting.wav cut to 0.04-0.31 s, its onset kept and its tail lost: 0.16 s voiced at
    -12.3 dBFS, as the test site's worker heard the same clip said over a playing reply
    (2026-11-20, #25 QA)."""
    return samples("zh_ting")[640:4960]


async def test_stop_cut_short_over_a_playing_reply_is_recognised_and_interrupts_it(settings):  # noqa: F811
    [result] = await finals(settings, stop_cut_short(), "zh", reply_playing=True)
    assert result.dropped is None and not isinstance(result, RecognitionFailure), result
    assert "停" in result.text and false_barge_in(result.text, REPLY) is None, result.text


async def test_the_same_cut_with_no_reply_playing_is_too_short(settings):  # noqa: F811
    [result] = await finals(settings, stop_cut_short(), "zh")
    assert result.dropped == "too_short" and not result.text.strip(), result
