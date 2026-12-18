"""hakkaGPT's settings for the shared voice parts (voice-agent-kit, gohakka-kit; #30).

Everything a kit leaves to its consumer is chosen here: the RPC name and
languages of the language selection, the stop and filler words of the
barge-in rule, the trace writer. Names and contracts the browser sees stay
exactly as before the kits (`hakkagpt.voice.set_language`, the log event names).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from gohakka_kit.voice.confidence import DEFAULT_CONFIDENCE_RULES, ConfidenceRule
from gohakka_kit.voice.gohakka_stt import DEFAULT_LANGUAGE
from gohakka_kit.voice.speech_words import BARGE_IN
from voice_agent_kit.voice.raw_level import RawLevel
from voice_agent_kit.voice.voice_language import (FORBIDDEN_CALLER, INVALID_SELECTION, SelectedLanguageAdapter,
                                                  VoiceLanguage, register_set_language)
from voice_agent_kit.voice.voice_trace import LogTraceWriter, VoiceTraces

from .voice_pass import SELECTIONS

__all__ = ["DEFAULT_SELECTION", "FORBIDDEN_CALLER", "INVALID_SELECTION", "SET_LANGUAGE_RPC", "confidence_rules",
           "false_barge_in", "raw_level", "register_language_rpc", "selected_language_adapter", "selection", "traces"]

SET_LANGUAGE_RPC = "hakkagpt.voice.set_language"
DEFAULT_SELECTION = "zh"


def selection(language: str | None = DEFAULT_SELECTION) -> VoiceLanguage:
    """A job's voice-input language selection, starting from the pass's (zh when unknown)."""
    return VoiceLanguage(language, selections=SELECTIONS, default=DEFAULT_SELECTION)


def register_language_rpc(local_participant, voice_language: VoiceLanguage, *, caller_identity: str,
                          log_fields: dict) -> None:
    register_set_language(local_participant, voice_language, rpc_name=SET_LANGUAGE_RPC,
                          caller_identity=caller_identity, log_fields=log_fields)


def selected_language_adapter(*, stt, vad, voice_language: VoiceLanguage, voice_traces: VoiceTraces | None = None,
                              raw_level: RawLevel | None = None) -> SelectedLanguageAdapter:
    # An `auto` utterance dropped before identification is named Mandarin, as recognition does.
    return SelectedLanguageAdapter(stt=stt, vad=vad, selection=voice_language, default_language=DEFAULT_LANGUAGE,
                                   traces=voice_traces, raw_level=raw_level)


def raw_level(enabled: bool, *, noise_threshold: bool = False) -> RawLevel:
    """One job's raw-level switch (#46), with the kit's measured thresholds (docs/integration-guide.md).

    `noise_threshold` (#47) raises the too-quiet threshold over the ambient noise of a raw microphone;
    it has no effect while raw level is off or the microphone is not reported raw."""
    return RawLevel(enabled=enabled, noise_threshold=noise_threshold)


def confidence_rules(enabled: bool) -> Mapping[str, Sequence[ConfidenceRule]]:
    """The recognizer's low-confidence drop rules (#47): gohakka-kit's measured defaults, or none at all."""
    return DEFAULT_CONFIDENCE_RULES if enabled else {}


def traces(session_id: str) -> VoiceTraces:
    """One job's utterance traces, written only as log lines: hakkaGPT keeps no trace table."""
    return VoiceTraces(session_id=session_id, writer=LogTraceWriter())


def false_barge_in(text: str, reply: str) -> str | None:
    """Why `text` heard over `reply` does not interrupt it (Mandarin and Hakka stop and filler words)."""
    return BARGE_IN.false_barge_in(text, reply)
