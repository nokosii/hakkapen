"""search_web and read_url, ported from Morari agent/tools/search.py (Morari 0abb7346).

Unchanged apart from three points: Bright Data is left out (V2-TOOLS lists
SerpApi, Serpent, Tavily and SerpsBot), logs are V2's JSON events instead of
AgentScope's logger, and read_url keeps V1's result cap. Providers are tried
fastest first by their recent successes; a failing one cools down, an
out-of-quota one is disabled until its quota is seen again.
"""
from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
import ipaddress
import logging
import time
from typing import Any, ClassVar
from urllib.parse import urlencode

from bs4 import BeautifulSoup
import httpx

logger = logging.getLogger("hakka.search")

# Failing over is safe because search is read-only. Only a rejected query stops
# the chain: the next provider would reject the same query.
REJECTED_STATUSES = frozenset({400, 422})


class SearchQueryRejected(Exception):
    """A provider refused the query itself; another provider would too."""


class SearchUnavailable(Exception):
    """Every search provider failed or none is configured."""


class _BadResponse(Exception):
    pass


class ProviderCooldowns:
    """Shared across search_web calls so a broken provider is not waited on each time."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._until: dict[str, float] = {}

    def fail(self, name: str, seconds: float) -> None:
        self._until[name] = self._clock() + seconds

    def succeed(self, name: str) -> None:
        self._until.pop(name, None)

    def is_cooling(self, name: str) -> bool:
        return self._until.get(name, 0.0) > self._clock()


class ProviderLatencies:
    """How long each provider's recent successful searches took."""

    WINDOW = 10

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._seconds: dict[str, deque[float]] = {}

    def record(self, name: str, seconds: float) -> None:
        self._seconds.setdefault(name, deque(maxlen=self.WINDOW)).append(seconds)

    def average(self, name: str) -> float | None:
        seconds = self._seconds.get(name)
        return sum(seconds) / len(seconds) if seconds else None

    def count(self, name: str) -> int:
        return len(self._seconds.get(name, ()))

    def ranked(self, providers: Sequence[SearchProvider]) -> list[SearchProvider]:
        """Unmeasured providers first in their given order, then fastest first."""
        unmeasured = [p for p in providers if self.average(p.name) is None]
        measured = [p for p in providers if self.average(p.name) is not None]
        return unmeasured + sorted(measured, key=lambda p: self.average(p.name))


class ProviderQuotas:
    """Providers whose quota ran out, kept apart from the failure cooldown.

    Each disabled provider has a time at which its recovery is next checked;
    ``due`` claims that check so concurrent searches do not repeat it.
    """

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._check_at: dict[str, float] = {}

    def exhaust(self, provider: SearchProvider) -> float:
        check_at = provider.quota_check_at(self.clock())
        self._check_at[provider.name] = check_at
        return check_at

    def is_disabled(self, name: str) -> bool:
        return name in self._check_at

    def due(self, provider: SearchProvider) -> bool:
        now = self.clock()
        if self._check_at.get(provider.name, float("inf")) > now:
            return False
        self._check_at[provider.name] = provider.quota_check_at(now)
        return True

    def next_check(self, name: str) -> float:
        return self._check_at[name]

    def restore(self, name: str) -> None:
        self._check_at.pop(name, None)


_SHARED_COOLDOWNS = ProviderCooldowns()
_SHARED_LATENCIES = ProviderLatencies()
_SHARED_QUOTAS = ProviderQuotas()

HOUR = 3600.0
DAY = 24 * HOUR


def _next_month_start(now: float) -> float:
    today = datetime.fromtimestamp(now, timezone.utc)
    year, month = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    return datetime(year, month, 1, tzinfo=timezone.utc).timestamp()


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _error_text(response: httpx.Response, key: str) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    value = data.get(key) if isinstance(data, dict) else None
    return value if isinstance(value, str) else ""


