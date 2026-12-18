"""Raw level (#46): too-quiet judged on the microphone's own level (voice-agent-kit 0.4 raw_level).

One deployment setting, HAKKAGPT_VOICE_RAW_LEVEL. Off (the default) the worker
is exactly as before: no announcement, no report RPC, RoomIO's own options.
On, it announces "auto gain control off" and takes the room user's report.
The kit's own tests cover the judgement itself; testui/e2e/raw-level.e2e.ts
measures it through this worker in a real room.
"""
import json
import logging

import pytest
from livekit import rtc
from livekit.agents import room_io
from livekit.plugins import silero

from gohakka_kit.voice.gohakka_stt import default_dialect
from voice_agent_kit.voice.raw_level import (ANNOUNCEMENT_ATTRIBUTE, RAW_MIN_LOUDEST_DBFS, RAW_TARGET_DBFS,
                                             REPORT_RPC, WorkerGainControl)

from hakka_voice import kit
from hakka_voice.agent import build_agent_session, build_stt, room_options
from hakka_voice.config import VoiceSettings


class Participant:
    """The agent's local participant: what the worker registers and announces."""

    def __init__(self):
        self.methods, self.attributes = {}, []

    def register_rpc_method(self, name, handler):
        self.methods[name] = handler

    async def set_attributes(self, attributes):
        self.attributes.append(attributes)


def invocation(caller, **request):
    return rtc.RpcInvocationData(request_id="r", caller_identity=caller, payload=json.dumps(request),
                                 response_timeout=5)


def test_raw_level_is_off_unless_the_deployment_sets_it(monkeypatch, test_settings):
    assert test_settings.raw_level is False
    monkeypatch.setenv("HAKKAGPT_VOICE_RAW_LEVEL", "true")
    assert VoiceSettings().raw_level is True


async def test_off_announces_nothing_registers_nothing_and_keeps_roomio_options_as_before():
    raw_level = kit.raw_level(False)
    # The exact options the worker started its session with before #46.
    assert room_options(raw_level) == room_io.RoomOptions(close_on_disconnect=False, text_input=False)
    participant = Participant()
    await raw_level.start(participant, caller_identity="u", log_fields={})
    assert participant.methods == {} and participant.attributes == []
    raw_level.report("TR_1", False)
    raw_level.heard_track_sid = "TR_1"
    assert raw_level.raw() is False


async def test_on_announces_auto_gain_control_off_and_takes_only_the_room_users_report(caplog):
    caplog.set_level(logging.INFO, logger="hakka-voice")
    raw_level = kit.raw_level(True)
    # The kit's measured thresholds (docs/integration-guide.md).
    assert (raw_level.min_loudest_dbfs, raw_level.target_dbfs) == (RAW_MIN_LOUDEST_DBFS, RAW_TARGET_DBFS) == (-50, -20)
    # RoomIO's own gain control gives way to the kit's, which skips only a raw microphone.
    audio_input = room_options(raw_level).audio_input
    assert audio_input.auto_gain_control is False and isinstance(audio_input.noise_cancellation, WorkerGainControl)

    participant = Participant()
    await raw_level.start(participant, caller_identity="u", log_fields={"session_id": "s"})
    assert participant.attributes == [{ANNOUNCEMENT_ATTRIBUTE: json.dumps({"version": 1, "auto_gain_control": False})}]
    report = participant.methods[REPORT_RPC]
    with pytest.raises(rtc.RpcError) as refused:
        await report(invocation("someone-else", version=1, track_sid="TR_1", auto_gain_control=False))
    assert refused.value.code == 2403
    with pytest.raises(rtc.RpcError) as malformed:
        await report(invocation("u", version=1, track_sid="TR_1", auto_gain_control="false"))
    assert malformed.value.code == 2400

    answer = await report(invocation("u", version=1, track_sid="TR_1", auto_gain_control=False))
    assert json.loads(answer) == {"version": 1, "track_sid": "TR_1", "raw_level": True}
    raw_level.heard_track_sid = "TR_1"
    assert raw_level.raw() is True
    # A report of auto gain control on keeps the microphone as before.
    answer = await report(invocation("u", version=1, track_sid="TR_1", auto_gain_control=True))
    assert json.loads(answer)["raw_level"] is False and raw_level.raw() is False

    lines = [record for record in caplog.records if record.getMessage() == "voice_microphone_reported"]
    assert [line.name for line in lines] == ["hakka-voice"] * 2 and lines[0].session_id == "s"


@pytest.mark.parametrize("enabled", [False, True])
async def test_the_recognition_adapter_gets_the_jobs_raw_level(test_settings, enabled):
    raw_level = kit.raw_level(enabled)
    recognizer = build_stt(test_settings, classify=None, dialect=default_dialect)
    session = build_agent_session(test_settings, silero.VAD.load(), selection=kit.selection("zh"), stt=recognizer,
                                  raw_level=raw_level)
    assert session.stt._raw_level is raw_level

