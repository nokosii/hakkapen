"""The assistant on the real model (OpenRouter google/gemini-3.7-flash) with real tools.

V1's qa_e2e scenarios that do not depend on V1's architecture, rewritten for V2:
Q1 (no pinyin unless asked), Q2/Q3 (pinyin when asked, verbatim from the API),
Q6 (a standing pinyin preference lasts, a one-off does not), 怎麼講/怎麼說
without pinyin and 怎麼念 with it (#10), the
dialect set in conversation from the next turn, web search, "nothing found",
and compression with a real summary. Replies are judged by meaning: only tool
calls, tool arguments and the API's own text are asserted.

Budget per run: about 45 OpenRouter calls, 13 gohakka Pro, 2 searches.
"""
import json
import re
import tempfile
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
import pytest
from agentscope.middleware import MiddlewareBase
from sqlalchemy import text

from hakka_gateway.app import create_gateway_app
from hakka_gateway.settings import GatewaySettings
from hakka_service.compression import TRUNCATED
from hakka_service.server import create_service_app
from hakka_service.settings import ServiceSettings

from ..integration.conftest import SERVICE_TOKEN, RunningStack
from ..integration.sse import events
from .conftest import require

# Tone-mark romanisation (e.g. "ngiˇ hoˋ") and numeric tone marks (e.g. "fud5"), as V1's QA.
ROMANISATION = re.compile(r"[a-zA-Z]{2,}[ˊˇˋ+]|[a-zA-Z]{2,}\d")


class ToolCalls(MiddlewareBase):
    """Records the tool calls of each run; never changes them."""

    def __init__(self, log):
        self.log = log

    async def on_acting(self, agent, input_kwargs, next_handler):
        call = input_kwargs["tool_call"]
        self.log.append((call.name, json.loads(call.input or "{}")))
        async for item in next_handler(**input_kwargs):
            yield item


class RecordingTransport(httpx.AsyncBaseTransport):
    """The real network, with each gohakka Pro request's form fields and the API's pinyin recorded."""

    def __init__(self, log):
        self.log, self.inner = log, httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request):
        body = request.read().decode()
        fields = {part.split('"', 1)[0]: part.split("\r\n\r\n", 1)[1].split("\r\n", 1)[0]
                  for part in body.split('name="')[1:]}
        response = await self.inner.handle_async_request(request)
        await response.aread()
        try:
            fields["pinyin"] = (response.json().get("data") or {}).get("pinyin") or []
        except ValueError:
            fields["pinyin"] = []
        self.log.append(fields)
        return response


@asynccontextmanager
async def real_stack(stack_urls, calls, translations, **overrides):
    require("HAKKAGPT_SERVICE_OPENROUTER_API_KEY", "GOHAKKA_PRO_API_KEY")
    database_url, redis_url = stack_urls

    async def observe(*_args):
        return [ToolCalls(calls)]

    with tempfile.TemporaryDirectory(prefix="hakkagpt-v2-e2e-") as workspace:
        settings = ServiceSettings(database_url=database_url, redis_url=redis_url, workspace_dir=workspace,
                                   HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN, **overrides)
        assert settings.openrouter_model == "google/gemini-3.7-flash"
        assert settings.openrouter_base_url == "https://openrouter.ai/api/v1"
        service = create_service_app(settings, extra_middlewares=observe,
                                     translate_transport=RecordingTransport(translations))
        gateway = create_gateway_app(
            GatewaySettings(database_url=database_url, HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN),
            service_transport=httpx.ASGITransport(app=service))
        async with service.router.lifespan_context(service), gateway.router.lifespan_context(gateway):
            yield RunningStack(service, gateway)


async def ask(client, session_id, message):
    response = await client.post("/api/v2/assistant/text/stream", timeout=180,
                                 json={"request_id": str(uuid4()), "session_id": session_id, "text": message})
    final = events(response.text)[-1]
    assert final[0] == "final" and final[1]["status"] == "completed", final
    return final[1]["reply"]


def translate_calls(calls):
    return [args for name, args in calls if name == "hakka_translate"]


@pytest.fixture
def logs():
    return [], []


async def test_q1_hakka_answer_without_a_pinyin_request_has_no_pinyin(stack_urls, api_key, logs):
    calls, translations = logs
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], "e2e-q1") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            reply = await ask(client, session, "請用四縣腔客語回答：今天天氣很好。")
    assert translate_calls(calls), calls
    assert all(args.get("include_pinyin", False) is False for args in translate_calls(calls))
    assert {fields["dialectCode"] for fields in translations} == {"sixian"}
    assert "拼音" not in reply and ROMANISATION.findall(reply) == [], reply


async def test_q2_q3_explicit_pinyin_request_shows_the_api_pinyin_verbatim(stack_urls, api_key, logs):
    calls, translations = logs
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], "e2e-q2") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            reply = await ask(client, session, "請把『今天天氣很好』翻成客語，並附拼音。")
    assert any(args.get("include_pinyin") is True for args in translate_calls(calls)), calls
    assert_api_pinyin_verbatim(translations, reply)


def assert_api_pinyin_verbatim(translations, reply):
    """Q3: every API pinyin fragment reaches the reply, and no romanisation the API never gave."""
    api_pinyin = [fragment for fields in translations for segment in fields["pinyin"] for fragment in segment.split()]
    assert api_pinyin, translations
    for fragment in api_pinyin:
        assert fragment in reply, (fragment, reply)
    assert [token for token in ROMANISATION.findall(reply)
            if not any(token in fragment for fragment in api_pinyin)] == [], reply


