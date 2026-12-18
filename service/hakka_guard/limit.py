"""Consecutive-failure lockout per real client address, shared by every login step.

Each attempt calls ``admit`` first, then exactly one of ``failed`` / ``succeeded`` / ``refund``. Attempts
in flight count against the remaining tries, so a burst of requests gets only what is left. Failure counts
and lock ends are stored (they survive a restart); attempts in flight live in memory only. Only a whole
successful login clears the count: a right password alone is a ``refund``.
"""
from __future__ import annotations

import math
import time
from collections.abc import Callable

from .store import Store

MAX_TRACKED = 10_000


class LoginLimit:
    def __init__(self, store: Store, max_failures: int, lock_seconds: int, now: Callable[[], float] = time.time,
                 on_lock: Callable[[str, int], None] | None = None):
        self.store, self.max_failures, self.lock_seconds, self.now = store, max_failures, lock_seconds, now
        self.on_lock = on_lock or (lambda ip, seconds: None)
        self.pending: dict[str, int] = {}

    def _wait(self, locked_until: float) -> int:
        left = locked_until - self.now()
        return max(1, math.ceil(left)) if left > 0 else 0

    def _lock(self, ip: str) -> int:
        until = self.now() + self.lock_seconds
        self.store.save_failures(ip, 0, until)
        self.on_lock(ip, self.lock_seconds)
        return self._wait(until)

    def admit(self, ip: str) -> int:
        failures, locked_until = self.store.failure_row(ip)
        if wait := self._wait(locked_until):
            return wait
        if failures + self.pending.get(ip, 0) >= self.max_failures:
            return self._lock(ip)
        self.pending[ip] = self.pending.get(ip, 0) + 1
        return 0

    def _done(self, ip: str) -> None:
        left = self.pending.get(ip, 0) - 1
        if left > 0:
            self.pending[ip] = left
        else:
            self.pending.pop(ip, None)

    def failed(self, ip: str) -> int:
        self._done(ip)
        failures, locked_until = self.store.failure_row(ip)
        if wait := self._wait(locked_until):
            return wait
        failures += 1
        if failures >= self.max_failures:
            return self._lock(ip)
        self.store.save_failures(ip, failures, 0.0)
        self.store.prune_failures(self.now(), MAX_TRACKED)
        return 0

    def succeeded(self, ip: str) -> int:
        """Only when the whole login passed and a login cookie is about to be issued."""
        self._done(ip)
        _failures, locked_until = self.store.failure_row(ip)
        if wait := self._wait(locked_until):
            return wait  # a concurrent attempt locked it meanwhile: refuse anyway
        self.store.save_failures(ip, 0, 0.0)
        return 0

    def refund(self, ip: str) -> None:
        self._done(ip)
