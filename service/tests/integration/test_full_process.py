"""The Agent Service and the gateway as real uvicorn processes: live relay, disconnect and re-follow.

The in-process seam receives a stream only once it is complete; here the
client reads the gateway over TCP, so it sees events while the turn is still
running, drops the connection midway and recovers by re-following.
"""
import asyncio
import os
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import text

from .conftest import SERVICE_TOKEN
from .flows import deltas
from .sse import events

pytestmark = pytest.mark.integration

SERVICE_ROOT = Path(__file__).resolve().parents[2]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


async def wait_healthy(url: str, process: subprocess.Popen, timeout: float = 60):
    deadline = asyncio.get_running_loop().time() + timeout
    async with httpx.AsyncClient() as client:
        while True:
            assert process.poll() is None, "process exited during startup"
            try:
                if (await client.get(url, timeout=2)).json().get("status") == "ok":
                    return
            except (httpx.HTTPError, ValueError):
                pass
            assert asyncio.get_running_loop().time() < deadline, "process did not become healthy"
            await asyncio.sleep(.2)


@asynccontextmanager
async def processes(stack_urls, workspace):
    service_port, gateway_port = free_port(), free_port()
    environment = {
        **os.environ,
        "HAKKAGPT_SERVICE_DATABASE_URL": stack_urls[0], "HAKKAGPT_SERVICE_REDIS_URL": stack_urls[1],
        "HAKKAGPT_SERVICE_WORKSPACE_DIR": workspace,
        "HAKKAGPT_SERVICE_OPENROUTER_API_KEY": "integration-no-network",
        "HAKKAGPT_SERVICE_OPENROUTER_BASE_URL": "http://127.0.0.1:9/v1",
        "HAKKAGPT_GATEWAY_DATABASE_URL": stack_urls[0],
        "HAKKAGPT_GATEWAY_AGENT_SERVICE_URL": f"http://127.0.0.1:{service_port}",
        "HAKKAGPT_INTERNAL_SERVICE_TOKEN": SERVICE_TOKEN,
    }
    started = []
    try:
        service = subprocess.Popen([sys.executable, "-m", "tests.integration.service_process",
                                    "--port", str(service_port)], cwd=SERVICE_ROOT, env=environment,
                                   stdout=subprocess.DEVNULL)
        started.append(service)
        await wait_healthy(f"http://127.0.0.1:{service_port}/health", service)
        gateway = subprocess.Popen([sys.executable, "-m", "hakka_gateway", "--port", str(gateway_port)],
                                   cwd=SERVICE_ROOT, env=environment, stdout=subprocess.DEVNULL)
        started.append(gateway)
        await wait_healthy(f"http://127.0.0.1:{gateway_port}/health", gateway)
        yield f"http://127.0.0.1:{gateway_port}"
    finally:
        for process in reversed(started):
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


async def test_a_dropped_stream_is_recovered_by_re_following_without_loss_or_repeat(
        stack, stack_urls, api_key, sync_engine):
    user_id = f"user-{uuid4().hex[:8]}"
    async with processes(stack_urls, stack.workspace) as gateway, httpx.AsyncClient(
            base_url=gateway, headers={"Authorization": f"Bearer {api_key[1]}", "X-User-ID": user_id},
            timeout=30) as client:
        session_id = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
        request_id = str(uuid4())
        body = {"request_id": request_id, "session_id": session_id, "text": "[flood:30][slow:0.1] 跨程序斷線"}
        seen = ""
        async with client.stream("POST", "/api/v2/assistant/text/stream", json=body) as response:
            assert response.status_code == 200
            async for chunk in response.aiter_text():
                seen += chunk
                if "event: event" in seen:
                    break
            # The first event is relayed while the turn is still running.
            live = (await client.get(f"/api/v2/assistant/sessions/{session_id}/requests/{request_id}")).json()
        # Leaving the block closes the connection midway: the client disconnected.
        followed = events((await client.get(
            f"/api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream")).text)
        final = (await client.get(f"/api/v2/assistant/sessions/{session_id}/requests/{request_id}")).json()
        resent = events((await client.post("/api/v2/assistant/text/stream", json=body)).text)

    received = events(seen)
    assert received[0][0] == "accepted" and ("event" in [name for name, _ in received])
    assert live["status"] == "running"
    # The re-follow starts over from the first event and carries every event once.
    names = [name for name, _ in followed]
    assert names[0] == "accepted" and names[-1] == "final"
    ids = [data["event"]["id"] for name, data in followed if name == "event"]
    assert len(ids) == len(set(ids))
    expected = "~" * 30 + "回覆：[flood:30][slow:0.1] 跨程序斷線"
    assert deltas(followed) == expected
    assert followed[-1][1] == final and final["status"] == "completed" and final["reply"] == expected
    # The disconnect neither stopped nor repeated the turn.
    assert resent == [("sync_required", final)]
    with sync_engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM coordinator_runs WHERE request_id=:id"),
                         {"id": request_id}) == 1
