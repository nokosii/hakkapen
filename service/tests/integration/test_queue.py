"""Messages sent while the assistant answers queue in order; promotion answers one next."""
import asyncio
from uuid import uuid4

import pytest

from .flows import STREAM, deltas, eventually, new_session, pending, reached, send, status

pytestmark = pytest.mark.integration


async def test_messages_sent_while_answering_queue_in_order_and_are_listed_as_pending(running, api_key, stack):
    async with running.client(api_key[1], "user-queue") as client:
        session_id = await new_session(client)
        first, first_done = send(client, session_id, "[wait:q1] 第一則")
        await reached(stack, "q1")
        second, second_done = send(client, session_id, "第二則")
        await eventually(lambda: _with_count(client, session_id, 2))
        third, third_done = send(client, session_id, "第三則")
        listed = await eventually(lambda: _with_count(client, session_id, 3))
        stack.gates.release["q1"].set()
        streams = await asyncio.gather(first_done, second_done, third_done)
        after = await pending(client, session_id)

    run_id = listed["active_run_id"]
    assert [(r["request_id"], r["status"], r["text"]) for r in listed["requests"]] == [
        (first, "running", "[wait:q1] 第一則"), (second, "queued", "第二則"), (third, "queued", "第三則")]
    assert listed["requests"][0]["run_id"] == run_id and run_id is not None
    assert [r["accepted_seq"] for r in listed["requests"]] == [1, 2, 3]
    # The queued ones were accepted while the first was running, and say so.
    for stream in streams[1:]:
        assert stream[0][0] == "accepted" and stream[0][1]["status"] == "queued"
        assert stream[0][1]["active_run_id"] == run_id
    assert [stream[-1][1]["status"] for stream in streams] == ["completed"] * 3
    # One run at a time, in acceptance order.
    assert [call["request_id"] for call in stack.model_log] == [first, second, third]
    assert after == {"requests": [], "active_run_id": None}


async def _with_count(client, session_id, count):
    listed = await pending(client, session_id)
    return listed if len(listed["requests"]) == count else None


async def test_a_full_queue_is_refused_with_429_and_nothing_is_accepted(running, api_key, stack, sync_engine):
    async with running.client(api_key[1], "user-full") as client:
        session_id = await new_session(client)
        _, running_done = send(client, session_id, "[wait:full] 進行中")
        await reached(stack, "full")
        queued = []
        for n in range(5):
            queued.append(send(client, session_id, f"排隊 {n}"))
            await eventually(lambda count=n + 2: _with_count(client, session_id, count))
        await eventually(lambda: _with_count(client, session_id, 6))
        refused_id = str(uuid4())
        refused = await client.post(STREAM, json={"request_id": refused_id, "session_id": session_id,
                                                  "text": "第六則排隊"})
        listed = await pending(client, session_id)
        stack.gates.release["full"].set()
        await asyncio.gather(running_done, *(task for _, task in queued))
        # Once the queue drains, the same request ID is accepted normally.
        retried = await client.post(STREAM, json={"request_id": refused_id, "session_id": session_id,
                                                  "text": "第六則排隊"})

    assert refused.status_code == 429
    assert refused.json() == {"error": "pending_input_limit",
                              "message": "This session has too many pending messages; wait and retry."}
    assert refused_id not in [r["request_id"] for r in listed["requests"]]
    assert len(listed["requests"]) == 6
    assert retried.status_code == 200 and "final" in retried.text


async def test_promotion_stops_the_running_answer_and_answers_that_message_next(running, api_key, stack):
    async with running.client(api_key[1], "user-promote") as client:
        session_id = await new_session(client)
        first, first_done = send(client, session_id, "[wait:p1] 很長的回答")
        await reached(stack, "p1")
        second, second_done = send(client, session_id, "第二則")
        await eventually(lambda: _with_count(client, session_id, 2))
        third, third_done = send(client, session_id, "插隊這則")
        listed = await eventually(lambda: _with_count(client, session_id, 3))
        command_id = str(uuid4())
        body = {"session_id": session_id, "request_id": third, "command_id": command_id,
                "expected_run_id": listed["active_run_id"]}
        promoted = await client.post("/api/v2/assistant/text/promote", json=body)
        first_stream, second_stream, third_stream = await asyncio.gather(first_done, second_done, third_done)
        again = await client.post("/api/v2/assistant/text/promote", json=body)

    assert promoted.status_code == 200
    assert promoted.json() == {"request_id": third, "session_id": session_id, "status": "accepted"}
    assert first_stream[-1][1]["status"] == "cancelled"
    assert first_stream[-1][1]["reply"] is None
    assert third_stream[-1][1]["status"] == "completed" and second_stream[-1][1]["status"] == "completed"
    assert deltas(third_stream) == "回覆：插隊這則"
    # The promoted message ran before the one queued ahead of it.
    assert [call["request_id"] for call in stack.model_log] == [first, third, second]
    # Resending the same promotion repeats nothing.
    assert again.status_code == 200 and again.json()["status"] == "terminal"


async def test_promotion_with_an_outdated_expected_run_is_stale_and_changes_nothing(running, api_key, stack):
    async with running.client(api_key[1], "user-stale") as client:
        session_id = await new_session(client)
        first, first_done = send(client, session_id, "[wait:s1] 第一則")
        await reached(stack, "s1")
        second, second_done = send(client, session_id, "第二則")
        await eventually(lambda: _with_count(client, session_id, 2))
        third, third_done = send(client, session_id, "第三則")
        await eventually(lambda: _with_count(client, session_id, 3))
        stale = await client.post("/api/v2/assistant/text/promote", json={
            "session_id": session_id, "request_id": third, "command_id": str(uuid4()),
            "expected_run_id": str(uuid4())})
        still_running = await status(client, session_id, first)
        stack.gates.release["s1"].set()
        streams = await asyncio.gather(first_done, second_done, third_done)

    assert stale.status_code == 200 and stale.json()["status"] == "stale"
    assert still_running["status"] == "running"
    assert [stream[-1][1]["status"] for stream in streams] == ["completed"] * 3
    assert [call["request_id"] for call in stack.model_log] == [first, second, third]


async def test_promoting_an_unknown_request_is_404(running, api_key):
    async with running.client(api_key[1], "user-promote-404") as client:
        session_id = await new_session(client)
        response = await client.post("/api/v2/assistant/text/promote", json={
            "session_id": session_id, "request_id": str(uuid4()), "command_id": str(uuid4())})

    assert response.status_code == 404
    assert response.json() == {"error": "request_not_found", "message": "The request was not found."}
