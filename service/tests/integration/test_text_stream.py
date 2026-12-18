"""Sending a message through the gateway streams accepted, text deltas and final, once per request ID."""
import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import text

from .sse import events

pytestmark = pytest.mark.integration


async def new_session(client) -> str:
    response = await client.post("/api/v2/assistant/sessions")
    assert response.status_code == 201
    return response.json()["session_id"]


async def test_stream_carries_accepted_then_text_deltas_then_final(running, api_key):
    async with running.client(api_key[1], "user-stream") as client:
        session_id = await new_session(client)
        request_id = str(uuid4())
        response = await client.post("/api/v2/assistant/text/stream",
                                     json={"request_id": request_id, "session_id": session_id, "text": "你好"})

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    stream = events(response.text)
    names = [name for name, _ in stream]
    assert names[0] == "accepted" and names[-1] == "final"
    assert set(names[1:-1]) == {"event"}
    accepted, final = stream[0][1], stream[-1][1]
    assert accepted["request_id"] == request_id and accepted["session_id"] == session_id
    assert accepted["status"] in ("queued", "running")
    deltas = [data["event"]["delta"] for name, data in stream
              if name == "event" and data["event"]["type"] == "TEXT_BLOCK_DELTA"]
    assert len(deltas) >= 2 and "".join(deltas) == "回覆：你好"
    for name, data in stream[1:-1]:
        assert (data["request_id"], data["session_id"], data["run_id"]) == (request_id, session_id, final["run_id"])
    assert final["status"] == "completed" and final["reply"] == "回覆：你好"


async def test_resending_a_request_id_never_processes_it_twice(running, api_key, sync_engine, stack):
    body = {"request_id": str(uuid4()), "text": "只算一次"}
    async with running.client(api_key[1], "user-resend") as client:
        body["session_id"] = await new_session(client)
        first = events((await client.post("/api/v2/assistant/text/stream", json=body)).text)
        again = await client.post("/api/v2/assistant/text/stream", json=body)

    assert first[-1][0] == "final"
    assert again.status_code == 200
    assert events(again.text) == [("sync_required", first[-1][1])]
    assert [call["request_id"] for call in stack.model_log].count(body["request_id"]) == 1
    with sync_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM coordinator_requests WHERE request_id=:id"),
                         {"id": body["request_id"]}) == 1
        assert db.scalar(text("SELECT count(*) FROM coordinator_runs WHERE request_id=:id"),
                         {"id": body["request_id"]}) == 1


async def test_reusing_a_request_id_for_another_message_is_a_conflict(running, api_key):
    request_id = str(uuid4())
    async with running.client(api_key[1], "user-conflict") as client:
        session_id = await new_session(client)
        await client.post("/api/v2/assistant/text/stream",
                          json={"request_id": request_id, "session_id": session_id, "text": "第一則"})
        response = await client.post("/api/v2/assistant/text/stream",
                                     json={"request_id": request_id, "session_id": session_id, "text": "第二則"})

    assert response.status_code == 409
    assert response.json() == {"error": "request_id_conflict",
                               "message": "This request ID was already used for a different message."}


async def test_the_assistant_gets_none_of_the_native_tools(running, api_key, stack):
    async with running.client(api_key[1], "user-tools") as client:
        session_id = await new_session(client)
        await client.post("/api/v2/assistant/text/stream",
                          json={"request_id": str(uuid4()), "session_id": session_id, "text": "有什麼工具？"})

    # Only hakkaGPT's own tools (#10); no native file, shell, schedule or team tool.
    own = {"hakka_translate", "hakka_to_chinese", "set_dialect", "search_web", "read_url"}
    assert stack.model_log and all({tool["function"]["name"] for tool in call["tools"]} == own
                                   for call in stack.model_log)


async def test_a_blank_message_is_refused_with_a_fixed_error(running, api_key):
    async with running.client(api_key[1], "user-blank") as client:
        session_id = await new_session(client)
        response = await client.post("/api/v2/assistant/text/stream",
                                     json={"request_id": str(uuid4()), "session_id": session_id, "text": "   "})

    assert response.status_code == 422
    assert response.json() == {"error": "invalid_request", "message": "The request is invalid."}


async def wait_for_model_call(stack, request_id):
    for _ in range(300):
        if any(call["request_id"] == request_id for call in stack.model_log):
            return
        await asyncio.sleep(.01)
    raise AssertionError("the model was never called")


@pytest.mark.parametrize("timing", ["simultaneous", "while_running"])
async def test_a_request_id_sent_twice_before_it_finishes_runs_once(running, api_key, sync_engine, stack, timing):
    message = f"慢慢回答 {timing} {uuid4().hex[:6]}"
    hold = stack.holds[message] = asyncio.Event()
    body = {"request_id": str(uuid4()), "text": message}
    async with running.client(api_key[1], f"user-twice-{timing}") as client:
        body["session_id"] = await new_session(client)
        send = lambda: client.post("/api/v2/assistant/text/stream", json=body)  # noqa: E731
        if timing == "simultaneous":
            # Both arrive before either is accepted; the model is held so neither can finish first.
            first, second = asyncio.create_task(send()), asyncio.create_task(send())
            await wait_for_model_call(stack, body["request_id"])
        else:
            first = asyncio.create_task(send())
            await wait_for_model_call(stack, body["request_id"])
            second = asyncio.create_task(send())
        # The resend is answered while the first run is still held.
        done, _ = await asyncio.wait([first, second], return_when=asyncio.FIRST_COMPLETED)
        early = done.pop()
        assert not hold.is_set()
        hold.set()
        responses = [await first, await second]

    streams = [events(response.text) for response in responses]
    assert all(response.status_code == 200 for response in responses)
    live = [stream for stream in streams if stream[0][0] == "accepted"]
    resent = [stream for stream in streams if stream[0][0] == "sync_required"]
    assert len(live) == 1 and len(resent) == 1
    # The live stream carries the whole turn; the resend only the state it found: still running.
    assert live[0][-1][0] == "final" and live[0][-1][1]["status"] == "completed"
    assert live[0][-1][1]["reply"] == "回覆：" + message
    assert len(resent[0]) == 1 and resent[0][0][1]["status"] in ("queued", "running")
    assert resent[0][0][1]["request_id"] == body["request_id"]
    assert events(early.result().text) == resent[0]
    assert [call["request_id"] for call in stack.model_log].count(body["request_id"]) == 1
    with sync_engine.connect() as db:
        for table in ("coordinator_requests", "coordinator_runs"):
            assert db.scalar(text(f"SELECT count(*) FROM {table} WHERE request_id=:id"),
                             {"id": body["request_id"]}) == 1
