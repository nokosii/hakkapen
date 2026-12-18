"""Verbatim marks `⟦…⟧` (Morari-work#336, #31) on the real stack with the scripted model and gohakka Pro.

The scripted model answers `回覆：<what the user said>`, so a marked utterance
gives a fixed marked reply without depending on a model. In a Hakka voice turn
the marked text is shown and spoken as written and never sent to translation;
in every turn the marks never reach any output: the live stream, its replay to
a late follower, the request's status and history. The stored message keeps
them, so the assistant's context stays what it wrote.
"""
import asyncio
import json

import pytest
from sqlalchemy import text

from .flows import STREAM, new_session, reached, status
from .scripted_gohakka import hakka
from .sse import events
from .test_voice import voice_user  # noqa: F401 (fixture)

pytestmark = pytest.mark.integration

MARKS = ("⟦", "⟧")


def strip(value: str) -> str:
    # The test's own oracle, deliberately not gohakka-kit's strip_marks.
    return value.replace("⟦", "").replace("⟧", "")


async def follow(voice, request_id):
    response = await voice.service.post(
        f"/internal/text/sessions/{voice.session_id}/requests/{request_id}/stream", json={"user_id": voice.user_id})
    assert response.status_code == 200, response.text
    return events(response.text)


async def history(client, session_id):
    response = await client.get(f"/api/v2/assistant/sessions/{session_id}/messages")
    assert response.status_code == 200, response.text
    return response.json()["items"]


def stored_texts(sync_engine, session_id):
    """The assistant messages as AgentScope stored them (the assistant's own context)."""
    with sync_engine.connect() as db:
        rows = db.execute(text("SELECT payload FROM messages WHERE session_id=:id ORDER BY created_at, msg_id"),
                          {"id": session_id}).scalars().all()
    texts = []
    for payload in rows:
        payload = payload if isinstance(payload, dict) else json.loads(payload)
        if payload.get("role") == "assistant":
            texts += [block["text"] for block in payload["content"] if block.get("type") == "text"]
    return texts


def deltas(frames):
    return [data["event"] for name, data in frames
            if name == "event" and data["event"]["type"] == "TEXT_BLOCK_DELTA"]


def no_marks(*outputs):
    dumped = json.dumps(outputs, ensure_ascii=False)
    assert not any(mark in dumped for mark in MARKS), dumped


async def voice_turn(voice, stack, words, language, gate):
    """Speak `words`; return (live frames, late follower's frames) of the turn.

    The live follower starts before the model streams; the late one starts
    while the model waits after its first piece, so its stream begins with
    the replay of what was already published.
    """
    request_id = await voice.start()
    await voice.event(request_id, "end")
    extra = {"language_source": "auto"} if language == "hak" else {"language_source": "manual"}
    await voice.event(request_id, "final", text=words, language=language, **extra)
    live = asyncio.create_task(follow(voice, request_id))
    await reached(stack, gate)
    late = asyncio.create_task(follow(voice, request_id))
    await asyncio.sleep(0.3)
    stack.gates.release[gate].set()
    return request_id, await live, await late


async def test_a_hakka_voice_turn_keeps_marked_text_verbatim_and_never_shows_marks(
        voice_user, stack, sync_engine):  # noqa: F811
    client, voice = voice_user
    words = "[wait:hak336]客語的⟦做得無⟧要這樣講。我會⟦記得。好嗎？⟧就好"
    reply = "回覆：" + words
    request_id, live, late = await voice_turn(voice, stack, words, "hak", "hak336")
    outcome = await voice.outcome(request_id)
    public = await status(client, voice.session_id, request_id)
    items = await history(client, voice.session_id)

    d = "sixian"
    shown = [hakka(d, "回覆：[wait:hak336]客語的") + "做得無" + hakka(d, "要這樣講。"),
             hakka(d, "我會") + "記得。好嗎？",
             hakka(d, "就好")]
    # Only the unmarked text reached gohakka Pro; the marked text never did.
    sent = sorted(r["text"] for r in stack.gohakka.requests if r["targetCode"] == "hak")
    assert sent == sorted(["回覆：[wait:hak336]客語的", "要這樣講。", "我會", "就好"])
    # Live stream and the late follower's replay: one delta per unit, marked text as written.
    for frames in (live, late):
        assert [e["delta"] for e in deltas(frames)] == shown
        assert all(e["unit"]["language"] == "hak" for e in deltas(frames))
    # Request status (internal, what the worker speaks, and public) and history.
    assert outcome["reply"] == "".join(shown) and [u["text"] for u in outcome["units"]] == shown
    assert public["reply"] == "".join(shown)
    assert [b["text"] for b in items[-1]["content"] if b.get("type") == "text"] == ["".join(shown)]
    no_marks(live, late, outcome, public, items[-1])
    # The stored message keeps the marks: the assistant's context is what it wrote.
    assert stored_texts(sync_engine, voice.session_id)[-1] == reply


@pytest.mark.parametrize("language", ["zh", "en"])
async def test_a_mandarin_or_english_voice_turn_never_shows_marks(voice_user, stack, sync_engine,  # noqa: F811
                                                                  language):
    client, voice = voice_user
    gate = f"{language}336"
    words = f"[wait:{gate}]It is ⟦做得⟧. 就是⟦做得⟧。"
    reply = "回覆：" + words
    before = len(stack.gohakka.requests)
    request_id, live, late = await voice_turn(voice, stack, words, language, gate)
    outcome = await voice.outcome(request_id)
    public = await status(client, voice.session_id, request_id)
    items = await history(client, voice.session_id)

    for frames in (live, late):
        assert "".join(e["delta"] for e in deltas(frames)) == strip(reply)
        assert all("unit" not in e for e in deltas(frames))
    assert (outcome["reply"], outcome["units"]) == (strip(reply), None)
    assert public["reply"] == strip(reply)
    assert [b["text"] for b in items[-1]["content"] if b.get("type") == "text"] == [strip(reply)]
    no_marks(live, late, outcome, public, items[-1])
    assert len(stack.gohakka.requests) == before  # not a Hakka turn: nothing is translated
    assert stored_texts(sync_engine, voice.session_id)[-1] == reply


async def test_a_typed_turn_never_shows_marks(voice_user, stack, sync_engine):  # noqa: F811
    client, voice = voice_user
    session_id = await new_session(client)
    words = "客語講⟦做得⟧就好。"
    response = await client.post(STREAM, json={"request_id": "00000000-0000-4000-8000-000000000336",
                                               "session_id": session_id, "text": words})
    assert response.status_code == 200, response.text
    frames = events(response.text)
    final = [data for name, data in frames if name == "final"][-1]
    items = await history(client, session_id)
    reply = "回覆：" + words
    assert "".join(e["delta"] for e in deltas(frames)) == strip(reply)
    assert final["reply"] == strip(reply)
    public = await status(client, session_id, final["request_id"])
    assert public["reply"] == strip(reply)
    no_marks(frames, items[-1], public)
    assert stored_texts(sync_engine, session_id)[-1] == reply
