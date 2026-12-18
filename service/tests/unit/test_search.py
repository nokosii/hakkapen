"""search_web ordering, cooldown, quota and failover (Morari's search, ported for #10).

Providers answer through an httpx MockTransport; every provider's request and
response shape follows its documentation (see hakka_service/search.py).
"""
import logging
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from hakka_service.search import (
    GoogleSearch, ProviderCooldowns, ProviderLatencies, ProviderQuotas, SearchQueryRejected, SearchUnavailable,
    SerpApi, Serpent, SerpsBot, Tavily, UrlRefused, require_public_url,
)

SERPSBOT_URL = "https://api.serpsbot.com/v6/google/organic-search"
NAMES = ("serpapi", "serpent", "tavily", "serpsbot")


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def all_providers(**keys):
    return [
        SerpApi(api_key=keys.get("serpapi", "sa-key")),
        Serpent(api_key=keys.get("serpent", "sp-key")),
        Tavily(api_key=keys.get("tavily", "tv-key")),
        SerpsBot(api_key=keys.get("serpsbot", "sb-key"), api_url=SERPSBOT_URL),
    ]


def ok_body(name):
    return {
        "serpapi": {"organic_results": [{"title": "A", "link": "https://a.test", "snippet": "S"}]},
        "serpent": {"results": {"organic": [{"title": "A", "url": "https://a.test", "snippet": "S"}]}},
        "tavily": {"results": [{"title": "A", "url": "https://a.test", "content": "S"}]},
        "serpsbot": {"data": {"organic": [{"title": "A", "url": "https://a.test", "snippet": "S"}]}},
    }[name]


def provider_of(request):
    return {"serpapi.com": "serpapi", "apiserpent.com": "serpent", "api.tavily.com": "tavily",
            "api.serpsbot.com": "serpsbot"}[request.url.host]


def scripted(outcomes, calls, *, clock=None, seconds=None):
    """Answer each provider with a status, an exception or success; advance ``clock`` by ``seconds``."""

    async def handler(request):
        name = provider_of(request)
        calls.append(name)
        if clock is not None:
            clock.now += (seconds or {}).get(name, 1.0)
        outcome = outcomes.get(name, 200)
        if isinstance(outcome, Exception):
            raise outcome
        if isinstance(outcome, tuple):
            return httpx.Response(outcome[0], json=outcome[1])
        if outcome == 200:
            return httpx.Response(200, json=ok_body(name))
        return httpx.Response(outcome, json={"error": "nope"})
    return handler


async def make_search(handler, providers=None, *, cooldowns=None, latencies=None, quotas=None, cooldown_seconds=300.0):
    search = GoogleSearch(
        providers=all_providers() if providers is None else providers, cooldown_seconds=cooldown_seconds,
        cooldowns=cooldowns or ProviderCooldowns(clock=Clock()), latencies=latencies or ProviderLatencies(clock=Clock()),
        quotas=quotas or ProviderQuotas(clock=Clock()))
    await search.client.aclose()
    search.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return search


# --- request and response shapes ---

async def test_each_provider_sends_its_documented_request_and_parses_its_results():
    seen = {}

    async def handler(request):
        name = provider_of(request)
        seen[name] = request
        return httpx.Response(200, json=ok_body(name))

    for provider in all_providers():
        search = await make_search(handler, [provider])
        assert await search.search("客家 米食", limit=3) == [{"title": "A", "url": "https://a.test", "snippet": "S"}]
    serpapi = parse_qs(urlsplit(str(seen["serpapi"].url)).query)
    assert serpapi["engine"] == ["google"] and serpapi["q"] == ["客家 米食"] and serpapi["api_key"] == ["sa-key"]
    assert seen["serpent"].headers["X-API-Key"] == "sp-key"
    assert seen["tavily"].headers["Authorization"] == "Bearer tv-key"
    assert seen["serpsbot"].headers["X-API-KEY"] == "sb-key" and seen["serpsbot"].method == "POST"


async def test_no_results_is_a_success_not_a_failover():
    calls = []
    search = await make_search(scripted({"serpapi": (200, {"search_metadata": {"status": "Success"}})}, calls))
    assert await search.search("zzqx-nothing") == []
    assert calls == ["serpapi"]


# --- ordering ---