class _RedactQueryKey(logging.Filter):
    """httpx logs each request URL, and SerpApi's key travels in the query."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                arg.copy_set_param("api_key", "[redacted]")
                if isinstance(arg, httpx.URL) and "api_key" in arg.params
                else arg
                for arg in record.args
            )
        return True


logging.getLogger("httpx").addFilter(_RedactQueryKey())
# httpx logs every request URL at INFO; search URLs carry the user's query,
# and V2 never logs user text.
logging.getLogger("httpx").setLevel(logging.WARNING)


def _items(value: Any) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise _BadResponse
    return value


def _result(item: dict, url: str, snippet: str) -> dict[str, str]:
    result = {
        "title": item.get("title"),
        "url": item.get(url),
        "snippet": item.get(snippet),
    }
    for key in ("title", "snippet"):
        if result[key] is None:
            result[key] = ""
    # A result without a link, or with non-text fields, is not a result.
    if not result["url"] or not all(isinstance(value, str) for value in result.values()):
        raise _BadResponse
    return result


@dataclass(frozen=True)
class SearchProvider:
    name: ClassVar[str]
    api_key: str = field(repr=False)
    timeout: float = 15.0

    def configured(self) -> bool:
        return bool(self.api_key)

    async def send(self, client: httpx.AsyncClient, query: str, limit: int) -> httpx.Response:
        raise NotImplementedError

    def parse(self, data: Any) -> list[dict[str, str]]:
        raise NotImplementedError

    def quota_exhausted(self, response: httpx.Response) -> bool:
        """Only a response the provider's docs say means "out of quota" counts."""
        return False

    def quota_check_at(self, now: float) -> float:
        """When a quota-disabled provider is next checked for recovery."""
        return now + DAY

    # Without a quota API, recovery is checked by trying one real search.
    has_quota_api: ClassVar[bool] = False

    async def quota_recovered(self, client: httpx.AsyncClient) -> bool:
        raise NotImplementedError


@dataclass(frozen=True)
class SerpApi(SearchProvider):
    name: ClassVar[str] = "serpapi"
    has_quota_api: ClassVar[bool] = True
    api_url: str = "https://serpapi.com/search.json"
    account_url: str = "https://serpapi.com/account.json"

    async def send(self, client, query, limit):
        # SerpApi documents only the api_key query parameter for authentication.
        return await client.get(
            self.api_url,
            timeout=self.timeout,
            params={"engine": "google", "q": query, "api_key": self.api_key},
        )

    def parse(self, data):
        # No results is still a success: status Success with an error message
        # in place of organic_results.
        if "organic_results" not in data and data["search_metadata"]["status"] == "Success":
            return []
        return [_result(item, "link", "snippet") for item in _items(data["organic_results"])]

    def quota_exhausted(self, response):
        # HTTP 429 is both the hourly throughput limit and "Your account has
        # run out of searches."; only the latter message means no quota
        # (https://serpapi.com/api-status-and-error-codes).
        return response.status_code == 429 and "run out of searches" in _error_text(response, "error")

    def quota_check_at(self, now):
        return now + HOUR

    async def quota_recovered(self, client):
        # The Account API is free and not counted toward the monthly quota
        # (https://serpapi.com/account-api).
        response = await client.get(self.account_url, timeout=self.timeout, params={"api_key": self.api_key})
        response.raise_for_status()
        left = response.json()["total_searches_left"]
        if not _is_count(left):
            raise _BadResponse
        return left > 0


@dataclass(frozen=True)
class Serpent(SearchProvider):
    name: ClassVar[str] = "serpent"
    api_url: str = "https://apiserpent.com/api/search"

    async def send(self, client, query, limit):
        return await client.get(
            self.api_url,
            timeout=self.timeout,
            headers={"X-API-Key": self.api_key},
            params={"q": query, "engine": "google"},
        )

    def parse(self, data):
        return [_result(item, "url", "snippet") for item in _items(data["results"]["organic"])]

    def quota_exhausted(self, response):
        # HTTP 402 insufficient_credits: "No credits and no free calls left"
        # (https://apiserpent.com/docs, Error Codes). There is no balance API,
        # so a disabled Serpent tries a real search again a day later.
        return response.status_code == 402 and _error_text(response, "code") == "insufficient_credits"


