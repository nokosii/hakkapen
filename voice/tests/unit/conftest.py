import os

import pytest

# The worker reads only the environment; tests must never see a real key.
for name in list(os.environ):
    if name.startswith(("HAKKAGPT_VOICE_", "LIVEKIT_", "LANGUAGE_ID_", "GOHAKKA_HAKKA_")) or name in (
            "XAI_API_KEY", "GOHAKKA_ASR_URL", "GOHAKKA_ASR_TOKEN", "HAKKAGPT_INTERNAL_SERVICE_TOKEN"):
        del os.environ[name]


@pytest.fixture
def test_settings():
    from hakka_voice.config import VoiceSettings
    return VoiceSettings(HAKKAGPT_INTERNAL_SERVICE_TOKEN="service-token", XAI_API_KEY="xai-key",
                         GOHAKKA_ASR_URL="http://asr.invalid", GOHAKKA_ASR_TOKEN="asr-token")