async def test_unmeasured_providers_go_first_in_base_order_then_fastest_average_first():
    clock, calls = Clock(), []
    latencies = ProviderLatencies(clock=clock)
    latencies.record("serpapi", 9.0)
    latencies.record("tavily", 2.0)
    search = await make_search(scripted({n: 503 for n in NAMES}, calls), latencies=latencies)
    with pytest.raises(SearchUnavailable):
        await search.search("q")
    assert calls == ["serpent", "serpsbot", "tavily", "serpapi"]


async def test_measured_successes_reorder_later_searches_fastest_first():
    clock, calls = Clock(), []
    latencies = ProviderLatencies(clock=clock)
    seconds = {"serpapi": 5.0, "serpent": 1.0, "tavily": 3.0, "serpsbot": 2.0}
    handler = scripted({}, calls, clock=clock, seconds=seconds)
    # Measure each provider once by making the ones before it fail.
    for index, name in enumerate(NAMES):
        search = await make_search(handler, all_providers(**{other: "" for other in NAMES[:index]}),
                                   latencies=latencies)
        await search.search("q")
    calls.clear()
    search = await make_search(scripted({n: 503 for n in NAMES}, calls), latencies=latencies)
    with pytest.raises(SearchUnavailable):
        await search.search("q")
    assert calls == ["serpent", "serpsbot", "tavily", "serpapi"]


# --- cooldown ---

async def test_a_failed_provider_cools_down_is_skipped_then_tried_again_after_the_cooldown():
    clock, calls = Clock(), []
    cooldowns = ProviderCooldowns(clock=clock)
    outcomes = {"serpapi": 503}
    search = await make_search(scripted(outcomes, calls), cooldowns=cooldowns, cooldown_seconds=300)
    assert await search.search("q")
    assert calls == ["serpapi", "serpent"] and cooldowns.is_cooling("serpapi")

    calls.clear()
    await search.search("q")
    # serpapi is cooling; still-unmeasured tavily now goes before measured serpent.
    assert calls == ["tavily"]

    clock.now += 301
    outcomes.clear()
    calls.clear()
    await search.search("q")
    assert calls == ["serpapi"] and not cooldowns.is_cooling("serpapi")


@pytest.mark.parametrize("failure", [500, 429, 401, httpx.ConnectError("refused"), httpx.ReadTimeout("slow")])
async def test_failures_fail_over_to_the_next_provider(failure):
    calls = []
    search = await make_search(scripted({"serpapi": failure}, calls))
    assert await search.search("q")
    assert calls == ["serpapi", "serpent"]


async def test_when_every_provider_is_cooling_they_are_still_tried():
    clock, calls = Clock(), []
    cooldowns = ProviderCooldowns(clock=clock)
    for name in NAMES:
        cooldowns.fail(name, 300)
    search = await make_search(scripted({"serpapi": 503}, calls), cooldowns=cooldowns)
    assert await search.search("q")
    assert calls == ["serpapi", "serpent"]


async def test_a_rejected_query_stops_without_failover_or_cooldown():
    calls = []
    cooldowns = ProviderCooldowns(clock=Clock())
    search = await make_search(scripted({"serpapi": 400}, calls), cooldowns=cooldowns)
    with pytest.raises(SearchQueryRejected):
        await search.search("q")
    assert calls == ["serpapi"] and not cooldowns.is_cooling("serpapi")


async def test_providers_without_a_key_are_skipped_and_all_failed_names_each_reason_without_keys(caplog):
    calls = []
    search = await make_search(scripted({"serpapi": 503, "tavily": httpx.ConnectError("x"), "serpsbot": 500}, calls),
                               all_providers(serpent=""))
    with caplog.at_level(logging.INFO), pytest.raises(SearchUnavailable) as error:
        await search.search("secret user words")
    assert calls == ["serpapi", "tavily", "serpsbot"]
    message = str(error.value)
    assert "serpent: not configured" in message and "tavily: connection failed" in message
    for secret in ("sa-key", "tv-key", "sb-key", "secret user words"):
        assert secret not in caplog.text and secret not in message


# --- quota ---

async def test_documented_quota_response_disables_the_provider_without_cooldown():
    clock, calls = Clock(), []
    quotas, cooldowns = ProviderQuotas(clock=clock), ProviderCooldowns(clock=clock)
    search = await make_search(scripted({"serpent": (402, {"code": "insufficient_credits"})}, calls),
                               all_providers(serpapi=""), quotas=quotas, cooldowns=cooldowns)
    assert await search.search("q")
    assert calls == ["serpent", "tavily"]
    assert quotas.is_disabled("serpent") and not cooldowns.is_cooling("serpent")
    calls.clear()
    await search.search("q")
    # Disabled serpent is not tried; unmeasured serpsbot goes before measured tavily.
    assert calls == ["serpsbot"]


