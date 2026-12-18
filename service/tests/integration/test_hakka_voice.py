"""Hakka voice turns in the Agent Service (#13, ADR-0017), on the real stack with a scripted gohakka Pro.

The assistant (scripted model: `回覆：<text>`) writes Mandarin; the Service cuts
the reply into units, translates each in the turn's dialect and sends, stores
and shows the Hakka. A unit whose text contains FAIL_MARK fails to translate
(503) and stays Mandarin, labelled. The voice worker's side is driven over
HTTP as voice/hakka_voice/voice_bridge.py sends it.
"""
import asyncio
import logging
from uuid import uuid4

import pytest

from .flows import eventually
from .scripted_gohakka import FAIL_MARK, hakka
from .sse import events
from .test_voice import SERVICE, Voice, voice_user  # noqa: F401 (fixture)

pytestmark = pytest.mark.integration

LABEL = "此段為華語"


async def speak_hakka(voice, words, *, dialect=None, hold=None, stack=None):
    """A Hakka utterance, recognised in `dialect`; with `hold`, the model call waits on it."""
    if hold is not None:
        stack.holds[words] = hold
    request_id = await voice.start()
    await voice.event(request_id, "end")
    extra = {"dialect": dialect} if dialect is not None else {}
    await voice.event(request_id, "final", text=words, language="hak", language_source="auto", **extra)
    return request_id


async def follow(voice, request_id):
    """The request's live stream from its start (its replay), parsed, until `final`."""
    response = await voice.service.post(
        f"/internal/text/sessions/{voice.session_id}/requests/{request_id}/stream", json={"user_id": voice.user_id})
    assert response.status_code == 200, response.text
    return events(response.text)


async def history(client, session_id):
    response = await client.get(f"/api/v2/assistant/sessions/{session_id}/messages")
    assert response.status_code == 200, response.text
    return response.json()["items"]


async def test_a_failed_unit_is_mandarin_and_labelled_alike_in_stream_status_and_history(voice_user, stack):
    client, voice = voice_user
    words = f"第一句。{FAIL_MARK}的第二句。第三句"
    hold = asyncio.Event()
    request_id = await speak_hakka(voice, words, dialect="hailu", hold=hold, stack=stack)
    # Follow while the reply is still being written: every unit comes over the live stream.
    stream = asyncio.create_task(follow(voice, request_id))
    await eventually(lambda: _async(any(entry["request_id"] == request_id for entry in stack.model_log)))
    hold.set()
    frames = await stream
    outcome = await voice.outcome(request_id)

    units = [
        {"index": 0, "language": "hak", "dialect": "hailu", "text": hakka("hailu", "回覆：第一句。")},
        {"index": 1, "language": "zh", "dialect": "hailu", "text": f"{FAIL_MARK}的第二句。", "label": LABEL},
        {"index": 2, "language": "hak", "dialect": "hailu", "text": hakka("hailu", "第三句")},
    ]
    reply = "".join(unit["text"] for unit in units)
    # Stream: one TEXT_BLOCK_DELTA per unit with its marker, a notice after the first Mandarin unit.
    native = [data["event"] for name, data in frames if name == "event"]
    deltas = [event for event in native if event["type"] == "TEXT_BLOCK_DELTA"]
    assert [{**event["unit"], "text": event["delta"]} for event in deltas] == units
    notices = [event for event in native if event["type"] == "REPLY_NOTICE"]
    assert [event["kind"] for event in notices] == ["translation_unavailable"]
    assert native.index(notices[0]) == native.index(deltas[1]) + 1
    # Status (what the worker speaks when it did not follow the stream): the same units.
    assert (outcome["status"], outcome["reply"], outcome["tts_eligible"]) == ("completed", reply, True)
    assert outcome["units"] == [{**unit, "label": unit.get("label")} for unit in units]
    # History: the Hakka shown, with the same units listed; the user's words stay as spoken.
    items = await history(client, voice.session_id)
    assert [block["text"] for block in items[-1]["content"] if block.get("type") == "text"] == [reply]
    assert items[-1]["units"] == units
    assert items[-2]["content"][0]["text"] == words
    # Each unit was translated once, in the turn's dialect, by the engine its length calls for.
    sent = [request for request in stack.gohakka.requests if request["targetCode"] == "hak"]
    assert [(request["text"], request["dialectCode"], request["engine"]) for request in sent] == [
        ("回覆：第一句。", "hailu", "dict"), (f"{FAIL_MARK}的第二句。", "hailu", "dict"), ("第三句", "hailu", "dict")]
    # The model was told it answers a Hakka voice turn in Mandarin, in the turn's dialect.
    call = next(entry for entry in stack.model_log if entry["request_id"] == request_id)
    assert "請用繁體華語回答，系統會逐段翻成客語" in call["system"]
    assert "客語腔調：海陸（hailu）" in call["system"]