def pinyin_flags(calls, start=0):
    return [args.get("include_pinyin", False) for name, args in calls[start:] if name == "hakka_translate"]


async def test_q6_standing_pinyin_preference_lasts_until_withdrawn(stack_urls, api_key, logs):
    calls, translations = logs
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], "e2e-q6-standing") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            await ask(client, session, "之後都附拼音。")
            mark = len(calls)
            second = await ask(client, session, "請用客語回答：今天天氣很好。")
            assert True in pinyin_flags(calls, mark) and ROMANISATION.findall(second), (calls, second)
            await ask(client, session, "之後不要再附拼音。")
            mark = len(calls)
            fourth = await ask(client, session, "請用客語回答：明天要去學校。")
    flags = pinyin_flags(calls, mark)
    assert flags and True not in flags, calls
    assert ROMANISATION.findall(fourth) == [], fourth


async def test_q6_one_off_pinyin_request_does_not_carry_over(stack_urls, api_key, logs):
    calls, translations = logs
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], "e2e-q6-oneoff") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            await ask(client, session, "請把『今天天氣很好』翻成客語，並附拼音。")
            assert True in pinyin_flags(calls), calls
            mark = len(calls)
            second = await ask(client, session, "請用客語回答：明天要去學校。")
    flags = pinyin_flags(calls, mark)
    assert flags and True not in flags, calls
    assert ROMANISATION.findall(second) == [], second


async def ask_once(stack_urls, api_key, calls, translations, user_id, question):
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], user_id) as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            return await ask(client, session, question)


@pytest.mark.parametrize("question", ["「今天天氣很好」用四縣客語怎麼講？", "「今天天氣很好」用客語怎麼說？"])
async def test_how_to_say_is_a_translation_without_pinyin(stack_urls, api_key, logs, question):
    """怎麼講/怎麼說 ask for the Hakka words, not their pronunciation (#10, ADR-0008)."""
    calls, translations = logs
    reply = await ask_once(stack_urls, api_key, calls, translations, "e2e-how-to-say", question)
    flags = pinyin_flags(calls)
    assert flags and True not in flags, calls
    assert ROMANISATION.findall(reply) == [], reply


async def test_how_to_read_shows_the_api_pinyin_verbatim(stack_urls, api_key, logs):
    """怎麼念 asks for the pronunciation: the API's pinyin, and only it (#10, ADR-0008)."""
    calls, translations = logs
    reply = await ask_once(stack_urls, api_key, calls, translations, "e2e-how-to-read", "「今天天氣很好」用客語怎麼念？")
    assert True in pinyin_flags(calls), calls
    assert_api_pinyin_verbatim(translations, reply)


async def test_dialect_set_in_conversation_is_used_from_the_next_turn(stack_urls, api_key, sync_engine, logs):
    calls, translations = logs
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], "e2e-dialect") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            await ask(client, session, "之後請都用海陸腔。")
            assert ("set_dialect", {"dialect": "hailu"}) in calls, calls
            with sync_engine.connect() as db:
                assert db.scalar(text("SELECT dialect FROM hakka_session_settings WHERE session_id=:id"),
                                 {"id": session}) == "hailu"
            translations.clear()
            reply = await ask(client, session, "請把『我吃飽了』翻成客語。")
    assert translations and {fields["dialectCode"] for fields in translations} == {"hailu"}, translations
    assert reply.strip(), reply


async def test_web_search_answers_a_current_question(stack_urls, api_key, logs):
    calls, translations = logs
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], "e2e-search") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            reply = await ask(client, session, "請上網搜尋：客家委員會的官方網站網址是什麼？")
    assert any(name == "search_web" for name, _ in calls), calls
    assert "hakka.gov.tw" in reply, reply


async def test_nothing_found_is_said_instead_of_guessed(stack_urls, api_key, logs):
    calls, translations = logs
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="") as running:
        async with running.client(api_key[1], "e2e-nothing") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            reply = await ask(client, session, "請上網查「zqxv7731 kwpz 客家古文獻第九卷」這本書的作者是誰？")
    assert any(name == "search_web" for name, _ in calls), calls
    assert any(word in reply for word in ("沒有找到", "找不到", "查無", "沒有相關", "無法找到", "未找到")), reply


async def test_compression_summarises_with_the_real_model_and_the_conversation_goes_on(
        stack_urls, api_key, sync_engine, logs):
    calls, translations = logs
    # A tiny threshold stands in for 200k tokens so three short turns trigger it.
    async with real_stack(stack_urls, calls, translations, RAGFLOW_MCP_URL="",
                          compression_trigger_tokens=1) as running:
        async with running.client(api_key[1], "e2e-compress") as client:
            session = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
            await ask(client, session, "請記住：我的名字叫阿明。這句只要回答好。")
            await ask(client, session, "我喜歡吃客家粄條。這句只要回答好。")
            reply = await ask(client, session, "我叫什麼名字？")
    with sync_engine.connect() as db:
        payload = db.scalar(text("SELECT payload FROM sessions WHERE id=:id"), {"id": session})
    stored = json.dumps(payload, ensure_ascii=False)
    assert "Task Overview" in stored and TRUNCATED not in stored, stored[:2000]
    assert "阿明" in reply, reply
