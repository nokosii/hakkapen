"""Hakka voice turns through the real voice agent, bridge, Agent Service process and gateway (#13).

The worker's own recognition (GohakkaSTT) and Hakka synthesis (HakkaTTS) run
for real against a scripted gohakka-infra (an httpx mock that records the
model and dialect of each call); voice activity and the Mandarin voice are
scripted as in test_voice_turns.py. The Agent Service process translates with
a scripted gohakka Pro (`客<dialect>：<text>`; text containing 譯不了 fails).
So these tests show the session's dialect reaching recognition, translation
and synthesis alike, per session, across a reconnect and after a change made
in text, and a failed unit Mandarin and labelled in speech, captions and history.
"""
import asyncio
import base64
import io
import urllib.parse
import wave
from types import SimpleNamespace

import httpx
import pytest
from livekit.agents.vad import VADEventType

import hakka_voice.agent as module
from hakka_voice.agent import AgentServiceRoutedLLM, build_agent_session
from hakka_voice.config import VoiceSettings
from gohakka_kit.voice.gohakka_stt import GohakkaSTT
from gohakka_kit.voice.hakka_tts import HakkaTTS
from voice_agent_kit.voice.resumable_tts import ResumableTTS
from hakka_voice.service_voice_agent import ServiceVoiceAgent
from hakka_voice.voice_bridge import VoiceBridge
from hakka_voice.kit import selection as VoiceLanguage

from ..unit.test_voice_hakka import MandarinVoice
from ..unit.test_voice_session import Microphone, Room, ScriptedVAD, Speaker, until
from .conftest import SERVICE_TOKEN

pytestmark = pytest.mark.integration

LABEL = "此段為華語"
FAIL = "譯不了"


def wav(seconds=0.2, rate=24000):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\1\0" * int(rate * seconds))
    return base64.b64encode(buffer.getvalue()).decode()


class GohakkaInfra:
    """Scripted gohakka-infra: recognition answers the next scripted text; synthesis a short WAV."""

    def __init__(self):
        self.texts, self.recognitions, self.syntheses = [], [], []

    def __call__(self, request):
        if request.url.path == "/v1/asr/sync":
            body = request.content.decode("latin-1")
            fields = {name: body.split(f'name="{name}"\r\n\r\n', 1)[1].split("\r\n", 1)[0]
                      for name in ("model_id", "dialect_id")}
            self.recognitions.append((fields["model_id"], fields["dialect_id"]))
            return httpx.Response(200, json={"text": self.texts.pop(0)})
        fields = dict(urllib.parse.parse_qsl(request.content.decode()))
        self.syntheses.append((fields["gen_text"], fields["dialect_id"], fields["model_id"]))
        return httpx.Response(200, json={"audio_base64": wav()})


@pytest.fixture
def calls(stack, user, monkeypatch):
    """Open voice calls on sessions of one user, each with the production STT and Hakka TTS; tests close them."""
    _, key, user_id = user

    async def open_call(session_id, gohakka):
        vad, speaker, room, mandarin = ScriptedVAD(), Speaker(), Room(), MandarinVoice()
        monkeypatch.setattr(module, "build_tts", lambda settings: ResumableTTS(mandarin))
        bridge = VoiceBridge(url=stack.service_url, token=SERVICE_TOKEN, user_id=user_id, session_id=session_id)
        settings = VoiceSettings(HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN, XAI_API_KEY="unused",
                                 GOHAKKA_ASR_URL="http://gohakka.invalid", GOHAKKA_ASR_TOKEN="unused",
                                 language_id_disabled=True)
        transport = httpx.MockTransport(gohakka)
        recognizer = GohakkaSTT(url=settings.gohakka_asr_url, token="unused", dialect=bridge.session_dialect,
                                transport=transport)
        session = build_agent_session(settings, vad, selection=VoiceLanguage("hak"), stt=recognizer)
        session.input.audio, session.output.audio = Microphone(), speaker
        hakka_tts = HakkaTTS(url=settings.gohakka_asr_url, token="unused", sample_rate=session.tts.sample_rate,
                             transport=transport)
        agent = ServiceVoiceAgent(bridge=bridge, llm=AgentServiceRoutedLLM(), hakka_tts=hakka_tts,
                                  ctx=SimpleNamespace(room=SimpleNamespace(local_participant=room)))
        await session.start(agent=agent)

        async def say(text):
            gohakka.texts.append(text)
            event = vad.utterance()
            await asyncio.sleep(0.3)
            for stream in vad.streams:
                stream.events.put_nowait(event(VADEventType.END_OF_SPEECH, silence_duration=0.5))

        async def close():
            await session.aclose()
            await bridge.close()
            await hakka_tts.aclose()

        call = SimpleNamespace(say=say, speaker=speaker, mandarin=mandarin, session=session, close=close,
                               events=lambda: [event for _topic, event in room.sent])
        return call

    async def new_session(dialect=None):
        async with stack.client(key, user_id) as client:
            body = {"dialect": dialect} if dialect else None
            return (await client.post("/api/v2/assistant/sessions", json=body)).json()["session_id"]

    async def patch(session_id, dialect):
        async with stack.client(key, user_id) as client:
            response = await client.patch(f"/api/v2/assistant/sessions/{session_id}", json={"dialect": dialect})
        assert response.status_code == 200, response.text

    async def history(session_id):
        async with stack.client(key, user_id) as client:
            response = await client.get(f"/api/v2/assistant/sessions/{session_id}/messages")
        assert response.status_code == 200
        return response.json()["items"]

    return SimpleNamespace(open=open_call, new_session=new_session, patch=patch, history=history)