@dataclass(frozen=True)
class Tavily(SearchProvider):
    name: ClassVar[str] = "tavily"
    has_quota_api: ClassVar[bool] = True
    api_url: str = "https://api.tavily.com/search"
    usage_url: str = "https://api.tavily.com/usage"

    async def send(self, client, query, limit):
        return await client.post(
            self.api_url,
            timeout=self.timeout,
            headers={"Authorization": f"Bearer {self.api_key}"},
            # Tavily accepts 0-20 results per request.
            json={"query": query, "max_results": max(0, min(limit, 20))},
        )

    def parse(self, data):
        return [_result(item, "url", "content") for item in _items(data["results"])]

    def quota_exhausted(self, response):
        # 432 "Key limit or Plan Limit exceeded", 433 "PayGo limit exceeded"
        # (https://docs.tavily.com/documentation/api-reference/endpoint/search).
        return response.status_code in (432, 433)

    def quota_check_at(self, now):
        return now + HOUR

    async def quota_recovered(self, client):
        # https://docs.tavily.com/documentation/api-reference/endpoint/usage:
        # key.limit is null when the key is unlimited.
        response = await client.get(
            self.usage_url, timeout=self.timeout, headers={"Authorization": f"Bearer {self.api_key}"}
        )
        response.raise_for_status()
        data = response.json()
        key, account = data["key"], data["account"]

        def below(usage, limit):
            if not _is_count(usage) or not _is_count(limit):
                raise _BadResponse
            return usage < limit

        key_ok = key["limit"] is None or below(key["usage"], key["limit"])
        plan_ok = below(account["plan_usage"], account["plan_limit"])
        paygo_ok = (
            account.get("paygo_limit") is not None
            and below(account.get("paygo_usage"), account["paygo_limit"])
        )
        return key_ok and (plan_ok or paygo_ok)


@dataclass(frozen=True)
class SerpsBot(SearchProvider):
    name: ClassVar[str] = "serpsbot"
    api_url: str = "https://api.serpsbot.com/v6/google/organic-search"

    async def send(self, client, query, limit):
        # SerpsBot expects the API key in the X-API-KEY header on a POST request,
        # not a SerpAPI-style api_key query param, and nests results under data.organic.
        return await client.post(
            self.api_url,
            timeout=self.timeout,
            headers={
                "X-API-KEY": self.api_key,
                "Content-Type": "application/json",
            },
            json={"query": query, "page": 1},
        )

    def parse(self, data):
        return [_result(item, "url", "snippet") for item in _items(data["data"]["organic"])]

    # The docs list only 401 and 403 errors and no out-of-quota response, so a
    # failure only cools down (https://docs.serpsbot.com).


def _status_reason(status: int) -> str:
    if status >= 500:
        return f"server error (HTTP {status})"
    if status == 429:
        return "rate limited (HTTP 429)"
    if status in (401, 403):
        return f"authentication failed (HTTP {status})"
    if status == 402:
        return "payment required (HTTP 402)"
    if status == 404:
        return "not found (HTTP 404)"
    return f"unexpected status (HTTP {status})"


