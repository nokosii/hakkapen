"""The stream guard relays a stream, ends it on revocation, and always closes the upstream."""
import asyncio
import hashlib
from datetime import UTC, datetime

from hakka_gateway import tokens
from hakka_gateway.auth import Caller
from hakka_gateway.revocation import RevocationWatch

CALLER = Caller(user_id="user-1", key_id="key-1", since=datetime(2026, 11, 18, tzinfo=UTC))


class Upstream:
    """An upstream body: yields ``chunks``, then waits forever unless ``finite``."""

    def __init__(self, chunks, *, finite=True):
        self.chunks, self.finite, self.closed = chunks, finite, False

    async def body(self):
        try:
            for chunk in self.chunks:
                yield chunk
            if not self.finite:
                await asyncio.Event().wait()
        finally:
            self.closed = True


def watch() -> RevocationWatch:
    return RevocationWatch(engine=None, interval=1, max_unverified=5)


async def test_a_stream_is_relayed_whole_and_its_upstream_closed():
    upstream, guard = Upstream([b"a", b"b", b"c"]), watch()
    received = [chunk async for chunk in guard.guarded(CALLER, upstream.body())]
    assert received == [b"a", b"b", b"c"]
    assert upstream.closed and guard.open_streams == 0


async def test_a_revoked_stream_ends_at_once_and_closes_its_upstream():
    upstream, guard = Upstream([b"accepted"], finite=False), watch()
    relay = guard.guarded(CALLER, upstream.body())
    assert await anext(relay) == b"accepted"
    assert guard.open_streams == 1
    next(iter(guard._streams)).close("user_revoked")
    rest = await asyncio.wait_for(_drain(relay), timeout=2)
    assert rest == [] and upstream.closed and guard.open_streams == 0


async def test_a_stream_not_re_checked_in_time_is_closed():
    upstream, guard = Upstream([b"accepted"], finite=False), watch()
    relay = guard.guarded(CALLER, upstream.body())
    await anext(relay)
    stream = next(iter(guard._streams))
    stream.verified -= 6
    guard._close_unverified()
    assert stream.reason == "unverified"
    assert await asyncio.wait_for(_drain(relay), timeout=2) == []
    assert upstream.closed


async def test_a_client_that_goes_away_closes_the_upstream_and_leaves_no_task_behind():
    before = asyncio.all_tasks()
    upstream, guard = Upstream([b"accepted"], finite=False), watch()
    relay = guard.guarded(CALLER, upstream.body())
    await anext(relay)
    # The client goes away while the guard waits for the next chunk.
    waiting = asyncio.create_task(anext(relay))
    await asyncio.sleep(.05)
    waiting.cancel()
    await asyncio.gather(waiting, return_exceptions=True)
    await relay.aclose()
    await asyncio.sleep(0)
    assert upstream.closed and guard.open_streams == 0
    assert asyncio.all_tasks() - before == set()


async def test_shutdown_closes_every_open_stream():
    upstream, guard = Upstream([b"accepted"], finite=False), watch()
    relay = guard.guarded(CALLER, upstream.body())
    await anext(relay)
    await guard.stop()
    assert await asyncio.wait_for(_drain(relay), timeout=2) == []
    assert upstream.closed


class HungEngine:
    """A database that accepts the connection attempt and never answers."""

    def connect(self):
        return self

    async def __aenter__(self):
        await asyncio.Event().wait()

    async def __aexit__(self, *_exc):
        return False


async def test_a_hung_database_still_closes_open_streams_within_the_limit():
    upstream = Upstream([b"accepted"], finite=False)
    # A long interval: only a sweep independent of the (hung) check can end the stream in time.
    guard = RevocationWatch(engine=HungEngine(), interval=30, max_unverified=1)
    await asyncio.wait_for(guard.start(), timeout=3)
    try:
        relay = guard.guarded(CALLER, upstream.body())
        await anext(relay)
        # Fail closed: the stream ends once it has gone unverified for the limit.
        assert await asyncio.wait_for(_drain(relay), timeout=3) == []
        assert upstream.closed and not guard.healthy
    finally:
        await guard.stop()


def test_tokens_are_random_prefixed_and_stored_only_as_sha256():
    first, second = tokens.new_token(), tokens.new_token()
    assert first != second and first.startswith("hkt_") and len(first) >= 40
    assert tokens.hash_token(first) == hashlib.sha256(first.encode()).hexdigest()


async def _drain(relay):
    return [chunk async for chunk in relay]
