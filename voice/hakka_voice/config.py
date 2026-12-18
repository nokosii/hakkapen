"""Voice worker configuration, from the environment only (never an implicit .env, ADR-0006).

LiveKit's own `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` are read
by LiveKit Agents itself.
"""

from pydantic import AliasChoices, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from gohakka_kit.voice.gohakka_stt import HAKKA_WHISPER
from gohakka_kit.voice.hakka_tts import MODEL_ID as HAKKA_TTS_MODEL
from gohakka_kit.voice.language_id import (CLASSIFIER_FILES, check_loads, fetch_models, load_heads,
                                           missing_classifier_files)


def _prefixed_or_morari(name: str) -> AliasChoices:
    """`HAKKAGPT_VOICE_<name>`, or Morari's own name for the same setting."""
    return AliasChoices(f"HAKKAGPT_VOICE_{name}", name)


class VoiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HAKKAGPT_VOICE_", extra="ignore")

    # The Agent Service's internal origin and its service token.
    agent_service_url: str = "http://127.0.0.1:8030"
    internal_service_token: SecretStr = Field(default=SecretStr(""),
                                              validation_alias="HAKKAGPT_INTERNAL_SERVICE_TOKEN")
    livekit_num_idle_processes: int = Field(default=1, ge=0)
    # Jobs (rooms) one worker process tree is sized for; its reported load is
    # active jobs / this, never the host's CPU (see agent.create_server).
    max_jobs: int = Field(default=25, ge=1)
    # The worker's own health HTTP listener (LiveKit Agents); 0 picks a free port.
    health_port: int = Field(default=8081, ge=0, le=65535)
    livekit_initialize_process_timeout: float = Field(default=30.0, gt=0)
    # The room is closed after this long with the microphone off and nothing playing.
    voice_idle_timeout_seconds: float = Field(default=900, gt=0)
    # Mandarin and English speech synthesis (xAI), the same names as Morari.
    xai_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_VOICE_XAI_API_KEY", "XAI_API_KEY"))
    xai_voice: str = Field(default="eve", validation_alias=AliasChoices("HAKKAGPT_VOICE_XAI_VOICE", "XAI_VOICE"))
    # gohakka-infra speech recognition (Whisper), the same names as Morari.
    gohakka_asr_url: str = Field(default="", validation_alias=AliasChoices(
        "HAKKAGPT_VOICE_GOHAKKA_ASR_URL", "GOHAKKA_ASR_URL"))
    gohakka_asr_token: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_VOICE_GOHAKKA_ASR_TOKEN", "GOHAKKA_ASR_TOKEN"))
    # Hakka recognition and speech on the same gohakka-infra (#13). The dialect is
    # never a setting: each utterance uses its session's (sixian or hailu).
    gohakka_hakka_asr_model: str = Field(
        default=HAKKA_WHISPER, validation_alias=_prefixed_or_morari("GOHAKKA_HAKKA_ASR_MODEL"))
    gohakka_hakka_tts_model: str = Field(
        default=HAKKA_TTS_MODEL, validation_alias=_prefixed_or_morari("GOHAKKA_HAKKA_TTS_MODEL"))
    gohakka_hakka_tts_ref_id: str = Field(
        default="ov-default-016-kiwi", validation_alias=_prefixed_or_morari("GOHAKKA_HAKKA_TTS_REF_ID"))
    # Spoken-language identification for `auto` (gohakka-kit language_id): the trained
    # classifiers (CLASSIFIER_FILES) and the download cache of the base models they read.
    language_id_classifier_dir: str = Field(
        default="", validation_alias=_prefixed_or_morari("LANGUAGE_ID_CLASSIFIER_DIR"))
    language_id_model_dir: str = Field(default="", validation_alias=_prefixed_or_morari("LANGUAGE_ID_MODEL_DIR"))
    # Unset (blank): the most likely language wins. Set: Hakka or English that
    # wins below its threshold is taken as Mandarin.
    language_id_hakka_threshold: float | None = Field(
        default=None, ge=0, le=1, validation_alias=_prefixed_or_morari("LANGUAGE_ID_HAKKA_THRESHOLD"))
    language_id_english_threshold: float | None = Field(
        default=None, ge=0, le=1, validation_alias=_prefixed_or_morari("LANGUAGE_ID_ENGLISH_THRESHOLD"))
    # Only for test stacks without the models: `auto` is then taken as Mandarin.
    # It must be said explicitly; leaving the directories unset refuses to start.
    language_id_disabled: bool = False
    # Too-quiet judged on the microphone's own level (voice-agent-kit raw_level, #46). On: the worker
    # announces "auto gain control off" to its clients, and a microphone whose client reports it off
    # is judged and raised as the kit does. Off (the default): nothing is announced and voice
    # behaves exactly as before #46.
    raw_level: bool = False
    # Three switches of voice-agent-kit / gohakka-kit 0.5 (#47, Spec Morari-work#554); each off is
    # exactly the behaviour before #47.
    # An `auto` utterance whose language identification times out or fails is recognised in the
    # session's last known language (selected, or identified) instead of Mandarin.
    reuse_last_language: bool = True
    # A final whose every text segment scores past its language's rule (gohakka-kit
    # DEFAULT_CONFIDENCE_RULES, on gohakka's per-segment `segments`) is dropped: no caption,
    # nothing sent to the assistant.
    confidence_drop: bool = True
    # On a microphone reported raw (needs raw_level), the too-quiet threshold rises over the
    # measured ambient noise. Off by default: in the kit's measurement it dropped speech followed
    # closely by a loud sound (voice-agent-kit docs/raw-level.md).
    noise_threshold: bool = False

    @field_validator("language_id_hakka_threshold", "language_id_english_threshold", mode="before")
    @classmethod
    def blank_threshold_is_unset(cls, value):
        return None if isinstance(value, str) and not value.strip() else value


