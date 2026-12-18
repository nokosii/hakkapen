"""Scripted recognition drives the real voice agent against the real Agent Service over HTTP (#12).

Only voice activity, recognition and speech output are scripted (as in the
unit tests); the bridge, the Agent Service process (scripted model: replies
`回覆：<text>`), PostgreSQL, Redis and the gateway are real. This is Morari's
`voice_worker_probe` seam.
"""
import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest
from livekit.agents.vad import VADEventType

import hakka_voice.agent as module
from hakka_voice.agent import AgentServiceRoutedLLM, build_agent_session
from hakka_voice.config import VoiceSettings
from voice_agent_kit.voice.resumable_tts import ResumableTTS
from hakka_voice.service_voice_agent import ServiceVoiceAgent
from hakka_voice.voice_bridge import VoiceBridge
from hakka_voice.kit import selection as VoiceLanguage

from ..unit.test_voice_session import Microphone, Room, ScriptedSTT, ScriptedVAD, SentenceTTS, Speaker, until
from .conftest import SERVICE_TOKEN

pytestmark = pytest.mark.integration


@pytest.fixture
async def call(stack, user, monkeypatch):
    """A voice call on a fresh session: the production session and agent, scripted ears and mouth."""
    _, key, user_id = user
    async with stack.client(key, user_id) as client:
        session_id = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
    vad, speaker, room, recognizer = ScriptedVAD(), Speaker(), Room(), ScriptedSTT()
    selection = VoiceLanguage("zh")
    monkeypatch.setattr(module, "build_tts", lambda settings: ResumableTTS(SentenceTTS()))
    bridge = VoiceBridge(url=stack.service_url, token=SERVICE_TOKEN, user_id=user_id, session_id=session_id)
    settings = VoiceSettings(HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN, XAI_API_KEY="unused",
                             GOHAKKA_ASR_URL="http://127.0.0.1:9", GOHAKKA_ASR_TOKEN="unused")
    session = build_agent_session(settings, vad, selection=selection, stt=recognizer)
    session.input.audio, session.output.audio = Microphone(), speaker
    agent = ServiceVoiceAgent(bridge=bridge, llm=AgentServiceRoutedLLM(),
                              ctx=SimpleNamespace(room=SimpleNamespace(local_participant=room)))
    await session.start(agent=agent)

    async def say(text):
        recognizer.texts.append(text)
        event = vad.utterance()
        await asyncio.sleep(0.3)
        for stream in vad.streams:
            stream.events.put_nowait(event(VADEventType.END_OF_SPEECH, silence_duration=0.5))

    def events():
        return [event for _topic, event in room.sent]

    try:
        yield SimpleNamespace(say=say, events=events, speaker=speaker, selection=selection, session_id=session_id,
                              user_id=user_id, key=key, stack=stack, session=session)
    finally:
        await session.aclose()
        await bridge.close()


def finished(call, count):
    return [event for event in call.events() if event["type"] == "reply_finished"][:count]


async def history(call):
    async with call.stack.client(call.key, call.user_id) as client:
        response = await client.get(f"/api/v2/assistant/sessions/{call.session_id}/messages")
    assert response.status_code == 200
    return [block["text"] for item in response.json()["items"] for block in item.get("content", [])
            if isinstance(block, dict) and block.get("type") == "text"]


async def test_mandarin_and_english_turns_are_answered_spoken_and_stored_with_text(call):
    async with call.stack.client(call.key, call.user_id) as client:
        typed = await client.post("/api/v2/assistant/text/stream", json={
            "request_id": str(uuid4()), "session_id": call.session_id, "text": "打字"})
        assert typed.status_code == 200
    await call.say("今天天氣如何")
    await until(lambda: len(finished(call, 1)) == 1, timeout=30)
    call.selection.set("en", 1)
    await until(lambda: call.speaker.finished, timeout=30)
    # The next question comes after the reply, not over it (barge-in is the next test's subject).
    await until(lambda: call.session.agent_state == "listening", timeout=30)
    await call.say("And tomorrow")
    await until(lambda: len(finished(call, 2)) == 2, timeout=30)

    events = call.events()
    first = [event for event in events if event.get("request_id") == finished(call, 1)[0]["request_id"]]
    assert [event["type"] for event in first] == [
        "start_of_speech", "end_of_speech", "final_transcript", "reply_finished"]
    finals = [event for event in events if event["type"] == "final_transcript"]
    assert [(event["text"], event["language"]) for event in finals] == [("今天天氣如何", "zh"), ("And tomorrow", "en")]
    replies = finished(call, 2)
    assert [(reply["status"], reply["reply"], reply["tts_eligible"]) for reply in replies] == [
        ("completed", "回覆：今天天氣如何", True), ("completed", "回覆：And tomorrow", True)]
    # Both replies were spoken whole.
    try:
        await until(lambda: len(call.speaker.finished) == 2, timeout=30)
    except TimeoutError:
        raise AssertionError(f"played {call.speaker.finished}, state {call.session.agent_state}, "
                             f"events {[event['type'] for event in call.events()]}") from None
    assert [interrupted for _seconds, interrupted in call.speaker.finished] == [False, False]
    # Voice turns sit in the same session history as the typed one.
    assert await history(call) == ["打字", "回覆：打字", "今天天氣如何", "回覆：今天天氣如何",
                                   "And tomorrow", "回覆：And tomorrow"]


async def test_a_real_question_over_a_reply_interrupts_it_and_is_answered(call):
    # A long reply (the scripted model repeats the question), so it is still playing.
    long_question = "請詳細說明" + "客家文化的歷史與發展，" * 6
    await call.say(long_question)
    await until(lambda: call.speaker.played > 0.5, timeout=30)
    await call.say("停")
    await until(lambda: len(call.speaker.finished) == 2, timeout=30)
    (_, first_interrupted), (_, second_interrupted) = call.speaker.finished
    assert first_interrupted is True and second_interrupted is False
    assert [event["text"] for event in call.events() if event["type"] == "final_transcript"] == [long_question, "停"]
    await until(lambda: len(finished(call, 2)) == 2, timeout=30)
    assert finished(call, 2)[1]["reply"] == "回覆：停"
