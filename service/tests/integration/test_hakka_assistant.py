"""The Hakka assistant through the gateway: session dialect, its tools, RAGFlow fallback and compression (#10).

A scripted model drives the real native agent: a message `TOOLS <json>` makes
it call those tools one per model call, then answer with every tool result it
saw. gohakka Pro answers through an httpx MockTransport that records each
request. PostgreSQL and Redis are the disposable stack.
"""
import json
import socket
import tempfile
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from agentscope.message import TextBlock, ToolCallBlock, ToolResultBlock
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatResponse
from sqlalchemy import text

from hakka_gateway.app import create_gateway_app
from hakka_gateway.settings import GatewaySettings
from hakka_service.server import create_service_app
from hakka_service.settings import ServiceSettings

from .conftest import SERVICE_TOKEN, RunningStack
from .sse import events

pytestmark = pytest.mark.integration
ASSISTANT_TOOLS = {"hakka_translate", "hakka_to_chinese", "set_dialect", "search_web", "read_url"}


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class ToolScript(MiddlewareBase):
    """Calls the tools named in `TOOLS [[name, args], ...]`, one per model call, then echoes their results."""

    def __init__(self, log):
        self.log = log

    async def on_model_call(self, agent, input_kwargs, next_handler):
        messages = input_kwargs["messages"]
        last_user = max(i for i, msg in enumerate(messages) if msg.role == "user")
        results = [block for msg in messages[last_user + 1:] for block in msg.get_content_blocks()
                   if isinstance(block, ToolResultBlock)]
        request = messages[last_user].get_text_content() or ""
        self.log.append({"system": messages[0].get_text_content() if messages[0].role == "system" else "",
                         "user_texts": [m.get_text_content() for m in messages if m.role == "user"],
                         "tools": sorted(tool["function"]["name"] for tool in input_kwargs.get("tools") or [])})
        plan = json.loads(request.removeprefix("TOOLS ")) if request.startswith("TOOLS ") else []
        if len(results) < len(plan):
            name, args = plan[len(results)]
            block = ToolCallBlock(id=f"call-{uuid4().hex[:8]}", name=name, input=json.dumps(args, ensure_ascii=False))
            content = [block]
        else:
            outputs = [_output_text(result) for result in results]
            content = [TextBlock(text="回覆：" + " | ".join(outputs) if outputs else "回覆：" + request)]

        async def once():
            yield ChatResponse(content=content, is_last=True)
        return once()


def _output_text(block: ToolResultBlock) -> str:
    output = block.output
    if isinstance(output, str):
        return output
    return "".join(item.text for item in output if isinstance(item, TextBlock))


class Gohakka:
    """A recording stand-in for gohakka Pro: answers `<dialect>:<text>` as the Hakka text."""

    def __init__(self):
        self.requests = []

    def transport(self):
        async def handler(request):
            body = request.content.decode()
            fields = dict(part.split('"\r\n\r\n', 1) for part in body.split('name="')[1:])
            fields = {name: value.split("\r\n", 1)[0] for name, value in fields.items()}
            self.requests.append(fields)
            if fields["targetCode"] == "hak":
                return httpx.Response(200, json={"success": True, "data": {
                    "hak": [f"{fields['dialectCode']}:{fields['text']}"]}})
            return httpx.Response(200, json={"success": True, "data": {"zhTW": f"華:{fields['text']}"}})
        return httpx.MockTransport(handler)


@asynccontextmanager
async def assistant_stack(stack_urls, log, gohakka, **overrides):
    database_url, redis_url = stack_urls

    async def scripted(*_args):
        return [ToolScript(log)]

    with tempfile.TemporaryDirectory(prefix="hakkagpt-v2-workspaces-") as workspace:
        settings = ServiceSettings(
            database_url=database_url, redis_url=redis_url, HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN,
            workspace_dir=workspace, openrouter_api_key="integration-no-network",
            openrouter_base_url="http://127.0.0.1:9/v1", GOHAKKA_PRO_API_KEY="integration-gohakka",
            **overrides)
        service = create_service_app(settings, extra_middlewares=scripted, translate_transport=gohakka.transport())
        gateway = create_gateway_app(
            GatewaySettings(database_url=database_url, HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN),
            service_transport=httpx.ASGITransport(app=service))
        async with service.router.lifespan_context(service), gateway.router.lifespan_context(gateway):
            yield RunningStack(service, gateway)


async def send(client, session_id, message):
    response = await client.post("/api/v2/assistant/text/stream",
                                 json={"request_id": str(uuid4()), "session_id": session_id, "text": message})
    assert response.status_code == 200, response.text
    final = events(response.text)[-1]
    assert final[0] == "final" and final[1]["status"] == "completed", final
    return final[1]["reply"]


def tools(*calls):
    return "TOOLS " + json.dumps([list(call) for call in calls], ensure_ascii=False)