def missing_settings(settings: VoiceSettings) -> list[str]:
    """The settings the worker cannot run without, by environment name."""
    required = {
        "HAKKAGPT_INTERNAL_SERVICE_TOKEN": settings.internal_service_token.get_secret_value(),
        "XAI_API_KEY": settings.xai_api_key.get_secret_value(),
        "GOHAKKA_ASR_URL": settings.gohakka_asr_url,
        "GOHAKKA_ASR_TOKEN": settings.gohakka_asr_token.get_secret_value(),
    }
    if not settings.language_id_disabled:
        required["HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR"] = settings.language_id_classifier_dir
        required["HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR"] = settings.language_id_model_dir
    return [name for name, value in required.items() if not value.strip()]


def require_language_models(settings: VoiceSettings) -> None:
    """Load the trained classifiers, fetch the base models and try them once before taking jobs.

    Each job process then loads the base models from the model directory alone.
    Nothing is checked when identification is explicitly disabled.
    """
    if settings.language_id_disabled:
        return
    absent = missing_classifier_files(settings.language_id_classifier_dir)
    if absent:
        raise SystemExit(f"Voice worker refuses to start: HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR lacks "
                         f"{', '.join(absent)}; it must hold {', '.join(CLASSIFIER_FILES)}.")
    try:
        load_heads(settings.language_id_classifier_dir)
    except Exception as error:
        raise SystemExit("Voice worker refuses to start: the language classifiers cannot be loaded "
                         f"({type(error).__name__}).") from error
    try:
        fetch_models(settings.language_id_model_dir)
    except Exception as error:
        raise SystemExit("Voice worker refuses to start: the language identification models are not in "
                         f"HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR and could not be downloaded ({type(error).__name__}).") \
            from error
    code = check_loads(settings.language_id_classifier_dir, settings.language_id_model_dir)
    if code != 0:
        raise SystemExit("Voice worker refuses to start: the language identification models do not load "
                         f"(exit code {code}; traceback above).")
