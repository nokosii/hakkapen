"""Ends open streams whose credential was revoked, and announces revocations.

One `RevocationWatch` runs per gateway process. Every `interval` seconds (and at
once after a "revoke user" in this process) it reads, for the streams open in
this process, whether their API key is revoked or their user was revoked after
the stream's credential time, and closes those streams. Revocations made by
another process (another gateway, or the key tool) are seen on the next tick,
so a stream ends within about one interval; the requirement is 5 seconds.

It fails closed: a stream whose credential could not be re-checked for
`max_unverified` seconds (default 4; the database is unreachable or hung) is
closed too, because the gateway can no longer tell whether it was revoked.

Subscribers (the voice ticket, #12, removes voice rooms) get each new
revocation as a `Revocation`, read from the same tables, whichever process made it.
"""
import asyncio
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal

import anyio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from hakka_common.logs import detached_task

from . import tokens
from .auth import Caller
from .keys import ApiKey
from .tokens import UserRevocation

logger = logging.getLogger(__name__)

# A revocation committed by a transaction that began before the previous read is
# stamped with that earlier time; reading this far back again catches it.
FEED_OVERLAP = timedelta(seconds=30)
EXPIRED_TOKEN_RETENTION = timedelta(days=1)
EXPIRED_TOKEN_SWEEP_SECONDS = 600
# How often unverified streams are looked for, independently of the database check.
SWEEP_TICK = 0.25


@dataclass(frozen=True)
class Revocation:
    """A revocation, for subscribers: a user (logout) or an API key."""
    kind: Literal["user", "api_key"]
    subject: str  # the user ID or the key ID
    revoked_at: datetime


Subscriber = Callable[[Revocation], Awaitable[None]]


@dataclass(eq=False)
class _OpenStream:
    caller: Caller
    verified: float = field(default_factory=time.monotonic)
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    reason: str | None = None

    def close(self, reason: str):
        if self.reason is None:
            self.reason = reason
            self.stop.set()


