"""After a disconnect a client re-follows the request or reads its status: nothing lost, nothing twice."""
import asyncio
from uuid import uuid4

import httpx
import pytest

from .conftest import SERVICE_TOKEN
from .flows import deltas, eventually, new_session, reached, send, status
from .sse import events

pytestmark = pytest.mark.integration


def follow_path(session_id, request_id):
    return f"/api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream"


async def test_re_following_a_running_request_replays_its_whole_text_then_the_rest(running, api_key, stack):
    async with running.client(api_key[1], "user-follow") as client:
        session_id = await new_session(client)
        request_id, original = send(client, session_id, "[wait:f1] 斷線後接回")
        await reached(stack, "f1")
        midway = await status(client, session_id, request_id)
        follow = asyncio.create_task(client.get(follow_path(session_id, request_id)))
        await asyncio.sleep(.3)
        stack.gates.release["f1"].set()
        followed = events((await follow).text)
        first = await original
        finished = await client.get(follow_path(session_id, request_id))
        final_status = await status(client, session_id, request_id)

    assert midway["status"] == "running"
    names = [name for name, _ in followed]
    assert names[0] == "accepted" and names[-1] == "final" and set(names[1:-1]) == {"event"}
    # The re-follow carries the text from its start exactly once, like the original stream.
    assert deltas(followed) == deltas(first) == "回覆：[wait:f1] 斷線後接回"
    assert [data["event"]["id"] for name, data in followed if name == "event"] == \
        [data["event"]["id"] for name, data in first if name == "event"]
    assert followed[-1][1] == first[-1][1] == final_status
    assert final_status["status"] == "completed" and final_status["reply"] == "回覆：[wait:f1] 斷線後接回"
    # A finished request is followed with its outcome only.
    assert events(finished.text) == [("final", final_status)]
    assert [call["request_id"] for call in stack.model_log].count(request_id) == 1


async def test_following_a_queued_request_streams_it_from_acceptance(running, api_key, stack):
    async with running.client(api_key[1], "user-follow-queued") as client:
        session_id = await new_session(client)
        _, first_done = send(client, session_id, "[wait:f2] 前一則")
        await reached(stack, "f2")
        queued_id, queued_done = send(client, session_id, "排隊中的這則")
        await asyncio.sleep(.3)
        follow = asyncio.create_task(client.get(follow_path(session_id, queued_id)))
        await asyncio.sleep(.3)
        stack.gates.release["f2"].set()
        followed = events((await follow).text)
        await asyncio.gather(first_done, queued_done)

    assert followed[0][0] == "accepted" and followed[0][1]["status"] == "queued"
    assert deltas(followed) == "回覆：排隊中的這則"
    assert followed[-1][0] == "final" and followed[-1][1]["status"] == "completed"


async def test_a_request_whose_text_can_no_longer_be_replayed_gets_sync_required(running, api_key, stack):
    async with running.client(api_key[1], "user-follow-flood") as client:
        session_id = await new_session(client)
        # More live events than one request's replay keeps.
        request_id, original = send(client, session_id, "[flood:300][wait:f3] 很長")
        await reached(stack, "f3")
        followed = events((await client.get(follow_path(session_id, request_id))).text)
        stack.gates.release["f3"].set()
        await original
        final_status = await eventually(lambda: _final(client, session_id, request_id))

    assert [name for name, _ in followed] == ["sync_required"]
    assert followed[0][1]["status"] == "running" and followed[0][1]["request_id"] == request_id
    # Status then history repair what the stream could not carry.
    assert final_status["status"] == "completed"
    assert final_status["reply"] == "~" * 300 + "回覆：[flood:300][wait:f3] 很長"


async def _final(client, session_id, request_id):
    current = await status(client, session_id, request_id)
    return current if current["status"] not in ("queued", "running") else None


async def test_unknown_or_foreign_requests_cannot_be_followed(running, api_key):
    async with running.client(api_key[1], "user-follow-owner") as owner, \
            running.client(api_key[1], "user-follow-other") as other:
        session_id = await new_session(owner)
        request_id, done = send(owner, session_id, "我的訊息")
        await done
        other_session = await new_session(other)
        unknown = await owner.get(follow_path(session_id, str(uuid4())))
        foreign_session = await other.get(follow_path(session_id, request_id))
        foreign_request = await other.get(follow_path(other_session, request_id))
        foreign_status = await other.get(f"/api/v2/assistant/sessions/{other_session}/requests/{request_id}")

    assert unknown.status_code == 404 and unknown.json()["error"] == "request_not_found"
    assert foreign_session.status_code == 404 and foreign_session.json()["error"] == "session_not_found"
    assert foreign_request.status_code == 404 and foreign_request.json()["error"] == "request_not_found"
    assert foreign_status.status_code == 404


async def test_a_live_stream_that_falls_behind_gets_sync_required(running, api_key, stack):
    """A reader that stops reading lets the live queue overflow; the stream then says `sync_required`.

    The gateway relays bytes as they come (the full-process test shows it);
    here the Service's own stream is driven over ASGI with a reader that
    pauses after `accepted`, which the in-process HTTP client cannot do.
    """
    async with running.client(api_key[1], "user-behind") as client:
        session_id = await new_session(client)
    request_id = str(uuid4())
    body = httpx.Request("POST", "http://service.test/internal/text/stream", json={
        "user_id": "user-behind", "request_id": request_id, "session_id": session_id,
        "text": "[flood:200][wait:f5] 讀太慢"}).read()
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": "/internal/text/stream", "raw_path": b"/internal/text/stream",
             "query_string": b"", "root_path": "", "server": ("service.test", 80), "client": ("127.0.0.1", 1),
             "headers": [(b"host", b"service.test"), (b"content-type", b"application/json"),
                         (b"x-service-token", SERVICE_TOKEN.encode())]}
    received, resume, finished = [], asyncio.Event(), asyncio.Event()
    sent_body = False

    async def receive():
        nonlocal sent_body
        if not sent_body:
            sent_body = True
            return {"type": "http.request", "body": body, "more_body": False}
        await finished.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            received.append(message.get("body", b""))
            if len(received) == 1:
                await resume.wait()  # the reader pauses after `accepted`
            if not message.get("more_body", False):
                finished.set()

    call = asyncio.create_task(running.service(scope, receive, send))
    await reached(stack, "f5")
    resume.set()
    await asyncio.wait_for(finished.wait(), 15)
    stack.gates.release["f5"].set()
    await call
    stream = events(b"".join(received).decode())

    assert stream[0][0] == "accepted"
    assert stream[-1][0] == "sync_required" and stream[-1][1]["status"] == "running"
    assert len(stream) == 2
