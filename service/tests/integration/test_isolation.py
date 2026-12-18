"""One main assistant per user, derived from the user ID; users never see each other's messages."""
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import text

from .sse import events

pytestmark = pytest.mark.integration


async def converse(client, session_id, message):
    response = await client.post("/api/v2/assistant/text/stream",
                                 json={"request_id": str(uuid4()), "session_id": session_id, "text": message})
    return response, events(response.text) if response.status_code == 200 else None


async def test_each_user_has_one_main_assistant_named_by_a_hash_of_the_user_id(running, api_key, sync_engine):
    user_id = f"user-{uuid4().hex[:8]}"
    async with running.client(api_key[1], user_id) as client:
        first = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
        second = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]

    leader = "leader-" + sha256(user_id.encode()).hexdigest()
    with sync_engine.connect() as db:
        agents = db.execute(text("SELECT id FROM agents WHERE user_id=:user"), {"user": user_id}).scalars().all()
        sessions = dict(db.execute(text("SELECT id, agent_id FROM sessions WHERE user_id=:user"),
                                   {"user": user_id}).all())
    assert agents == [leader]
    assert sessions == {first: leader, second: leader}


async def test_two_users_never_see_each_others_messages(running, api_key, stack, sync_engine):
    alice, bob = f"alice-{uuid4().hex[:8]}", f"bob-{uuid4().hex[:8]}"
    async with running.client(api_key[1], alice) as as_alice, running.client(api_key[1], bob) as as_bob:
        alice_session = (await as_alice.post("/api/v2/assistant/sessions")).json()["session_id"]
        bob_session = (await as_bob.post("/api/v2/assistant/sessions")).json()["session_id"]
        _, alice_events = await converse(as_alice, alice_session, "愛麗絲的秘密")
        _, bob_events = await converse(as_bob, bob_session, "鮑伯的問題")
        # Bob cannot write into, or stream from, Alice's session; it looks absent.
        intrusion, _ = await converse(as_bob, alice_session, "偷看")

    assert alice_events[-1][1]["reply"] == "回覆：愛麗絲的秘密"
    assert bob_events[-1][1]["reply"] == "回覆：鮑伯的問題"
    assert intrusion.status_code == 404
    assert intrusion.json() == {"error": "session_not_found", "message": "The session was not found."}
    # What each user's assistant was shown contains only that user's own words.
    bob_calls = [call for call in stack.model_log if call["user_id"] == bob]
    assert bob_calls and all("愛麗絲的秘密" not in "".join(call["user_texts"]) for call in bob_calls)
    assert "偷看" not in "".join(text for call in stack.model_log for text in call["user_texts"])
    with sync_engine.connect() as db:
        stored = {row.session_id: row.payload for row in db.execute(text(
            "SELECT session_id, payload::text AS payload FROM messages WHERE session_id IN (:a, :b)"),
            {"a": alice_session, "b": bob_session})}
    assert "愛麗絲的秘密" not in "".join(p for s, p in stored.items() if s == bob_session)
    assert "鮑伯的問題" not in "".join(p for s, p in stored.items() if s == alice_session)