class RevocationWatch:
    def __init__(self, engine: AsyncEngine, *, interval: float = 1.0, max_unverified: float = 4.0):
        self.engine = engine
        self.interval = interval
        self.max_unverified = max_unverified
        self._streams: set[_OpenStream] = set()
        # One queue and one delivery task per subscriber: in order, never blocking the checks.
        self._subscriptions: list[tuple[asyncio.Queue[Revocation], asyncio.Task]] = []
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._checking: asyncio.Task | None = None
        self._cursor: datetime | None = None
        self._announced: dict[tuple[str, str, datetime], None] = {}
        self._last_sweep = time.monotonic()
        self.last_success: float | None = None

    # --- lifecycle ---------------------------------------------------------

    async def start(self):
        await self._check_once()
        self._task = detached_task(self._run(), name="gateway-revocation-watch")

    async def _check_once(self):
        try:
            # A hung database must not stall the loop: closing unverified streams
            # has to keep running while it is down.
            await asyncio.wait_for(self.check(), timeout=self.max_unverified)
            self.last_success = time.monotonic()
        except Exception as failure:
            logger.warning("revocation_check_failed", exc_info=failure)

    async def stop(self):
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._checking is not None:
            self._checking.cancel()
            await asyncio.gather(self._checking, return_exceptions=True)
            self._checking = None
        for _queue, delivery in self._subscriptions:
            delivery.cancel()
        await asyncio.gather(*(delivery for _queue, delivery in self._subscriptions), return_exceptions=True)
        self._subscriptions.clear()
        for stream in list(self._streams):
            stream.close("shutdown")

    @property
    def healthy(self) -> bool:
        """The watch ran and its last successful check is recent enough to trust."""
        return (self._task is not None and not self._task.done() and self.last_success is not None
                and time.monotonic() - self.last_success <= self.max_unverified)

    def subscribe(self, callback: Subscriber) -> None:
        """Call ``callback`` once for each revocation made from now on, in any process.

        Calls run in order in this subscriber's own task, so a slow or failing
        subscriber never delays stream checks or the other subscribers; a
        failure is logged and the next revocation is still delivered.
        """
        queue: asyncio.Queue[Revocation] = asyncio.Queue()
        delivery = detached_task(_deliver(callback, queue), name="gateway-revocation-delivery")
        self._subscriptions.append((queue, delivery))

    def wake(self) -> None:
        """Check now instead of at the next interval (after a revocation in this process)."""
        self._wake.set()

    @property
    def open_streams(self) -> int:
        return len(self._streams)

    # --- streams -----------------------------------------------------------

    async def guarded(self, caller: Caller, chunks: AsyncIterator[bytes]) -> AsyncIterator[bytes]:
        """Relay ``chunks`` until they end, or until ``caller``'s credential is revoked.

        Wrap every streamed public response in this. On revocation the stream
        ends without `final`; the caller's next request gets 401.
        """
        stream = _OpenStream(caller)
        self._streams.add(stream)
        queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=16)
        pump = asyncio.create_task(_pump(chunks, queue))
        stopped = asyncio.create_task(stream.stop.wait())
        getter: asyncio.Task | None = None
        try:
            while not stream.stop.is_set():
                if not queue.empty():
                    yield queue.get_nowait()
                    continue
                if pump.done():
                    return
                getter = asyncio.create_task(queue.get())
                await asyncio.wait({getter, stopped, pump}, return_when=asyncio.FIRST_COMPLETED)
                if not getter.done():
                    getter.cancel()
                elif not stream.stop.is_set():
                    yield getter.result()
            logger.info("stream_closed", extra={
                "reason": stream.reason, "user_id": caller.user_id, "key_id": caller.key_id,
                "token_id": caller.token_id})
        finally:
            self._streams.discard(stream)
            for task in (getter, stopped, pump):
                if task is not None:
                    task.cancel()
            # The upstream response closes in the pump's own task; wait briefly,
            # shielded from the cancellation that may be ending this stream.
            with anyio.move_on_after(2, shield=True):
                await asyncio.gather(*(task for task in (getter, stopped, pump) if task is not None),
                                     return_exceptions=True)

    # --- the loop ----------------------------------------------------------

    async def _run(self):
        """Start a check every interval (or on wake), and close unverified streams every tick.

        The two are independent, so a check stuck on the database never delays
        fail-closed: a stream ends at most about `max_unverified` + one tick
        after its last successful check.
        """
        next_check = time.monotonic() + self.interval
        while True:
            idle = self._checking is None or self._checking.done()
            if idle and (self._wake.is_set() or time.monotonic() >= next_check):
                self._wake.clear()
                next_check = time.monotonic() + self.interval
                self._checking = asyncio.create_task(self._check_once())
                idle = False
            self._close_unverified()
            if idle:
                try:
                    await asyncio.wait_for(self._wake.wait(), timeout=SWEEP_TICK)
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(SWEEP_TICK)

    async def check(self) -> None:
        """One pass: close revoked streams, announce new revocations, sweep old tokens."""
        streams = list(self._streams)
        started = time.monotonic()
        if streams:
            await self._check_streams(streams, started)
        await self._announce()
        if started - self._last_sweep >= EXPIRED_TOKEN_SWEEP_SECONDS:
            self._last_sweep = started
            removed = await tokens.delete_expired(self.engine, older_than=EXPIRED_TOKEN_RETENTION)
            if removed:
                logger.info("expired_tokens_removed", extra={"count": removed})

    async def _check_streams(self, streams: list[_OpenStream], started: float):
        key_ids = {stream.caller.key_id for stream in streams}
        user_ids = {stream.caller.user_id for stream in streams}
        async with self.engine.connect() as db:
            revoked_keys = set((await db.scalars(select(ApiKey.key_id).where(
                ApiKey.key_id.in_(key_ids), ApiKey.revoked_at.is_not(None)))).all())
            revoked_users = dict((await db.execute(select(UserRevocation.user_id, UserRevocation.revoked_at)
                                                   .where(UserRevocation.user_id.in_(user_ids)))).all())
        for stream in streams:
            caller = stream.caller
            user_revoked_at = revoked_users.get(caller.user_id)
            if caller.key_id in revoked_keys:
                stream.close("api_key_revoked")
            elif user_revoked_at is not None and user_revoked_at >= caller.since:
                stream.close("user_revoked")
            else:
                stream.verified = started

    def _close_unverified(self):
        now = time.monotonic()
        for stream in list(self._streams):
            if now - stream.verified > self.max_unverified:
                stream.close("unverified")

    async def _announce(self):
        async with self.engine.connect() as db:
            now = (await db.execute(select(func.now()))).scalar_one()
            # The first pass only marks what is already there: announce what happens from now on.
            first = self._cursor is None
            since = (now if first else self._cursor) - FEED_OVERLAP
            rows = [("user", subject, at) for subject, at in (await db.execute(
                select(UserRevocation.user_id, UserRevocation.revoked_at)
                .where(UserRevocation.revoked_at > since))).all()]
            rows += [("api_key", subject, at) for subject, at in (await db.execute(
                select(ApiKey.key_id, ApiKey.revoked_at).where(ApiKey.revoked_at > since))).all()]
        self._cursor = now if first else max(self._cursor, now)
        for kind, subject, at in sorted(rows, key=lambda row: row[2]):
            if (kind, subject, at) in self._announced:
                continue
            self._announced[(kind, subject, at)] = None
            if not first:
                for queue, _delivery in self._subscriptions:
                    queue.put_nowait(Revocation(kind, subject, at))
        horizon = self._cursor - FEED_OVERLAP
        self._announced = {entry: None for entry in self._announced if entry[2] > horizon}


async def _deliver(subscriber: Subscriber, queue: asyncio.Queue[Revocation]) -> None:
    while True:
        event = await queue.get()
        try:
            await subscriber(event)
        except Exception as failure:
            logger.error("revocation_subscriber_failed", exc_info=failure, extra={"kind": event.kind})


async def _pump(chunks: AsyncIterator[bytes], queue: asyncio.Queue) -> None:
    """Read ``chunks`` in one task, so the upstream response is read and closed in one place."""
    try:
        async for chunk in chunks:
            await queue.put(chunk)
    except Exception as failure:
        # The client sees the stream end without `final` and recovers from status and history.
        logger.warning("stream_relay_failed", exc_info=failure)
    finally:
        closer = getattr(chunks, "aclose", None)
        if closer is not None:
            await closer()
