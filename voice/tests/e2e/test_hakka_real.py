"""Hakka voice against the real services and models, nothing replaced (#13).

Each run spends 5 gohakka-infra recognitions and 2 gohakka-infra Hakka
syntheses (OmniVoice). Language identification runs the real trained
classifiers (HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR, set by
scripts/voice-e2e.sh) on real speech: tests/e2e/fixtures holds one short
Mandarin and one English clip made by the production xAI voice and one Hakka
(sixian) clip made by gohakka-infra OmniVoice, made once on 2026-11-18, plus a
Mandarin and an English human recording (Common Voice, CC0). The human Hakka
recording (HAT corpus) may not be redistributed, so it is read from the host
path HAKKAGPT_VOICE_E2E_HUMAN_HAKKA_CLIP (set by scripts/voice-e2e.sh).
See fixtures/README.md.
"""
import logging
import os
import wave
from pathlib import Path

import numpy as np
import pytest
from livekit import rtc

from gohakka_kit.voice.gohakka_stt import GohakkaSTT, Recognition, RecognitionFailure
from gohakka_kit.voice.hakka_tts import HakkaTTS
from gohakka_kit.voice.language_id import LanguageClassifier

from .test_speech_real import settings  # noqa: F401 (fixture)

pytestmark = pytest.mark.e2e

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def classifier():
    directories = [os.environ.get(name) for name in ("HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR",
                                                      "HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR")]
    if not all(directories):
        pytest.fail("the language identification directories are not set (run make v2-voice-e2e)")
    classifier = LanguageClassifier(classifier_dir=directories[0], model_dir=directories[1])
    classifier(np.zeros(16000, dtype=np.float32))  # warmed as the worker's prewarm does
    return classifier


def clip(name) -> list[rtc.AudioFrame]:
    path = Path(name) if name.endswith(".wav") else FIXTURES / f"{name}.wav"
    with wave.open(str(path)) as source:
        assert (source.getnchannels(), source.getsampwidth(), source.getframerate()) == (1, 2, 16000)
        pcm = source.readframes(source.getnframes())
    return [rtc.AudioFrame(data=pcm, sample_rate=16000, num_channels=1, samples_per_channel=len(pcm) // 2)]


def recognizer(settings, *, classify=None, dialect="sixian"):
    async def session_dialect():
        return dialect
    return GohakkaSTT(url=settings.gohakka_asr_url, token=settings.gohakka_asr_token.get_secret_value(),
                      classify=classify, dialect=session_dialect)


async def recognize(stt, frames, language):
    try:
        return (await stt.recognize(frames, language=language)).alternatives[0]
    finally:
        await stt.aclose()


@pytest.mark.parametrize(("name", "words"), [
    ("zh", ("台北", "臺北", "下雨")), ("en", ("taipei", "rain")), ("hak", ("台北", "臺北"))])
async def test_auto_identifies_real_speech_and_recognises_it_in_that_language(settings, classifier, name, words,
                                                                             caplog):
    caplog.set_level(logging.INFO, logger="hakka-voice")
    result = await recognize(recognizer(settings, classify=classifier), clip(name), "auto")
    # Identified, not taken as zh after a failed or late identification.
    identified, = [record for record in caplog.records if record.getMessage() == "voice_language_identified"]
    assert identified.identify_error is None and getattr(identified, f"probability_{name}") > 0.5, \
        (identified.identify_error, identified.identify_ms)
    assert isinstance(result, Recognition) and not isinstance(result, RecognitionFailure), result
    assert (result.language, result.language_source) == (name, "auto")
    assert result.dialect == ("sixian" if name == "hak" else None)
    assert any(word in result.text.lower() for word in words), result.text


def human_hakka() -> str:
    path = os.environ.get("HAKKAGPT_VOICE_E2E_HUMAN_HAKKA_CLIP")
    if not path or not Path(path).is_file():
        pytest.fail("HAKKAGPT_VOICE_E2E_HUMAN_HAKKA_CLIP must name a human Hakka recording (run make v2-voice-e2e)")
    return path


def test_the_classifier_ranks_each_clip_first_human_speech_included(classifier):
    clips = {"zh": ["zh", "human_zh"], "en": ["en", "human_en"], "hak": ["hak", human_hakka()]}
    for language, names in clips.items():
        for name in names:
            samples = np.frombuffer(bytes(clip(name)[0].data), dtype=np.int16).astype(np.float32) / 32768
            probabilities = classifier(samples)
            assert max(probabilities, key=probabilities.get) == language, (name, probabilities)


@pytest.mark.parametrize(("dialect", "text", "words"), [
    ("sixian", "𠊎兜明晡日愛去台北食粄。", ("台北", "臺北")),
    ("hailu", "𠊎兜天光日愛去台北食粄。", ("台北", "臺北")),
])
async def test_hakka_speech_in_each_dialect_is_recognised_in_that_dialect(settings, dialect, text, words):
    tts = HakkaTTS(url=settings.gohakka_asr_url, token=settings.gohakka_asr_token.get_secret_value(),
                   sample_rate=16000)
    try:
        frames = [frame async for frame in tts.speak(text, dialect=dialect)]
    finally:
        await tts.aclose()
    seconds = sum(frame.duration for frame in frames)
    assert 1 < seconds < 20, seconds
    result = await recognize(recognizer(settings, dialect=dialect), frames, "hak")
    assert isinstance(result, Recognition) and not isinstance(result, RecognitionFailure), result
    assert (result.language, result.dialect) == ("hak", dialect)
    assert any(word in result.text for word in words), result.text
