"""The knowledge base is optional (ADR-0002): unset or unreachable means no knowledge-base tools."""
import socket

from hakka_service.ragflow import RagflowTools


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def test_unset_ragflow_gives_no_tools():
    tools = RagflowTools(url="", api_key="", connect_timeout=1, call_timeout=1, retry_seconds=60)
    assert await tools.tools() == []


async def test_unreachable_ragflow_gives_no_tools_and_is_not_retried_until_the_retry_time():
    clock = Clock()
    tools = RagflowTools(url=f"http://127.0.0.1:{closed_port()}/mcp", api_key="rf-key", connect_timeout=2,
                         call_timeout=2, retry_seconds=60, clock=clock)
    attempts = []
    listing = tools.client.list_tools

    async def counted():
        attempts.append(clock.now)
        return await listing()
    object.__setattr__(tools.client, "list_tools", counted)

    assert await tools.tools() == []
    clock.now = 59
    assert await tools.tools() == []
    clock.now = 61
    assert await tools.tools() == []
    assert attempts == [0.0, 61]