# --- read_url ---

@pytest.mark.parametrize("url", ["http://127.0.0.1:8030/internal/sessions", "http://10.0.0.5/", "http://[::1]/",
                                 "http://169.254.169.254/latest/meta-data", "file:///etc/passwd", "ftp://a.test/x"])
async def test_read_url_refuses_non_public_targets(url):
    with pytest.raises(UrlRefused):
        await require_public_url(url)


class Peer:
    """Stands in for the connection's network stream: reports the address really connected to."""

    def __init__(self, address):
        self.address = address

    def get_extra_info(self, name):
        return (self.address, 443) if name == "server_addr" else None


def page(*args, peer="93.184.216.34", **kwargs):
    return httpx.Response(*args, extensions={"network_stream": Peer(peer)}, **kwargs)


@pytest.fixture
def names_resolve_public(monkeypatch):
    async def public(_url):
        return None
    monkeypatch.setattr("hakka_service.search.require_public_url", public)


async def test_read_url_does_not_follow_a_redirect_to_a_private_address(monkeypatch):
    async def public(url):
        if "127.0.0.1" in url:
            raise UrlRefused("the URL points to a non-public address")
    monkeypatch.setattr("hakka_service.search.require_public_url", public)

    async def handler(request):
        return page(302, headers={"Location": "http://127.0.0.1:8030/internal"})
    search = await make_search(handler)
    with pytest.raises(UrlRefused):
        await search.read_url("https://example.test/")


async def test_read_url_refuses_a_name_that_connects_to_a_private_address(names_resolve_public):
    # DNS rebinding: the name looked public when checked, the connection went inside.
    async def handler(request):
        return page(200, text="<p>internal</p>", peer="10.0.0.7")
    search = await make_search(handler)
    with pytest.raises(UrlRefused):
        await search.read_url("https://rebind.example.test/")


async def test_read_url_refuses_when_the_connected_address_is_unknown(names_resolve_public):
    async def handler(request):
        return httpx.Response(200, text="<p>x</p>")
    search = await make_search(handler)
    with pytest.raises(UrlRefused):
        await search.read_url("https://example.test/")


async def test_read_url_returns_visible_text_only(names_resolve_public):
    async def handler(request):
        return page(200, text="<html><script>x()</script><p>客家 菜包</p><style>p{}</style></html>")
    search = await make_search(handler)
    assert await search.read_url("https://example.test/", max_chars=100) == "客家 菜包"


async def test_read_url_reads_at_most_the_page_byte_limit(names_resolve_public, monkeypatch):
    monkeypatch.setattr("hakka_service.search.MAX_PAGE_BYTES", 10)
    async def handler(request):
        return page(200, content=b"<p>" + b"a" * 100 + b"</p>")
    search = await make_search(handler)
    assert await search.read_url("https://example.test/") == "a" * 7


async def test_read_url_reports_an_error_status(names_resolve_public):
    async def handler(request):
        return page(404, text="missing")
    search = await make_search(handler)
    with pytest.raises(httpx.HTTPStatusError) as error:
        await search.read_url("https://example.test/missing")
    assert error.value.response.status_code == 404


async def test_read_url_follows_a_redirect_to_a_public_page(names_resolve_public):
    async def handler(request):
        if request.url.path == "/old":
            return page(301, headers={"Location": "https://example.test/new"})
        return page(200, text="<p>新頁面</p>")
    search = await make_search(handler)
    assert await search.read_url("https://example.test/old") == "新頁面"


async def test_read_url_tool_answers_a_fixed_text_for_an_error_status(monkeypatch, names_resolve_public):
    from hakka_service import assistant_tools
    from hakka_service.settings import ServiceSettings

    async def handler(request):
        return page(404, text="missing")
    original = assistant_tools.AssistantTools.search

    def mocked(self):
        search = original(self)
        search.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return search
    monkeypatch.setattr(assistant_tools.AssistantTools, "search", mocked)
    settings = ServiceSettings(database_url="postgresql+asyncpg://unused/unused", redis_url="redis://unused",
                               RAGFLOW_MCP_URL="")
    tools = await assistant_tools.AssistantTools(settings, engine=None, run_db=None).build("u", "s", "sixian")
    read_url = next(tool for tool in tools if tool.name == "read_url")
    result = await read_url(url="https://example.test/missing")
    assert result.content[0].text == "讀取網頁失敗：HTTP 404"
