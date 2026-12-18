"""The hakkaGPT voice worker: a LiveKit Agents server dispatched as `hakkagpt-voice` (#12).

    LIVEKIT_URL=... LIVEKIT_API_KEY=... LIVEKIT_API_SECRET=... \\
    HAKKAGPT_INTERNAL_SERVICE_TOKEN=... HAKKAGPT_VOICE_AGENT_SERVICE_URL=... \\
    XAI_API_KEY=... GOHAKKA_ASR_URL=... GOHAKKA_ASR_TOKEN=... \\
    uv run --locked python -m hakka_voice.agent start

Each job is one room of one voice pass (issued by the gateway). Before taking
the join, the worker checks that the participant is the pass's user in the
room issued for that user and session (voice_pass.py), and asks the Agent
Service whether the pass still admits them (key live, user not revoked since).
Otherwise it deletes the room and starts no conversation. A rejoin is checked
again (the kit's room lifecycle).

The pipeline is Morari's: Silero voice activity detection, spoken-language
identification for `auto`, a noise gate before and after recognition (#25),
the end of an utterance decided by its recognition result, LiveKit's own
interruption off (ServiceVoiceAgent decides every barge-in), Whisper
recognition through gohakka-infra (Hakka in the session's dialect), the reply
from the Agent Service, spoken with xAI or, for a Hakka voice turn,
gohakka-infra Hakka synthesis in the turn's dialect. Those parts come from
voice-agent-kit and gohakka-kit (kit.py holds hakkaGPT's choices); each
utterance leaves one `voice_utterance_trace` log line and, when its reply
plays, one `voice_reply_playback` (#30).
"""

from __future__ import annotations

import logging

import numpy as np

from livekit.agents import (AgentServer, AgentSession, APIConnectOptions, JobContext, JobProcess,
                            TurnHandlingOptions, cli, llm, room_io)
from livekit.agents.voice.agent_session import SessionConnectOptions
from livekit.plugins import silero, xai

from gohakka_kit.voice.gohakka_stt import SAMPLE_RATE, GohakkaSTT
from gohakka_kit.voice.hakka_tts import HakkaTTS
from gohakka_kit.voice.language_id import LanguageClassifier
from voice_agent_kit.voice.raw_level import RawLevel
from voice_agent_kit.voice.resumable_tts import ResumableTTS
from voice_agent_kit.voice.voice_idle import VoiceRoomLifecycle, end_room
from voice_agent_kit.voice.voice_language import VoiceLanguage
from voice_agent_kit.voice.voice_trace import VoiceTraces

from . import kit
from .config import VoiceSettings, missing_settings, require_language_models
from .service_voice_agent import ServiceVoiceAgent
from .voice_bridge import VoiceBridge
from .voice_pass import AGENT_NAME, PassRefused, read_pass

logger = logging.getLogger("hakka-voice")

settings = VoiceSettings()


def job_load(voice_settings: VoiceSettings):
    """The load this worker reports to LiveKit: its share of `max_jobs` in use.

    LiveKit Agents reports the host's CPU by default, and LiveKit stops sending
    jobs to a worker whose load is near 1: on a busy shared host a room would
    get no assistant. Jobs, not CPU, are what this worker is sized by.
    """
    def load(server: AgentServer) -> float:
        return min(len(server.active_jobs) / voice_settings.max_jobs, 1.0)
    return load


def create_server(voice_settings: VoiceSettings, **options) -> AgentServer:
    return AgentServer(
        load_fnc=job_load(voice_settings),
        num_idle_processes=voice_settings.livekit_num_idle_processes,
        initialize_process_timeout=voice_settings.livekit_initialize_process_timeout,
        # LiveKit drops a job this worker refuses as full and never offers it
        # again, so a busy host would leave the room without an agent (Morari #30).
        load_threshold=float("inf"),
        # On SIGTERM, jobs leave their rooms after this instead of draining until
        # the container is killed. Speech still playing at a restart is cut off.
        drain_timeout=1,
        port=voice_settings.health_port,
        **options,
    )


server = create_server(settings)


def prewarm(proc: JobProcess) -> None:
    proc.userdata["vad"] = silero.VAD.load()
    # Several seconds and about 0.8 GB per process; once, before its job.
    classifier = None if settings.language_id_disabled else LanguageClassifier(
        classifier_dir=settings.language_id_classifier_dir, model_dir=settings.language_id_model_dir)
    if classifier is not None:
        # The first inference is the slowest by far; on a busy host it alone
        # outran IDENTIFY_TIMEOUT, so the job's first utterance was taken as zh.
        classifier(np.zeros(SAMPLE_RATE, dtype=np.float32))
    proc.userdata["language_classifier"] = classifier


