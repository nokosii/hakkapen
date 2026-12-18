"""Small steps the gateway seam tests share: sessions, sends in the background, waiting."""
import asyncio
from uuid import uuid4

from .sse import events

STREAM = "/api/v2/assistant/text/stream"


async def new_session(client) -> str:
    response = await client.post("/api/v2/assistant/sessions")
    assert response.status_code == 201
    return response.json()["session_id"]


def send(client, session_id: str, text: str, request_id: str | None = None):
    """Start one stream in the background; return its request ID and a task with its parsed events.

    In this process the gateway receives the Service's whole stream at once,
    so the task finishes only when the request is final.
    """
    request_id = request_id or str(uuid4())

    async def stream():
        response = await client.post(STREAM, json={"request_id": request_id, "session_id": session_id,
                                                   "text": text})
        assert response.status_code == 200, response.text
        return events(response.text)
    return request_id, asyncio.create_task(stream())


async def reached(stack, gate: str, timeout: float = 15):
    await asyncio.wait_for(stack.gates.reached[gate].wait(), timeout)


async def eventually(check, timeout: float = 15, interval: float = .05):
    """Poll an async check until it returns a truthy value; return that value."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        value = await check()
        if value:
            return value
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("condition not reached in time")
        await asyncio.sleep(interval)


async def pending(client, session_id: str) -> dict:
    response = await client.get(f"/api/v2/assistant/sessions/{session_id}/pending")
    assert response.status_code == 200, response.text
    return response.json()


async def status(client, session_id: str, request_id: str) -> dict:
    response = await client.get(f"/api/v2/assistant/sessions/{session_id}/requests/{request_id}")
    assert response.status_code == 200, response.text
    return response.json()


def deltas(stream) -> str:
    return "".join(data["event"]["delta"] for name, data in stream
                   if name == "event" and data["event"]["type"] == "TEXT_BLOCK_DELTA")
