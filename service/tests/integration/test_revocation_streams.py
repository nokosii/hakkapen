"""Revocation ends open streams within 5 seconds, over real HTTP (#11).

The in-process ASGI seam buffers whole responses, so these tests serve the Agent
Service and the gateway with real uvicorn servers on loopback (ports from this
ticket's owned range), and hold each turn open with a model that waits.
"""
import asyncio
import contextlib
import socket
import time
from uuid import uuid4

import httpx
import pytest
import uvicorn
from agentscope.message import TextBlock
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatResponse

from sqlalchemy.ext.asyncio import create_async_engine

from hakka_gateway import tokens
from hakka_gateway.app import create_gateway_app
from hakka_gateway.keys import KeyStore
from hakka_gateway.settings import GatewaySettings
from hakka_service.server import create_service_app
from hakka_service.settings import ServiceSettings

from .conftest import SERVICE_TOKEN

pytestmark = pytest.mark.integration

OWNED_PORTS = range(25160, 25179)
DEADLINE = 5.0


class HoldingModel(MiddlewareBase):
    """Streams a first piece, then holds the turn open until ``release`` is set."""

    def __init__(self, release: asyncio.Event):
        self.release = release

    async def on_model_call(self, agent, input_kwargs, next_handler):
        release = self.release

        async def pieces():
            yield ChatResponse(content=[TextBlock(text="稍等")], is_last=False)
            await release.wait()
            yield ChatResponse(content=[TextBlock(text="稍等，好了")], is_last=True)
        return pieces()


def bind_owned_port() -> socket.socket:
    for port in OWNED_PORTS:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
            return sock
        except OSError:
            sock.close()
    raise RuntimeError("no free port in this ticket's owned range")


@contextlib.asynccontextmanager
async def serve(app):
    sock = bind_owned_port()
    server = uvicorn.Server(uvicorn.Config(app, lifespan="on", log_config=None, timeout_graceful_shutdown=2))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(200):
            if server.started:
                break
            await asyncio.sleep(.05)
        assert server.started, "server did not start"
        yield f"http://127.0.0.1:{sock.getsockname()[1]}"
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=15)
        sock.close()


@pytest.fixture
async def served(stack):
    release = asyncio.Event()

    async def holding(*_args):
        return [HoldingModel(release)]

    service = create_service_app(ServiceSettings(
        database_url=stack.database_url, redis_url=stack.redis_url, HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN,
        workspace_dir=stack.workspace, openrouter_api_key="integration-no-network",
        openrouter_base_url="http://127.0.0.1:9/v1"), extra_middlewares=holding)
    async with serve(service) as service_url:
        gateway = create_gateway_app(GatewaySettings(
            database_url=stack.database_url, agent_service_url=service_url,
            HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN))
        async with serve(gateway) as gateway_url:
            try:
                yield gateway_url
            finally:
                release.set()


class OpenStream:
    """A text stream held open by the waiting model; records when it ends."""

    def __init__(self, base_url: str, headers: dict):
        self.client = httpx.AsyncClient(base_url=base_url, headers=headers, timeout=httpx.Timeout(30, read=30))
        self.frames: list[bytes] = []
        self.ended_at: float | None = None
        self.task: asyncio.Task | None = None
        self.session_id: str | None = None
        self.request_id: str | None = None

    async def open(self):
        """Send a message on a new session and follow its reply."""
        session = await self.client.post("/api/v2/assistant/sessions")
        assert session.status_code == 201, session.text
        self.session_id, self.request_id = session.json()["session_id"], str(uuid4())
        body = {"request_id": self.request_id, "session_id": self.session_id, "text": "慢慢講"}
        return await self._follow("POST", "/api/v2/assistant/text/stream", json=body)

    async def refollow(self, session_id: str, request_id: str):
        """Follow an already running request again (`GET .../requests/{id}/stream`)."""
        return await self._follow("GET", f"/api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream")

    async def _follow(self, method: str, path: str, **kwargs):
        started = asyncio.Event()

        async def read():
            async with self.client.stream(method, path, **kwargs) as response:
                assert response.status_code == 200
                async for chunk in response.aiter_bytes():
                    self.frames.append(chunk)
                    if b"TEXT_BLOCK_DELTA" in b"".join(self.frames):
                        started.set()
            self.ended_at = time.monotonic()
        self.task = asyncio.create_task(read())
        await asyncio.wait_for(started.wait(), timeout=20)
        return self

    @property
    def open_now(self) -> bool:
        return self.ended_at is None

    @property
    def got_final(self) -> bool:
        return b"event: final" in b"".join(self.frames)

    async def close(self):
        if self.task is not None and not self.task.done():
            self.task.cancel()
        with contextlib.suppress(BaseException):
            await self.task
        await self.client.aclose()


async def exchange(base_url: str, key: str, user_id: str) -> str:
    async with httpx.AsyncClient(base_url=base_url, headers={"Authorization": f"Bearer {key}",
                                                             "X-User-ID": user_id}) as client:
        response = await client.post("/api/v2/auth/tokens")
    assert response.status_code == 201
    return response.json()["token"]