class AgentServiceRoutedLLM(llm.LLM):
    """A placeholder: ServiceVoiceAgent answers every turn through the Agent Service in llm_node."""

    @property
    def model(self) -> str:
        return "agent-service-routed"

    @property
    def provider(self) -> str:
        return "hakkagpt"

    def chat(self, **_kwargs):
        raise RuntimeError("ServiceVoiceAgent routes voice turns through llm_node.")


def build_tts(voice_settings: VoiceSettings):
    return ResumableTTS(xai.TTS(api_key=voice_settings.xai_api_key.get_secret_value(),
                                voice=voice_settings.xai_voice, language="auto", optimize_streaming_latency=3))


def build_hakka_tts(voice_settings: VoiceSettings, sample_rate: int) -> HakkaTTS:
    # Hakka audio is resampled to the rate the rest of the reply plays at.
    return HakkaTTS(url=voice_settings.gohakka_asr_url, token=voice_settings.gohakka_asr_token.get_secret_value(),
                    model_id=voice_settings.gohakka_hakka_tts_model, ref_id=voice_settings.gohakka_hakka_tts_ref_id,
                    sample_rate=sample_rate)


def build_stt(voice_settings: VoiceSettings, *, classify, dialect) -> GohakkaSTT:
    """Recognition; `dialect()` gives the session's dialect for each Hakka utterance."""
    return GohakkaSTT(url=voice_settings.gohakka_asr_url, token=voice_settings.gohakka_asr_token.get_secret_value(),
                      classify=classify, dialect=dialect, hakka_model_id=voice_settings.gohakka_hakka_asr_model,
                      hakka_threshold=voice_settings.language_id_hakka_threshold,
                      english_threshold=voice_settings.language_id_english_threshold,
                      reuse_last_language=voice_settings.reuse_last_language,
                      confidence_rules=kit.confidence_rules(voice_settings.confidence_drop))


def build_agent_session(voice_settings: VoiceSettings, vad, *, selection: VoiceLanguage, stt,
                        traces: VoiceTraces | None = None, raw_level: RawLevel | None = None) -> AgentSession:
    return AgentSession(
        stt=kit.selected_language_adapter(stt=stt, vad=vad, voice_language=selection, voice_traces=traces,
                                          raw_level=raw_level),
        # The STT never raises, and a LiveKit retry would replay an utterance
        # past its deadline; the adapter owns its own timeouts.
        conn_options=SessionConnectOptions(stt_conn_options=APIConnectOptions(max_retry=0, timeout=10.0)),
        tts=build_tts(voice_settings),
        turn_handling=TurnHandlingOptions(
            # An utterance ends when its recognition result arrives.
            turn_detection="stt",
            # ServiceVoiceAgent decides every interruption itself (the kit's barge-in rule);
            # LiveKit's own speech-duration rule would cut off a reply over a cough.
            interruption={"min_duration": float("inf"), "resume_false_interruption": False},
            # No reply is generated before the turn is committed: llm_node takes
            # the turn the Service accepted, once. (Given here: with turn_handling
            # set, LiveKit 1.6.4 ignores the old preemptive_generation argument.)
            preemptive_generation={"enabled": False},
        ),
        # LiveKit feeds recognition silence for the first 3 s the agent speaks
        # (its echo cancellation warm-up), and the recognition adapter detects
        # speech on that audio: 停 said as the first reply starts went unheard
        # (#34). Echo is the barge-in rule's to judge, like any speech over a reply.
        aec_warmup_duration=None,
        vad=vad,
    )


def room_options(raw_level: RawLevel) -> room_io.RoomOptions:
    """RoomIO's options; with raw level off, exactly the options before #46 (RoomIO's own audio input)."""
    if not raw_level.enabled:
        return room_io.RoomOptions(close_on_disconnect=False, text_input=False)
    return room_io.RoomOptions(close_on_disconnect=False, text_input=False, audio_input=raw_level.audio_input())


def room_lifecycle(voice_settings: VoiceSettings, *, ctx, session, bridge, agent, admit,
                   traces: VoiceTraces) -> VoiceRoomLifecycle:
    """The room's idle timeout and rejoin check. Ending the voice at sign-out (the kit's
    optional sign_out_rpc, Morari's) stays off in hakkaGPT (Spec #28)."""
    return VoiceRoomLifecycle(ctx=ctx, session=session, bridge=bridge, send_event=agent.send_event, admit=admit,
                              timeout=voice_settings.voice_idle_timeout_seconds, traces=traces)


