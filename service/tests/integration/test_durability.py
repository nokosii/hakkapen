"""PostgreSQL is the only durable store: emptying Redis and restarting loses nothing."""
from uuid import uuid4

import pytest
from sqlalchemy import text

from .sse import events

pytestmark = pytest.mark.integration


async def test_sessions_and_messages_survive_a_redis_flush_and_restart(stack, api_key, redis, sync_engine):
    user_id = f"user-{uuid4().hex[:8]}"
    body = {"request_id": str(uuid4()), "text": "記住這句"}
    async with stack.running() as running, running.client(api_key[1], user_id) as client:
        body["session_id"] = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
        before = events((await client.post("/api/v2/assistant/text/stream", json=body)).text)[-1][1]
    with sync_engine.connect() as db:
        stored_before = db.execute(text("SELECT msg_id, payload::text FROM messages WHERE session_id=:s ORDER BY created_at, msg_id"),
                                   {"s": body["session_id"]}).all()

    await redis.flushall()
    assert await redis.dbsize() == 0

    async with stack.running() as running, running.client(api_key[1], user_id) as client:
        # The finished request is read back from PostgreSQL, not run again.
        resend = events((await client.post("/api/v2/assistant/text/stream", json=body)).text)
        follow_up = events((await client.post("/api/v2/assistant/text/stream", json={
            "request_id": str(uuid4()), "session_id": body["session_id"], "text": "還記得嗎"})).text)

    assert before["status"] == "completed"
    assert resend == [("sync_required", before)]
    assert follow_up[-1][1]["status"] == "completed"
    with sync_engine.connect() as db:
        stored_after = db.execute(text("SELECT msg_id, payload::text FROM messages WHERE session_id=:s ORDER BY created_at, msg_id"),
                                  {"s": body["session_id"]}).all()
    assert len(stored_before) >= 2 and set(stored_before) <= set(stored_after)
    # The next turn's model context still holds the first turn, reloaded from PostgreSQL.
    last_call = [call for call in stack.model_log if call["session_id"] == body["session_id"]][-1]
    assert last_call["user_texts"][0] == "記住這句" and last_call["user_texts"][-1] == "還記得嗎"
    assert [call["request_id"] for call in stack.model_log].count(body["request_id"]) == 1