async def wait_ended(streams, *, since: float):
    for _ in range(int(DEADLINE * 20) + 20):
        if all(not stream.open_now for stream in streams):
            break
        await asyncio.sleep(.05)
    return [None if stream.ended_at is None else stream.ended_at - since for stream in streams]


async def test_revoking_a_user_closes_their_open_streams_within_5_seconds(served, api_key):
    user_id, bystander = f"user-{uuid4().hex[:8]}", f"user-{uuid4().hex[:8]}"
    key = api_key[1]
    by_token = await OpenStream(served, {"Authorization": f"Bearer {await exchange(served, key, user_id)}"}).open()
    by_key = await OpenStream(served, {"Authorization": f"Bearer {key}", "X-User-ID": user_id}).open()
    others = await OpenStream(served, {"Authorization": f"Bearer {await exchange(served, key, bystander)}"}).open()
    try:
        async with httpx.AsyncClient(base_url=served, headers={"Authorization": f"Bearer {key}",
                                                               "X-User-ID": user_id}) as server:
            revoked_at = time.monotonic()
            assert (await server.post("/api/v2/auth/users/revoke")).status_code == 200
        closed = await wait_ended([by_token, by_key], since=revoked_at)

        assert all(seconds is not None and seconds <= DEADLINE for seconds in closed), closed
        # Closed by the gateway mid-turn: no `final` reached the browser.
        assert not by_token.got_final and not by_key.got_final
        # Another user's stream is untouched.
        await asyncio.sleep(1.5)
        assert others.open_now
    finally:
        for stream in (by_token, by_key, others):
            await stream.close()


async def test_revoking_an_api_key_closes_its_streams_and_its_tokens_streams_within_5_seconds(
        served, api_key, stack_urls):
    store = KeyStore(stack_urls[0])
    doomed_id, doomed = store.issue("doomed-streams")
    user_id = f"user-{uuid4().hex[:8]}"
    by_key = await OpenStream(served, {"Authorization": f"Bearer {doomed}", "X-User-ID": user_id}).open()
    by_token = await OpenStream(served, {"Authorization": f"Bearer {await exchange(served, doomed, user_id)}"}).open()
    # The same user through a different, live key keeps streaming.
    other_key = await OpenStream(served, {"Authorization": f"Bearer {api_key[1]}", "X-User-ID": user_id}).open()
    try:
        revoked_at = time.monotonic()
        assert store.revoke(doomed_id)  # the key tool, another process's way of revoking
        closed = await wait_ended([by_key, by_token], since=revoked_at)

        assert all(seconds is not None and seconds <= DEADLINE for seconds in closed), closed
        await asyncio.sleep(1.5)
        assert other_key.open_now
    finally:
        store.close()
        for stream in (by_key, by_token, other_key):
            await stream.close()


async def test_a_user_revoked_by_another_gateway_process_loses_streams_here_within_5_seconds(
        served, api_key, stack):
    user_id = f"user-{uuid4().hex[:8]}"
    by_token = await OpenStream(served, {"Authorization": f"Bearer {await exchange(served, api_key[1], user_id)}"}
                                ).open()
    # Another gateway process revokes the user: same database, no in-process wake-up here.
    elsewhere = create_async_engine(stack.database_url)
    try:
        revoked_at = time.monotonic()
        await tokens.revoke_user(elsewhere, user_id)
        closed = await wait_ended([by_token], since=revoked_at)
        assert closed[0] is not None and closed[0] <= DEADLINE, closed
    finally:
        await elsewhere.dispose()
        await by_token.close()


async def test_revoking_a_user_closes_their_re_follow_streams_within_5_seconds(served, api_key):
    user_id = f"user-{uuid4().hex[:8]}"
    token = await exchange(served, api_key[1], user_id)
    original = await OpenStream(served, {"Authorization": f"Bearer {token}"}).open()
    # The browser reconnects to the same running request, once by token and once through the server's key.
    by_token = await OpenStream(served, {"Authorization": f"Bearer {token}"}).refollow(
        original.session_id, original.request_id)
    by_key = await OpenStream(served, {"Authorization": f"Bearer {api_key[1]}", "X-User-ID": user_id}).refollow(
        original.session_id, original.request_id)
    try:
        async with httpx.AsyncClient(base_url=served, headers={"Authorization": f"Bearer {api_key[1]}",
                                                               "X-User-ID": user_id}) as server:
            revoked_at = time.monotonic()
            assert (await server.post("/api/v2/auth/users/revoke")).status_code == 200
        closed = await wait_ended([original, by_token, by_key], since=revoked_at)
        assert all(seconds is not None and seconds <= DEADLINE for seconds in closed), closed
        assert not any(stream.got_final for stream in (original, by_token, by_key))
        # Reconnecting with the revoked token is refused.
        async with httpx.AsyncClient(base_url=served, headers={"Authorization": f"Bearer {token}"}) as browser:
            again = await browser.get(f"/api/v2/assistant/sessions/{original.session_id}/requests/"
                                      f"{original.request_id}/stream")
        assert again.status_code == 401 and again.json()["error"] == "invalid_token"
    finally:
        for stream in (original, by_token, by_key):
            await stream.close()
