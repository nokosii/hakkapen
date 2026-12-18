"""Each external service the assistant uses, called for real, including a "nothing found" case.

Request budget per run: gohakka Pro 4, SerpApi 2, Tavily 2, SerpsBot 2, read_url 2 sites,
RAGFlow 1 listing and 2 retrievals.
(read_url: example.com and httpbin.org once each.)
"""
import json
import os
import uuid

import pytest

from hakka_service.assistant_tools import AssistantTools
from hakka_service.ragflow import RagflowTools
from hakka_service.search import GoogleSearch, ProviderCooldowns, ProviderLatencies, ProviderQuotas
from hakka_service.search import SerpApi, Serpent, SerpsBot, Tavily
from hakka_service.settings import ServiceSettings
from hakka_service.translation import HakkaTranslator

from .conftest import require

GOHAKKA_URL = "https://api.gohakka.org/v3/pro/text/translations"
# One nonsense token: Google matches no document (quoted phrases fall back to loose matches).
NO_RESULT_QUERY = "zqxvkwpz7731qhakkaxyzzy"
RAGFLOW_DATASET = "8ef714782e8011f1b01677abf4d4d3da"


def translator():
    return HakkaTranslator(api_key=require("GOHAKKA_PRO_API_KEY")["GOHAKKA_PRO_API_KEY"], url=GOHAKKA_URL,
                           timeout=80)


# --- gohakka Pro ---

async def test_gohakka_translates_into_the_requested_dialects():
    sixian = await translator().to_hakka("今天天氣很好", "sixian")
    hailu = await translator().to_hakka("我吃飽了", "hailu", include_pinyin=True)
    assert sixian.startswith("客語（四縣）：") and len(sixian) > len("客語（四縣）：")
    assert "拼音" not in sixian
    assert hailu.startswith("客語（海陸）：") and "\n拼音：" in hailu


async def test_gohakka_translates_hakka_back_to_mandarin():
    result = await translator().to_chinese("𠊎食飽了", "sixian")
    assert result.startswith("華語：") and len(result) > len("華語：")


async def test_gohakka_with_nothing_to_translate_gives_the_text_back_unchanged():
    assert await translator().to_hakka("？？？", "sixian") == "客語（四縣）：？？？"


# --- search providers, one at a time ---

def single(provider):
    return GoogleSearch(providers=[provider], cooldowns=ProviderCooldowns(), latencies=ProviderLatencies(),
                        quotas=ProviderQuotas())


def providers():
    keys = os.environ
    return {
        "serpapi": lambda: SerpApi(api_key=require("SERPAPI_API_KEY")["SERPAPI_API_KEY"]),
        "tavily": lambda: Tavily(api_key=require("TAVILY_API_KEY")["TAVILY_API_KEY"]),
        "serpsbot": lambda: SerpsBot(api_key=require("SEARCH_API_KEY")["SEARCH_API_KEY"],
                                     api_url=keys.get("SEARCH_API_URL") or SerpsBot.api_url),
    }


SERPSBOT_404 = pytest.mark.xfail(
    reason="SerpsBot's documented v6 organic-search URL answers 404 {'detail': 'Not Found'} (2026-11-18); "
           "search_web fails over past it. Reported to the orchestrator.", strict=False)


@pytest.mark.parametrize("name", ["serpapi", "tavily", pytest.param("serpsbot", marks=SERPSBOT_404)])
async def test_search_provider_finds_results_for_a_real_query(name):
    search = single(providers()[name]())
    try:
        results = await search.search("客家委員會", limit=3)
    finally:
        await search.close()
    assert 1 <= len(results) <= 3
    assert all(item["url"].startswith("http") for item in results)


@pytest.mark.parametrize("name", ["serpapi", pytest.param("serpsbot", marks=SERPSBOT_404)])
async def test_search_provider_with_no_match_finds_nothing_about_the_term(name):
    # Google corrects nonsense into loose matches rather than answering nothing,
    # so "nothing found" means no result is about the term (the empty answer
    # itself is covered by the unit tests).
    search = single(providers()[name]())
    try:
        results = await search.search(NO_RESULT_QUERY, limit=3)
    finally:
        await search.close()
    assert not any(NO_RESULT_QUERY in json.dumps(item, ensure_ascii=False).lower() for item in results)


async def test_tavily_with_no_match_answers_without_failing():
    # Tavily ranks by meaning and may still return loosely related pages.
    search = single(providers()["tavily"]())
    try:
        results = await search.search(NO_RESULT_QUERY, limit=3)
    finally:
        await search.close()
    assert not any(NO_RESULT_QUERY in json.dumps(item, ensure_ascii=False).lower() for item in results)


def test_serpent_is_unproven_without_a_key():
    if not os.environ.get("SERPENT_API_KEY"):
        pytest.skip("UNPROVEN: no Serpent key exists in any environment (Morari has none either)")
    assert Serpent(api_key=os.environ["SERPENT_API_KEY"]).configured()


# --- read_url through the assistant's tool ---

async def read_url_tool():
    settings = ServiceSettings(database_url="postgresql+asyncpg://unused/unused", redis_url="redis://unused",
                               RAGFLOW_MCP_URL="")
    tools = await AssistantTools(settings, engine=None, run_db=None).build("user-e2e", str(uuid.uuid4()), "sixian")
    return next(tool for tool in tools if tool.name == "read_url")


async def test_read_url_reads_a_real_page_and_reports_a_missing_one():
    tool = await read_url_tool()
    page = await tool(url="https://example.com/")
    missing = await tool(url="https://httpbin.org/status/404")
    refused = await tool(url="http://127.0.0.1:8030/internal/sessions")
    assert "Example Domain" in page.content[0].text
    assert missing.content[0].text == "讀取網頁失敗：HTTP 404"
    assert refused.content[0].text.startswith("無法讀取這個網址")


# --- RAGFlow knowledge base ---

async def test_ragflow_retrieves_a_known_term_and_finds_nothing_for_nonsense():
    keys = require("RAGFLOW_MCP_URL", "RAGFLOW_API_KEY")
    ragflow = RagflowTools(url=keys["RAGFLOW_MCP_URL"], api_key=keys["RAGFLOW_API_KEY"], connect_timeout=15,
                           call_timeout=60, retry_seconds=60)
    (retrieval,) = await ragflow.tools()
    assert retrieval.name == "mcp__ragflow__ragflow_retrieval"

    async def ask(question):
        chunks = []
        result = await retrieval(question=question, dataset_ids=[RAGFLOW_DATASET], page_size=3)
        async for chunk in result if hasattr(result, "__aiter__") else _one(result):
            chunks += [block.text for block in chunk.content if hasattr(block, "text")]
        return "".join(chunks)

    found = await ask("客家")
    nothing = await ask("zqxv7731kwpz")
    assert len(found) > 50
    assert len(nothing) < len(found)


async def _one(item):
    yield item