class GoogleSearch:
    def __init__(
        self,
        *,
        providers: Sequence[SearchProvider] = (),
        cooldown_seconds: float = 300.0,
        cooldowns: ProviderCooldowns | None = None,
        latencies: ProviderLatencies | None = None,
        quotas: ProviderQuotas | None = None,
    ) -> None:
        self.providers = list(providers)
        self.cooldown_seconds = cooldown_seconds
        self.cooldowns = _SHARED_COOLDOWNS if cooldowns is None else cooldowns
        self.latencies = _SHARED_LATENCIES if latencies is None else latencies
        self.quotas = _SHARED_QUOTAS if quotas is None else quotas
        self.client = httpx.AsyncClient(timeout=20.0)

    async def close(self) -> None:
        await self.client.aclose()

    async def search(self, query: str, limit: int = 5) -> list[dict[str, str]]:
        """Try providers fastest first, skipping cooling ones unless every one is cooling.

        Quota-disabled providers are not tried until they recover; one without a
        quota API gets a single real search first once its retry time comes.
        """
        reasons = {p.name: "not configured" for p in self.providers if not p.configured()}
        configured = [p for p in self.providers if p.configured()]
        checks = [p for p in configured if p.has_quota_api and self.quotas.due(p)]
        await asyncio.gather(*(self._check_quota(p) for p in checks))
        # Claim one trial per search, so a claimed retry is never left untried.
        probe = next((p for p in configured if not p.has_quota_api and self.quotas.due(p)), None)
        if probe is not None:
            logger.info("search_quota_retry_due", extra={"provider": probe.name})
        enabled = [p for p in configured if not self.quotas.is_disabled(p.name)]
        for provider in configured:
            if provider not in enabled:
                reasons[provider.name] = "quota exhausted"
        ready = [p for p in enabled if not self.cooldowns.is_cooling(p.name)]
        for provider in enabled:
            if provider not in ready:
                reasons[provider.name] = "cooling down"
        order = self.latencies.ranked(ready or enabled)
        for provider in order if probe is None else [probe, *order]:
            started = self.latencies.clock()
            try:
                results = await self._ask(provider, query, limit)
            except _QuotaExhausted as failure:
                reasons[provider.name] = failure.reason
                check_at = self.quotas.exhaust(provider)
                logger.warning("search_quota_exhausted", extra={
                    "provider": provider.name, "reason": failure.reason, "next_check": _utc(check_at)})
                continue
            except _ProviderFailed as failure:
                # Only a quota response keeps a provider disabled.
                self._restore_probe(provider, probe)
                reasons[provider.name] = failure.reason
                self.cooldowns.fail(provider.name, self.cooldown_seconds)
                logger.warning("search_provider_failed", extra={"provider": provider.name, "reason": failure.reason})
                continue
            except SearchQueryRejected:
                self._restore_probe(provider, probe)
                raise
            self._restore_probe(provider, probe)
            self.latencies.record(provider.name, self.latencies.clock() - started)
            self.cooldowns.succeed(provider.name)
            logger.info("search_answered", extra={
                "provider": provider.name, "average_seconds": round(self.latencies.average(provider.name), 3),
                "successes": self.latencies.count(provider.name)})
            return results
        summary = "; ".join(f"{p.name}: {reasons[p.name]}" for p in self.providers)
        logger.warning("search_unavailable", extra={"reasons": summary})
        raise SearchUnavailable(f"All search providers failed ({summary})")

    def _restore_probe(self, provider: SearchProvider, probe: SearchProvider | None) -> None:
        if provider is probe:
            self.quotas.restore(provider.name)
            logger.info("search_quota_recovered", extra={"provider": provider.name})

    async def _check_quota(self, provider: SearchProvider) -> None:
        try:
            # The same total limit as a search, so a slow check cannot hold it up longer.
            async with asyncio.timeout(provider.timeout):
                recovered = await provider.quota_recovered(self.client)
        except (TimeoutError, httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, _BadResponse) as error:
            logger.warning("search_quota_check_failed", extra={
                "provider": provider.name, "exc_type": type(error).__name__,
                "next_check": _utc(self.quotas.next_check(provider.name))})
            return
        if recovered:
            self.quotas.restore(provider.name)
            logger.info("search_quota_recovered", extra={"provider": provider.name})
        else:
            logger.info("search_quota_still_exhausted", extra={
                "provider": provider.name, "next_check": _utc(self.quotas.next_check(provider.name))})

    async def _ask(self, provider: SearchProvider, query: str, limit: int) -> list[dict[str, str]]:
        try:
            async with asyncio.timeout(provider.timeout):
                response = await provider.send(self.client, query, limit)
        except (TimeoutError, httpx.TimeoutException):
            raise _ProviderFailed("timed out") from None
        except httpx.TransportError:
            raise _ProviderFailed("connection failed") from None
        status = response.status_code
        if status in REJECTED_STATUSES:
            logger.warning("search_query_rejected", extra={"provider": provider.name, "status": status})
            raise SearchQueryRejected(f"Search query was rejected (HTTP {status})")
        if provider.quota_exhausted(response):
            raise _QuotaExhausted(f"quota exhausted (HTTP {status})")
        if not response.is_success:
            raise _ProviderFailed(_status_reason(status))
        try:
            return provider.parse(response.json())[:limit]
        except (ValueError, KeyError, TypeError, _BadResponse):
            raise _ProviderFailed("unexpected response") from None

    async def read_url(self, url: str, max_chars: int = 12000) -> str:
        status, body, encoding = await self._get_public(url)
        if status >= 400:
            raise httpx.HTTPStatusError(f"HTTP {status}", request=httpx.Request("GET", url),
                                        response=httpx.Response(status))
        soup = BeautifulSoup(body.decode(encoding or "utf-8", errors="replace"), "html.parser")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = " ".join(soup.get_text(" ").split())
        return text[:max_chars]

    async def _get_public(self, url: str) -> tuple[int, bytes, str | None]:
        """GET a public http(s) page, following redirects only to public pages.

        The Service runs on the internal network, so the model must not reach
        loopback, private or link-local addresses through read_url. The name is
        checked before connecting, and the address actually connected to is
        checked again before the body is read, so a name that resolves
        differently the second time (DNS rebinding) is refused too. At most
        MAX_PAGE_BYTES of the body are read.
        """
        for _ in range(MAX_REDIRECTS + 1):
            await require_public_url(url)
            async with self.client.stream("GET", url, follow_redirects=False) as response:
                require_public_peer(response)
                if response.is_redirect:
                    url = str(response.next_request.url) if response.next_request is not None else ""
                    continue
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) >= MAX_PAGE_BYTES:
                        break
                return response.status_code, bytes(body[:MAX_PAGE_BYTES]), response.encoding
        raise UrlRefused("too many redirects")


