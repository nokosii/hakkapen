"""The worker refuses to start without what Hakka voice and language identification need (#13)."""
import pytest

from hakka_voice.config import VoiceSettings, missing_settings, require_language_models

BASE = dict(HAKKAGPT_INTERNAL_SERVICE_TOKEN="t", XAI_API_KEY="x", GOHAKKA_ASR_URL="http://asr.invalid",
            GOHAKKA_ASR_TOKEN="a")


def test_language_identification_directories_are_required():
    assert missing_settings(VoiceSettings(**BASE)) == [
        "HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR", "HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR"]


def test_only_an_explicit_switch_runs_without_identification():
    settings = VoiceSettings(**BASE, language_id_disabled=True)
    assert missing_settings(settings) == []
    require_language_models(settings)  # checks nothing


def test_a_classifier_directory_without_the_trained_files_refuses_to_start(tmp_path):
    (tmp_path / "ecapa_lr_emb.pkl").write_bytes(b"")
    settings = VoiceSettings(**BASE, LANGUAGE_ID_CLASSIFIER_DIR=str(tmp_path), LANGUAGE_ID_MODEL_DIR=str(tmp_path))
    with pytest.raises(SystemExit, match="xlsr_lr_l18.pkl"):
        require_language_models(settings)


def test_morari_names_are_read_and_a_blank_threshold_is_unset(monkeypatch):
    monkeypatch.setenv("GOHAKKA_HAKKA_TTS_REF_ID", "voice-2")
    monkeypatch.setenv("LANGUAGE_ID_HAKKA_THRESHOLD", " ")
    monkeypatch.setenv("HAKKAGPT_VOICE_LANGUAGE_ID_ENGLISH_THRESHOLD", "0.7")
    settings = VoiceSettings(**BASE)
    assert (settings.gohakka_hakka_tts_ref_id, settings.language_id_hakka_threshold,
            settings.language_id_english_threshold) == ("voice-2", None, 0.7)
    assert (settings.gohakka_hakka_asr_model, settings.gohakka_hakka_tts_model) == (
        "whisper-large-v2-taiwanese-hakka-v1", "omnivoice-hakka-community-1")
