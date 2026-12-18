"""Sessions: create, list (title and activity, newest first), paged history and delete that keeps the data."""
import asyncio
from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from .flows import eventually, new_session, reached, send
from .test_stop import CANCEL, running_run

pytestmark = pytest.mark.integration

SESSIONS = "/api/v2/assistant/sessions"


async def listed(client) -> list[dict]:
    response = await client.get(SESSIONS)
    assert response.status_code == 200, response.text
    return response.json()


async def title_of(client, session_id):
    return next(item["title"] for item in await listed(client) if item["session_id"] == session_id)


async def test_sessions_are_listed_newest_activity_first_with_their_titles(running, api_key, stack):
    user = f"user-{uuid4().hex[:8]}"
    async with running.client(api_key[1], user) as client:
        older = await new_session(client)
        newer = await new_session(client)
        before = await listed(client)
        await (send(client, older, "「你好」客語怎麼講？")[1])
        titled = await eventually(lambda: title_of(client, older))
        after = await listed(client)
        await (send(client, older, "那「謝謝」呢？")[1])
        await asyncio.sleep(.5)
        later = await listed(client)

    assert [item["session_id"] for item in before] == [newer, older]
    assert all(item["title"] is None for item in before)
    # A reply moves its session to the top.
    assert [item["session_id"] for item in after] == [older, newer]
    assert titled == "客語問候"
    # The title comes from the first message only and is never changed by later turns.
    assert len(stack.titles.prompts) == 1 and "「你好」客語怎麼講？" in stack.titles.prompts[0]
    assert next(item for item in later if item["session_id"] == older)["title"] == "客語問候"
    for item in after:
        assert datetime.fromisoformat(item["activity_at"]).utcoffset().total_seconds() == 0
        assert item["activity_at"] >= item["created_at"]
    older_item = next(item for item in after if item["session_id"] == older)
    newer_item = next(item for item in after if item["session_id"] == newer)
    assert older_item["activity_at"] > newer_item["created_at"]


async def test_a_failed_title_is_retried_after_the_next_successful_reply(running, api_key, stack):
    stack.titles.answers = [RuntimeError("model unavailable"), "「這是一個超過十六個字元的過長標題喔」", "第二次標題"]
    async with running.client(api_key[1], f"user-{uuid4().hex[:8]}") as client:
        session_id = await new_session(client)
        await (send(client, session_id, "第一則")[1])
        await eventually(lambda: _prompts(stack, 1))
        await asyncio.sleep(.3)
        after_failure = await title_of(client, session_id)
        await (send(client, session_id, "第二則")[1])
        await eventually(lambda: _prompts(stack, 2))
        await asyncio.sleep(.3)
        after_too_long = await title_of(client, session_id)
        await (send(client, session_id, "第三則")[1])
        titled = await eventually(lambda: title_of(client, session_id))

    assert after_failure is None and after_too_long is None
    assert titled == "第二次標題"
    # Every attempt titles from the session's first message.
    assert all("第一則" in prompt and "第二則" not in prompt for prompt in stack.titles.prompts)


async def _prompts(stack, count):
    return len(stack.titles.prompts) >= count


async def test_a_cancelled_first_turn_gives_no_title(running, api_key, stack):
    async with running.client(api_key[1], f"user-{uuid4().hex[:8]}") as client:
        session_id = await new_session(client)
        _, done = send(client, session_id, "[wait:t1] 停掉的第一輪")
        await reached(stack, "t1")
        run_id = await running_run(client, session_id)
        await client.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                        "expected_run_id": run_id})
        stream = await done
        await asyncio.sleep(.5)
        untitled = await title_of(client, session_id)
        item = next(item for item in await listed(client) if item["session_id"] == session_id)

    assert stream[-1][1]["status"] == "cancelled"
    assert untitled is None and stack.titles.prompts == []
    # As in V1, only a successful reply counts as activity.
    assert item["activity_at"] == item["created_at"]