MAX_REDIRECTS = 5
MAX_PAGE_BYTES = 2_000_000


class UrlRefused(ValueError):
    """read_url only reads public http(s) pages."""


async def require_public_url(url: str) -> None:
    parsed = httpx.URL(url)
    if parsed.scheme not in ("http", "https") or not parsed.host:
        raise UrlRefused("only http and https URLs can be read")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(parsed.host, parsed.port or None)
    except OSError:
        raise UrlRefused("the host could not be resolved") from None
    for info in infos:
        address = ipaddress.ip_address(info[4][0].split("%", 1)[0])
        if not address.is_global:
            raise UrlRefused("the URL points to a non-public address")


def require_public_peer(response: httpx.Response) -> None:
    """Refuse unless the connection really went to a public address (fails closed)."""
    stream = response.extensions.get("network_stream")
    peer = stream.get_extra_info("server_addr") if stream is not None else None
    try:
        address = ipaddress.ip_address(str(peer[0]).split("%", 1)[0])
    except (TypeError, ValueError, IndexError):
        raise UrlRefused("the connected address could not be checked") from None
    if not address.is_global:
        raise UrlRefused("the URL points to a non-public address")


class _ProviderFailed(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _QuotaExhausted(_ProviderFailed):
    pass


def _utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")