async def finished(call, count=1, timeout=30):
    await until(lambda: len([e for e in call.events() if e["type"] == "reply_finished"]) >= count, timeout=timeout)
    return [e for e in call.events() if e["type"] == "reply_finished"]


async def test_one_hakka_turn_uses_the_sessions_dialect_for_recognition_translation_and_speech(calls):
    for dialect in ("sixian", "hailu"):
        gohakka = GohakkaInfra()
        session_id = await calls.new_session(None if dialect == "sixian" else dialect)
        call = await calls.open(session_id, gohakka)
        try:
            await call.say("今晡日天時仰般")
            reply, = await finished(call)
            await until(lambda: call.speaker.finished, timeout=30)
            spoken = f"客{dialect}：回覆：今晡日天時仰般"
            assert gohakka.recognitions == [("whisper-large-v2-taiwanese-hakka-v1", dialect)]
            assert (reply["status"], reply["reply"]) == ("completed", spoken)
            assert [(unit["language"], unit["dialect"]) for unit in reply["units"]] == [("hak", dialect)]
            assert gohakka.syntheses == [(spoken, dialect, "omnivoice-hakka-community-1")]
            assert call.mandarin.texts == []
            final = next(e for e in call.events() if e["type"] == "final_transcript")
            assert (final["text"], final["language"]) == ("今晡日天時仰般", "hak")
        finally:
            await call.close()


async def test_two_sessions_in_different_dialects_talk_at_once_and_keep_them_across_a_reconnect(calls):
    sixian, hailu = await calls.new_session(), await calls.new_session("hailu")
    first, second = GohakkaInfra(), GohakkaInfra()
    a, b = await calls.open(sixian, first), await calls.open(hailu, second)
    try:
        await asyncio.gather(a.say("早安"), b.say("早晨"))
        (reply_a,), (reply_b,) = await asyncio.gather(finished(a), finished(b))
        assert (reply_a["reply"], reply_b["reply"]) == ("客sixian：回覆：早安", "客hailu：回覆：早晨")
        assert (first.recognitions[0][1], second.recognitions[0][1]) == ("sixian", "hailu")
        await until(lambda: first.syntheses and second.syntheses, timeout=30)
        assert (first.syntheses[0][1], second.syntheses[0][1]) == ("sixian", "hailu")
    finally:
        await b.close()
    # The hailu session's call is reconnected: a new job, the same session, still hailu.
    again = GohakkaInfra()
    b = await calls.open(hailu, again)
    try:
        await b.say("轉來了")
        reply, = await finished(b)
        assert reply["reply"] == "客hailu：回覆：轉來了" and again.recognitions[0][1] == "hailu"
    finally:
        await a.close()
        await b.close()


async def test_a_dialect_changed_in_text_applies_from_the_next_utterance(calls):
    session_id = await calls.new_session()
    gohakka = GohakkaInfra()
    call = await calls.open(session_id, gohakka)
    try:
        await call.say("頭一句")
        await finished(call)
        await until(lambda: call.session.agent_state == "listening", timeout=30)
        await calls.patch(session_id, "hailu")
        await call.say("第二句")
        replies = await finished(call, 2)
        assert [reply["reply"] for reply in replies] == ["客sixian：回覆：頭一句", "客hailu：回覆：第二句"]
        assert [dialect for _model, dialect in gohakka.recognitions] == ["sixian", "hailu"]
        await until(lambda: len(gohakka.syntheses) == 2, timeout=30)
        assert [dialect for _text, dialect, _model in gohakka.syntheses] == ["sixian", "hailu"]
    finally:
        await call.close()


async def test_a_failed_unit_is_spoken_captioned_and_stored_in_mandarin_with_its_label(calls):
    session_id = await calls.new_session("hailu")
    gohakka = GohakkaInfra()
    call = await calls.open(session_id, gohakka)
    try:
        await call.say(f"第一句。{FAIL}的第二句。第三句")
        reply, = await finished(call)
        await until(lambda: call.speaker.finished, timeout=30)
        units = [("hak", "客hailu：回覆：第一句。", None), ("zh", f"{FAIL}的第二句。", LABEL),
                 ("hak", "客hailu：第三句", None)]
        # Spoken: Hakka units by Hakka synthesis, the failed one by the Mandarin voice, in order.
        assert [text for text, _dialect, _model in gohakka.syntheses] == [units[0][1], units[2][1]]
        assert "".join(call.mandarin.texts) == units[1][1]
        # Captions on the room's data topic.
        captions = [e for e in call.events() if e["type"] == "reply_unit"]
        assert [(e["language"], e["text"], e.get("label")) for e in captions] == units
        # The outcome and the history say the same.
        assert [(u["language"], u["text"], u["label"]) for u in reply["units"]] == units
        last = (await calls.history(session_id))[-1]
        assert [(u["language"], u["text"], u.get("label")) for u in last["units"]] == units
        assert last["content"][-1]["text"] == "".join(text for _language, text, _label in units)
    finally:
        await call.close()
