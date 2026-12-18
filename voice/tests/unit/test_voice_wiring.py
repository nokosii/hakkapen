"""hakkaGPT's choices for the shared voice parts (kit.py, agent.py): names and contracts the browser
and the log pipeline rely on stay as before the kits (#30)."""
import asyncio
import json
import logging
from types import SimpleNamespace

import pytest
from livekit import rtc

from hakka_voice import kit
from hakka_voice.agent import room_lifecycle
from hakka_voice.service_voice_agent import EVENTS_TOPIC
from hakka_voice.voice_bridge import VoiceBridge


def test_the_language_rpc_keeps_its_hakkagpt_name_and_the_pass_languages():
    methods = {}
    participant = SimpleNamespace(register_rpc_method=lambda name, handler: methods.__setitem__(name, handler))
    kit.register_language_rpc(participant, kit.selection("hak"), caller_identity="u", log_fields={})
    assert list(methods) == ["hakkagpt.voice.set_language"] == [kit.SET_LANGUAGE_RPC]
    assert [kit.selection(language).language for language in ("zh", "hak", "en", "auto", "fr", None)] == [
        "zh", "hak", "en", "auto", "zh", "zh"]
    assert (kit.INVALID_SELECTION, kit.FORBIDDEN_CALLER) == (2400, 2403)


async def test_the_language_rpc_answers_as_before(caplog):
    caplog.set_level(logging.INFO, logger="hakka-voice")
    methods = {}
    participant = SimpleNamespace(register_rpc_method=lambda name, handler: methods.__setitem__(name, handler))
    selection = kit.selection("zh")
    kit.register_language_rpc(participant, selection, caller_identity="u", log_fields={"session_id": "s"})
    answer = await methods[kit.SET_LANGUAGE_RPC](rtc.RpcInvocationData(
        request_id="r", caller_identity="u", payload=json.dumps({"language": "en", "seq": 1}), response_timeout=5))
    assert json.loads(answer) == {"language": "en", "seq": 1, "applied": True}
    # The kit's lines go to the logger name the deployment's log pipeline knows.
    [line] = [record for record in caplog.records if record.getMessage() == "voice_language_selection"]
    assert line.name == "hakka-voice" and line.session_id == "s"


@pytest.mark.parametrize(("heard", "reason"), [("停", None), ("等", None), ("嗯嗯", "filler"), ("好", "too_short")])
def test_barge_in_uses_the_mandarin_and_hakka_words(heard, reason):
    assert kit.false_barge_in(heard, "好的，現在是下午三點。") == reason


def test_hakkagpt_writes_traces_only_as_log_lines():
    traces = kit.traces("s")
    assert type(traces._writer).__name__ == "LogTraceWriter" and traces.session_id == "s"


class Emitter:
    def __init__(self):
        self.handlers = {}

    def on(self, name, handler):
        self.handlers.setdefault(name, []).append(handler)

    def off(self, name, handler):
        self.handlers[name].remove(handler)

    def emit(self, name, *args):
        for handler in list(self.handlers.get(name, ())):
            handler(*args)


class Context:
    def __init__(self):
        self.room = Emitter()
        self.room.name, self.room.remote_participants = "hakka-u-room", {}
        self.methods = {}
        self.room.local_participant = SimpleNamespace(
            register_rpc_method=lambda name, handler: self.methods.__setitem__(name, handler))
        self.sent, self.deleted, self.shutdowns = [], [], []

        async def delete_room(request):
            self.deleted.append(request.room)
        self.api = SimpleNamespace(room=SimpleNamespace(delete_room=delete_room))

    def shutdown(self, reason=""):
        self.shutdowns.append(reason)


def lifecycle(ctx, admit, test_settings):
    session = Emitter()
    session.agent_state, session.interrupt = "listening", lambda force=False: None
    bridge = VoiceBridge(url="http://service.invalid", token="t", user_id="u", session_id="s")

    async def send_event(payload):
        ctx.sent.append((EVENTS_TOPIC, payload))
    return room_lifecycle(test_settings.model_copy(update={"voice_idle_timeout_seconds": 0.2}), ctx=ctx,
                          session=session, bridge=bridge, agent=SimpleNamespace(send_event=send_event), admit=admit,
                          traces=kit.traces("s"))


async def admitted(_participant):
    return True


async def test_sign_out_ending_the_voice_is_off_in_hakkagpt(test_settings):
    ctx = Context()
    room = lifecycle(ctx, admitted, test_settings)
    room.start()
    assert room.sign_out_rpc is None and ctx.methods == {}
    await room.close()


async def test_an_idle_room_sends_its_timeout_event_on_the_hakkagpt_topic_then_is_deleted(test_settings):
    ctx = Context()
    room = lifecycle(ctx, admitted, test_settings)
    room.start()
    await asyncio.sleep(0.5)
    assert ctx.sent == [(EVENTS_TOPIC, {"type": "voice_idle_timeout", "session_id": "s", "idle_seconds": 0.2})]
    assert ctx.deleted == ["hakka-u-room"] and ctx.shutdowns == ["voice_idle_timeout"]
    await room.close()


async def test_the_bridge_holds_a_rejoined_users_utterances_until_the_pass_is_checked(test_settings):
    ctx = Context()

    async def refused(_participant):
        return False
    room = lifecycle(ctx, refused, test_settings)
    room.start()
    ctx.room.emit("participant_connected", SimpleNamespace(identity="u"))
    assert not room.bridge._admitted.is_set()
    await asyncio.sleep(0.05)
    assert ctx.deleted == ["hakka-u-room"] and ctx.shutdowns == ["voice_pass_refused"]
    await room.close()


def test_two_rejoins_under_check_both_have_to_pass():
    bridge = VoiceBridge(url="http://service.invalid", token="t", user_id="u", session_id="s")
    bridge.hold()
    bridge.hold()
    bridge.release()
    assert not bridge._admitted.is_set()
    bridge.release()
    assert bridge._admitted.is_set()
