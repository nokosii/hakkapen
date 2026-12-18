"""The three switches of voice-agent-kit / gohakka-kit 0.5 (#47, Spec Morari-work#554).

HAKKAGPT_VOICE_REUSE_LAST_LANGUAGE (on), HAKKAGPT_VOICE_CONFIDENCE_DROP (on)
and HAKKAGPT_VOICE_NOISE_THRESHOLD (off). Each is wired into the worker's own
recognizer (agent.build_stt) or raw level (kit.raw_level), and each, off,
gives exactly the behaviour before #47. The kits' own tests cover the rules;
these check that hakkaGPT's settings reach them.
"""
import httpx
import pytest
from livekit import rtc

import gohakka_kit.voice.gohakka_stt as gohakka_stt
from gohakka_kit.voice.confidence import DEFAULT_CONFIDENCE_RULES, LOW_CONFIDENCE

from hakka_voice import kit
from hakka_voice.agent import build_stt
from hakka_voice.config import VoiceSettings

HAKKA_WHISPER = "whisper-large-v2-taiwanese-hakka-v1"
HAK = {"zh": 0.1, "en": 0.0, "hak": 0.9}


def speech():
    return [rtc.AudioFrame(data=b"\1\0" * 4800, sample_rate=48000, num_channels=1, samples_per_channel=4800)]


class Recognizer:
    """gohakka-infra's /v1/asr/sync, answering every request with `payload` and keeping the models asked for."""

    def __init__(self, payload):
        self.payload, self.models = payload, []

    def __call__(self, request):
        body = request.content.decode("latin-1")
        self.models.append(body.split('name="model_id"\r\n\r\n', 1)[1].split("\r\n", 1)[0])
        return httpx.Response(200, json=self.payload)


async def hakka_dialect():
    return "sixian"


def stt(settings, server, classify=None):
    recognizer = build_stt(settings, classify=classify, dialect=hakka_dialect)
    recognizer._client._transport = httpx.MockTransport(server)
    return recognizer


async def recognize(recognizer, *languages):
    try:
        return [(await recognizer.recognize(speech(), language=language)).alternatives[0] for language in languages]
    finally:
        await recognizer.aclose()


def test_defaults_are_language_reuse_on_confidence_drop_on_noise_threshold_off(test_settings):
    assert (test_settings.reuse_last_language, test_settings.confidence_drop,
            test_settings.noise_threshold) == (True, True, False)


@pytest.mark.parametrize("name", ["REUSE_LAST_LANGUAGE", "CONFIDENCE_DROP", "NOISE_THRESHOLD"])
@pytest.mark.parametrize("value", [True, False])
def test_each_switch_is_its_own_deployment_setting(monkeypatch, name, value):
    monkeypatch.setenv(f"HAKKAGPT_VOICE_{name}", str(value).lower())
    settings = VoiceSettings()
    assert getattr(settings, name.lower()) is value
    others = {"REUSE_LAST_LANGUAGE": True, "CONFIDENCE_DROP": True, "NOISE_THRESHOLD": False}
    for other, default in others.items():
        if other != name:
            assert getattr(settings, other.lower()) is default


# Language reuse: an `auto` utterance whose identification fails after a Hakka one.

def _classify_hakka_then_fail():
    answers = iter([HAK, RuntimeError("model broke")])

    def classify(_samples):
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer
    return classify


async def test_on_a_failed_identification_after_hakka_is_recognised_as_hakka(test_settings):
    server = Recognizer({"text": "好"})
    first, second = await recognize(stt(test_settings, server, _classify_hakka_then_fail()), "auto", "auto")
    assert (first.language, second.language, second.trace.language_reused) == ("hak", "hak", True)
    assert server.models == [HAKKA_WHISPER, HAKKA_WHISPER]


async def test_off_a_failed_identification_is_mandarin_as_before(test_settings):
    settings = test_settings.model_copy(update={"reuse_last_language": False})
    server = Recognizer({"text": "好"})
    first, second = await recognize(stt(settings, server, _classify_hakka_then_fail()), "auto", "auto")
    assert (first.language, second.language, second.trace.language_reused) == ("hak", "zh", False)
    assert server.models == [HAKKA_WHISPER, "whisper-large-v3-turbo"]


# Confidence drop: every text segment of a Hakka final says it is probably not speech.

SILENT_HAKKA = {"text": "好", "segments": [{"text": "好", "no_speech_prob": 0.9, "avg_logprob": -0.2,
                                             "compression_ratio": 1.0}]}


async def test_on_a_low_confidence_final_is_dropped_with_its_reason(test_settings):
    (result,) = await recognize(stt(test_settings, Recognizer(SILENT_HAKKA)), "hak")
    assert (result.dropped, result.trace.confidence_scores) == (LOW_CONFIDENCE, [0.9])
    assert result.text != "好"


async def test_off_the_same_final_is_kept_as_before(test_settings):
    settings = test_settings.model_copy(update={"confidence_drop": False})
    (result,) = await recognize(stt(settings, Recognizer(SILENT_HAKKA)), "hak")
    assert (result.text, result.dropped, result.trace.confidence_scores) == ("好", None, None)


def test_the_rules_are_gohakka_kits_measured_defaults_or_none():
    assert kit.confidence_rules(True) is DEFAULT_CONFIDENCE_RULES
    assert kit.confidence_rules(False) == {}


# Noise threshold: only the raw-level object the worker builds.

def test_noise_threshold_reaches_raw_level_and_is_off_by_default():
    assert kit.raw_level(True).noise_threshold is False and kit.raw_level(True).noise_floor() is None
    on = kit.raw_level(True, noise_threshold=True)
    assert on.noise_threshold is True and on.noise_floor() is not None


def test_noise_threshold_does_nothing_while_raw_level_is_off():
    raw_level = kit.raw_level(False, noise_threshold=True)
    raw_level.report("TR_1", False)
    raw_level.heard_track_sid = "TR_1"
    assert raw_level.raw() is False


@pytest.fixture(autouse=True)
def _fast_identification(monkeypatch):
    monkeypatch.setattr(gohakka_stt, "IDENTIFY_TIMEOUT", 0.5)