server.setup_fnc = prewarm


@server.rtc_session(agent_name=AGENT_NAME)
async def entrypoint(ctx: JobContext):
    await ctx.connect()
    participant = await ctx.wait_for_participant()
    try:
        voice_pass = read_pass(ctx.room.name, participant.identity, participant.metadata)
    except PassRefused as refusal:
        logger.warning("voice_pass_refused", extra={"room": ctx.room.name, "reason": str(refusal)})
        await end_room(ctx, "voice_pass_refused")
        return
    log_fields = {"session_id": voice_pass.session_id, "user_id": voice_pass.user_id}
    # Every log line of this job, LiveKit's own included, joins to the session.
    ctx.log_context_fields = {**ctx.log_context_fields, **log_fields}
    bridge = VoiceBridge(url=settings.agent_service_url, token=settings.internal_service_token.get_secret_value(),
                         user_id=voice_pass.user_id, session_id=voice_pass.session_id)
    ctx.add_shutdown_callback(bridge.close)
    # Registered as soon as the agent is in the room, so the page's first set never finds no
    # method; only the pass's user may call it, and it only selects the next utterance's language.
    selection = kit.selection(voice_pass.voice_language)
    kit.register_language_rpc(ctx.room.local_participant, selection, caller_identity=voice_pass.user_id,
                              log_fields=log_fields)

    async def admitted(joined, *, first_join=False) -> bool:
        try:
            current = read_pass(ctx.room.name, joined.identity, joined.metadata)
        except PassRefused as refusal:
            reason = str(refusal)
        else:
            used_at = ctx.room.creation_time.isoformat() if first_join else None
            reason = await bridge.admission(current, used_at=used_at)
        if reason != "ok":
            logger.warning("voice_pass_refused", extra={**log_fields, "room": ctx.room.name, "reason": reason})
        return reason == "ok"

    try:
        admit = await admitted(participant, first_join=True)
    except Exception as error:
        # Fail closed: a pass that cannot be checked starts no conversation.
        logger.warning("voice_admission_check_failed", extra={**log_fields, "error": type(error).__name__})
        admit = False
    if not admit:
        await end_room(ctx, "voice_pass_refused")
        return
    logger.info("voice_pass_admitted", extra={**log_fields, "room": ctx.room.name,
                                              "voice_language": voice_pass.voice_language})
    stt = build_stt(settings, classify=ctx.proc.userdata["language_classifier"], dialect=bridge.session_dialect)
    # One trace log line per utterance; whatever is still open at shutdown is abandoned.
    traces = kit.traces(voice_pass.session_id)
    ctx.add_shutdown_callback(traces.close)
    # Off unless the deployment sets HAKKAGPT_VOICE_RAW_LEVEL (#46); off, every call on it is a no-op.
    # HAKKAGPT_VOICE_NOISE_THRESHOLD (#47) only acts on a microphone judged raw.
    raw_level = kit.raw_level(settings.raw_level, noise_threshold=settings.noise_threshold)
    session = build_agent_session(settings, ctx.proc.userdata["vad"], selection=selection, stt=stt, traces=traces,
                                  raw_level=raw_level)
    ctx.add_shutdown_callback(session.stt.wrapped_stt.aclose)
    hakka_tts = build_hakka_tts(settings, session.tts.sample_rate)
    ctx.add_shutdown_callback(hakka_tts.aclose)
    agent = ServiceVoiceAgent(bridge=bridge, ctx=ctx, llm=AgentServiceRoutedLLM(), hakka_tts=hakka_tts,
                              traces=traces)
    lifecycle = room_lifecycle(settings, ctx=ctx, session=session, bridge=bridge, agent=agent, admit=admitted,
                               traces=traces)
    # Rejoins are checked from here on, before the session starts, so none is missed.
    lifecycle.watch_rejoins()
    ctx.add_shutdown_callback(lifecycle.close)
    await session.start(agent=agent, room=ctx.room, room_options=room_options(raw_level))
    # The report RPC is registered before the announcement, so a page that reacts at once is heard.
    await raw_level.start(ctx.room.local_participant, caller_identity=voice_pass.user_id, log_fields=log_fields)
    lifecycle.start()


def main() -> None:
    missing = missing_settings(settings)
    if missing:
        raise SystemExit(f"Voice worker refuses to start: {', '.join(missing)} must be set.")
    require_language_models(settings)
    cli.run_app(server)


if __name__ == "__main__":
    main()