async def test_history_pages_from_newest_with_a_cursor_and_rejects_a_bad_one(running, api_key):
    async with running.client(api_key[1], f"user-{uuid4().hex[:8]}") as client:
        session_id = await new_session(client)
        for message in ("一", "二", "三"):
            await (send(client, session_id, message)[1])
        everything = (await client.get(f"{SESSIONS}/{session_id}/messages", params={"limit": 100})).json()
        newest = (await client.get(f"{SESSIONS}/{session_id}/messages", params={"limit": 4})).json()
        older = (await client.get(f"{SESSIONS}/{session_id}/messages",
                                  params={"limit": 4, "cursor": newest["next_cursor"]})).json()
        other = await new_session(client)
        foreign_cursor = await client.get(f"{SESSIONS}/{other}/messages", params={"cursor": newest["next_cursor"]})
        garbage = await client.get(f"{SESSIONS}/{session_id}/messages", params={"cursor": "not-a-cursor"})
        empty = (await client.get(f"{SESSIONS}/{other}/messages")).json()

    texts = [(item["role"], "".join(block["text"] for block in item["content"] if block["type"] == "text"))
             for item in everything["items"]]
    assert texts == [("user", "一"), ("assistant", "回覆：一"), ("user", "二"), ("assistant", "回覆：二"),
                     ("user", "三"), ("assistant", "回覆：三")]
    assert everything["has_more"] is False and everything["next_cursor"] is None
    assert newest["has_more"] is True and len(newest["items"]) == 4
    assert older["has_more"] is False and older["next_cursor"] is None and len(older["items"]) == 2
    assert older["items"] + newest["items"] == everything["items"]
    for bad in (foreign_cursor, garbage):
        assert bad.status_code == 422
        assert bad.json() == {"error": "invalid_history_cursor", "message": "The history cursor is invalid."}
    assert empty == {"items": [], "next_cursor": None, "has_more": False}


async def test_deleted_sessions_leave_the_list_and_every_route_but_keep_their_data(
        running, api_key, sync_engine):
    async with running.client(api_key[1], f"user-{uuid4().hex[:8]}") as client:
        kept = await new_session(client)
        session_id = await new_session(client)
        request_id, done = send(client, session_id, "要刪掉的對話")
        await done
        deleted = await client.delete(f"{SESSIONS}/{session_id}")
        again = await client.delete(f"{SESSIONS}/{session_id}")
        remaining = await listed(client)
        reads = [await client.get(f"{SESSIONS}/{session_id}/messages"),
                 await client.get(f"{SESSIONS}/{session_id}/pending"),
                 await client.get(f"{SESSIONS}/{session_id}/requests/{request_id}"),
                 await client.post("/api/v2/assistant/text/stream", json={
                     "request_id": str(uuid4()), "session_id": session_id, "text": "還在嗎"})]

    assert deleted.status_code == 204 and deleted.content == b""
    assert again.status_code == 404
    assert [item["session_id"] for item in remaining] == [kept]
    for response in reads:
        assert response.status_code == 404 and response.json()["error"] == "session_not_found"
    with sync_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM sessions WHERE id=:id"), {"id": session_id}) == 1
        assert db.scalar(text("SELECT count(*) FROM messages WHERE session_id=:id"), {"id": session_id}) == 2
        assert db.scalar(text("SELECT count(*) FROM coordinator_requests WHERE session_id=:id"),
                         {"id": session_id}) == 1


async def test_another_users_session_is_not_found(running, api_key):
    async with running.client(api_key[1], "user-sessions-owner") as owner, \
            running.client(api_key[1], "user-sessions-other") as other:
        session_id = await new_session(owner)
        responses = [await other.get(f"{SESSIONS}/{session_id}/messages"),
                     await other.delete(f"{SESSIONS}/{session_id}"),
                     await other.get(f"{SESSIONS}/{session_id}/pending")]
        others = await listed(other)
        still = await listed(owner)

    for response in responses:
        assert response.status_code == 404 and response.json()["error"] == "session_not_found"
    assert session_id not in [item["session_id"] for item in others]
    assert session_id in [item["session_id"] for item in still]


async def test_a_deleted_sessions_queued_messages_are_kept_but_never_answered(running, api_key, stack, sync_engine):
    async with running.client(api_key[1], f"user-{uuid4().hex[:8]}") as client:
        session_id = await new_session(client)
        first, first_done = send(client, session_id, "[wait:d1] 進行中")
        await reached(stack, "d1")
        queued, queued_done = send(client, session_id, "刪除後不該回答")
        await eventually(lambda: _has_queued(client, session_id))
        assert (await client.delete(f"{SESSIONS}/{session_id}")).status_code == 204
        stack.gates.release["d1"].set()
        await asyncio.gather(first_done, queued_done)
        await asyncio.sleep(.5)

    assert queued not in [call["request_id"] for call in stack.model_log]
    with sync_engine.connect() as db:
        assert db.scalar(text("SELECT state FROM coordinator_requests WHERE request_id=:id"),
                         {"id": queued}) == "queued"


async def _has_queued(client, session_id):
    response = await client.get(f"{SESSIONS}/{session_id}/pending")
    return any(item["status"] == "queued" for item in response.json()["requests"])