async def test_session_dialect_defaults_to_sixian_and_is_set_by_create_and_update(stack_urls, api_key):
    gohakka, log = Gohakka(), []
    async with assistant_stack(stack_urls, log, gohakka) as running:
        async with running.client(api_key[1], "user-dialect") as client:
            plain = await client.post("/api/v2/assistant/sessions")
            hailu = await client.post("/api/v2/assistant/sessions", json={"dialect": "hailu"})
            assert (plain.status_code, plain.json()["dialect"]) == (201, "sixian")
            assert (hailu.status_code, hailu.json()["dialect"]) == (201, "hailu")
            changed = await client.patch(f"/api/v2/assistant/sessions/{plain.json()['session_id']}",
                                         json={"dialect": "hailu"})
            assert changed.status_code == 200
            assert changed.json() == {"session_id": plain.json()["session_id"], "dialect": "hailu"}
            invalid = await client.patch(f"/api/v2/assistant/sessions/{plain.json()['session_id']}",
                                         json={"dialect": "kejia"})
            assert (invalid.status_code, invalid.json()["error"]) == (422, "invalid_request")
            bad_create = await client.post("/api/v2/assistant/sessions", json={"dialect": "kejia"})
            assert bad_create.status_code == 422
        async with running.client(api_key[1], "user-other") as other:
            stolen = await other.patch(f"/api/v2/assistant/sessions/{hailu.json()['session_id']}",
                                       json={"dialect": "sixian"})
            missing = await other.patch(f"/api/v2/assistant/sessions/{uuid4()}", json={"dialect": "sixian"})
        assert (stolen.status_code, stolen.json()["error"]) == (404, "session_not_found")
        assert missing.status_code == 404


async def test_two_sessions_translate_in_their_own_dialects(stack_urls, api_key):
    gohakka, log = Gohakka(), []
    async with assistant_stack(stack_urls, log, gohakka) as running:
        async with running.client(api_key[1], "user-two") as client:
            sixian = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            hailu = (await client.post("/api/v2/assistant/sessions", json={"dialect": "hailu"})).json()["session_id"]
            ask = tools(("hakka_translate", {"text": "今天天氣很好"}), ("hakka_to_chinese", {"text": "今晡日"}))
            reply_hailu = await send(client, hailu, ask)
            reply_sixian = await send(client, sixian, ask)
    assert reply_hailu == "回覆：客語（海陸）：hailu:今天天氣很好 | 華語：華:今晡日"
    assert reply_sixian == "回覆：客語（四縣）：sixian:今天天氣很好 | 華語：華:今晡日"
    assert [r["dialectCode"] for r in gohakka.requests] == ["hailu", "hailu", "sixian", "sixian"]
    # Each run's prompt names its session's dialect.
    assert "客語腔調：海陸（hailu）" in log[0]["system"] and "客語腔調：四縣（sixian）" in log[-1]["system"]


async def test_dialect_changed_in_conversation_applies_from_the_next_turn(stack_urls, api_key, sync_engine):
    gohakka, log = Gohakka(), []
    async with assistant_stack(stack_urls, log, gohakka) as running:
        async with running.client(api_key[1], "user-switch") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            first = await send(client, session, tools(("set_dialect", {"dialect": "hailu"}),
                                                      ("hakka_translate", {"text": "你好"})))
            second = await send(client, session, tools(("hakka_translate", {"text": "你好"})))
            # The API can set it back, again from the next turn.
            await client.patch(f"/api/v2/assistant/sessions/{session}", json={"dialect": "sixian"})
            third = await send(client, session, tools(("hakka_translate", {"text": "你好"})))
    assert first == "回覆：已設定為海陸腔，從下一則訊息開始生效。 | 客語（四縣）：sixian:你好"
    assert second == "回覆：客語（海陸）：hailu:你好"
    assert third == "回覆：客語（四縣）：sixian:你好"
    with sync_engine.connect() as db:
        assert db.scalar(text("SELECT dialect FROM hakka_session_settings WHERE session_id=:id"),
                         {"id": session}) == "sixian"


async def test_the_model_sees_only_the_assistant_tools_and_answers_without_an_unreachable_ragflow(stack_urls, api_key):
    gohakka, log = Gohakka(), []
    async with assistant_stack(stack_urls, log, gohakka, RAGFLOW_API_KEY="rf-key",
                               RAGFLOW_MCP_URL=f"http://127.0.0.1:{closed_port()}/mcp",
                               ragflow_connect_timeout_seconds=2) as running:
        async with running.client(api_key[1], "user-ragflow") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            reply = await send(client, session, "客家菜包是什麼？")
    assert reply == "回覆：客家菜包是什麼？"
    assert set(log[-1]["tools"]) == ASSISTANT_TOOLS


async def test_a_long_conversation_is_compressed_and_goes_on(stack_urls, api_key):
    gohakka, log = Gohakka(), []
    # A tiny threshold stands in for 200k tokens; the summary model is unreachable here,
    # so the older messages are dropped with a note (the fallback) and the turn still completes.
    async with assistant_stack(stack_urls, log, gohakka, compression_trigger_tokens=1) as running:
        async with running.client(api_key[1], "user-long") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            for turn in ("第一題", "第二題", "第三題"):
                assert await send(client, session, turn) == "回覆：" + turn
    texts = [entry["user_texts"] for entry in log]
    assert "第一題" in texts[0] and "第一題" not in texts[-1][-1]
    assert not any("第一題" in item for item in texts[-1] if item)
    assert texts[-1][-1] == "第三題"