async def _async(value):
    return value


async def test_the_turn_dialect_is_the_one_recognised_not_a_later_session_change(voice_user, stack):
    client, voice = voice_user
    assert (await voice.session())["dialect"] == "sixian"
    request_id = await speak_hakka(voice, "你好。", dialect="sixian")
    # Changed after the speech was recognised: this turn stays sixian, the next utterance is hailu.
    assert (await client.patch(f"/api/v2/assistant/sessions/{voice.session_id}",
                               json={"dialect": "hailu"})).status_code == 200
    outcome = await voice.outcome(request_id)
    assert {unit["dialect"] for unit in outcome["units"]} == {"sixian"}
    assert (await voice.session())["dialect"] == "hailu"


async def test_a_hakka_final_without_a_dialect_takes_the_sessions_and_other_languages_are_untranslated(
        voice_user, stack):
    client, voice = voice_user
    hakka_turn = await voice.outcome(await speak_hakka(voice, "早安。"))
    assert hakka_turn["reply"] == hakka("sixian", "回覆：早安。")  # unset: sixian
    assert hakka_turn["units"][0]["dialect"] == "sixian"
    assert (await client.patch(f"/api/v2/assistant/sessions/{voice.session_id}",
                               json={"dialect": "hailu"})).status_code == 200
    hailu_turn = await voice.outcome(await speak_hakka(voice, "晏安。"))
    assert hailu_turn["reply"] == hakka("hailu", "回覆：晏安。")
    mandarin = await voice.outcome(await voice.utter("早安。"))
    assert (mandarin["reply"], mandarin["units"]) == ("回覆：早安。", None)
    assert [request["text"] for request in stack.gohakka.requests] == ["回覆：早安。", "回覆：晏安。"]


async def test_failures_in_a_row_are_logged_and_degrade_health_until_a_unit_translates(voice_user, stack, caplog):
    client, voice = voice_user
    service = voice.service
    assert (await service.get("/health")).json() == {"status": "ok"}
    with caplog.at_level(logging.INFO):
        await voice.outcome(await speak_hakka(voice, f"{FAIL_MARK}一。{FAIL_MARK}二。{FAIL_MARK}三。"))
        assert (await service.get("/health")).json() == {"status": "degraded", "translation": "failing"}
        assert [record.levelname for record in caplog.records
                if record.message == "hakka_reply_translation_failing"] == ["ERROR"]
        # The gateway's public health shows it too.
        assert (await client.get("/health")).json()["status"] == "degraded"
        recovered = await voice.outcome(await speak_hakka(voice, "好了。"))
        assert recovered["units"][0]["language"] == "hak"
        assert (await service.get("/health")).json() == {"status": "ok"}
    assert not any(FAIL_MARK in record.getMessage() for record in caplog.records)


async def test_two_sessions_in_different_dialects_translate_each_in_its_own(running, api_key, stack):
    from .flows import new_session
    voices = []
    clients = []
    for dialect in ("sixian", "hailu"):
        user_id = f"voice-{uuid4().hex[:8]}"
        client = running.client(api_key[1], user_id)
        clients.append(client)
        session_id = await new_session(client)
        await client.patch(f"/api/v2/assistant/sessions/{session_id}", json={"dialect": dialect})
        voices.append((dialect, Voice(running.service_client(SERVICE), user_id, session_id)))
    try:
        # Each utterance is recognised in its session's dialect, as the worker reads it at speech.
        dialects = [(await voice.session())["dialect"] for _, voice in voices]
        assert dialects == ["sixian", "hailu"]
        requests = await asyncio.gather(*(speak_hakka(voice, f"{dialect}的話。", dialect=dialect)
                                          for dialect, (_, voice) in zip(dialects, voices)))
        outcomes = await asyncio.gather(*(voice.outcome(request) for (_, voice), request in zip(voices, requests)))
        assert [outcome["reply"] for outcome in outcomes] == [hakka("sixian", "回覆：sixian的話。"),
                                                              hakka("hailu", "回覆：hailu的話。")]
    finally:
        for client in clients:
            await client.aclose()
        for _, voice in voices:
            await voice.service.aclose()
