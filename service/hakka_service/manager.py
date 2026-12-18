"""The Service's execution manager: execution hooks plus startup recovery.

Ported from Morari agent/service/recovery_manager.py (Morari 48997079), keeping
only what text and voice runs need: an utterance a stopped process left waiting
is abandoned, a run it left unfinished is settled as interrupted, then queued
input is dispatched. Never rerun what recovery ends.
"""
from __future__ import annotations

import asyncio

from agentscope.app.message_bus import MessageBusKeys
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .execution_coordinator import ExecutionCoordinator
from .models import Request, RequestState, Run, RunState

# One PostgreSQL advisory lock key per V2 database: a shared hold marks a live
# process; the exclusive hold is taken only while recovery settles a snapshot.
STARTUP_LOCK_KEY = 815_520_808


class ServiceManager(ExecutionCoordinator):
    def __init__(self, core):
        super().__init__(core)
        self.service = None
        self.storage = None
        self.recovery_status: str | None = "pending"
        self.startup_registered = False
        self._startup_connection = None
        self._recovery_runs: list[str] = []
        # Voice requests a stopped process left unfinished; refused until recovery settles them.
        self._recovery_voice: set[str] = set()
        self._recovery_retry: asyncio.Task | None = None

    def bind(self, service, storage):
        if self.service is not None:
            raise RuntimeError("service manager is already bound")
        self.service, self.storage = service, storage

    async def recover_on_startup(self, message_bus):
        """Settle a startup snapshot, with a bounded wait and visible retry.

        Production stops the old process first. The advisory locks exclude
        concurrent startup recovery only; they do not fence a stale owner. A
        contended start serves with degraded health and retries.
        """
        self._startup_connection = await self._db(self.core.engine.connect)
        self._recovery_runs = await self._db(self.core.unsettled_runs)
        self._recovery_voice = set(await self._db(self.core.unsettled_voice))
        deadline = asyncio.get_running_loop().time() + 1
        while not await self._try_startup_recovery(message_bus):
            if asyncio.get_running_loop().time() >= deadline:
                self._recovery_retry = asyncio.create_task(self._retry_startup_recovery(message_bus))
                return
            await asyncio.sleep(.1)
        await self._dispatch_queued_after_recovery()

    async def _retry_startup_recovery(self, message_bus):
        while not self._closing:
            await asyncio.sleep(1)
            if await self._try_startup_recovery(message_bus):
                await self._dispatch_queued_after_recovery()
                return

    async def _try_startup_recovery(self, message_bus):
        connection = self._startup_connection

        def try_lock(statement):
            # One recovery attempt at a time uses this connection.
            acquired = connection.scalar(text(statement), {"key": STARTUP_LOCK_KEY})
            connection.commit()
            return acquired

        if not self.startup_registered:
            self.startup_registered = await self._db(try_lock, "SELECT pg_try_advisory_lock_shared(:key)")
            if not self.startup_registered:
                return False
        if not await self._db(try_lock, "SELECT pg_try_advisory_lock(:key)"):
            return False
        try:
            # Only runs captured before readiness are eligible: work accepted
            # meanwhile belongs to this process.
            await self._db(self.core.abandon_restart_voice, self._recovery_voice)
            for run_id in self._recovery_runs:
                try:
                    session_id = await self._db(self._run_session, run_id)
                    if session_id is None:
                        continue
                    await message_bus.unlock(MessageBusKeys.session_lock(session_id))
                    await self._db(self.core.settle_restart_run, run_id)
                except Exception as error:
                    self.dispatch_errors[f"restart-run:{run_id}"] = error
            unresolved = await self._db(self._recovery_unresolved)
            self.recovery_status = "unresolved" if unresolved else None
            return True
        finally:
            await self._db(try_lock, "SELECT pg_advisory_unlock(:key)")

    def voice_recovery_pending(self, request_id) -> bool:
        """An old utterance's events are refused while recovery has not settled it."""
        return self.recovery_status == "pending" and request_id in self._recovery_voice

    async def dispatch_next(self, service, user_id, agent_id, session_id, *, owner_epoch):
        if self.recovery_status == "pending" and self._recovery_voice:
            def recovering_voice():
                with Session(self.core.engine) as db:
                    return db.scalar(select(Request.request_id).where(
                        Request.request_id.in_(self._recovery_voice), Request.user_id == user_id,
                        Request.agent_id == agent_id, Request.session_id == session_id,
                        Request.state != RequestState.TERMINAL).limit(1))
            if await self._db(recovering_voice) is not None:
                # Fresh input must not start an old transcript while recovery is contended.
                return None
        return await super().dispatch_next(service, user_id, agent_id, session_id, owner_epoch=owner_epoch)

    def _run_session(self, run_id):
        """The session of a run recovery must still settle, or None once it is terminal."""
        with Session(self.core.engine) as db:
            run = db.get_one(Run, run_id)
            return None if run.state == RunState.TERMINAL else run.session_id

    def _recovery_unresolved(self):
        return any(self.core.run_state(run_id) != RunState.TERMINAL for run_id in self._recovery_runs)

    async def _dispatch_queued_after_recovery(self):
        """Start input that waited behind work recovery has just ended."""
        for user_id, agent_id, session_id in await self._db(self.core.queued_sources):
            try:
                await self.dispatch_next(self.service, user_id, agent_id, session_id, owner_epoch=1)
            except Exception as error:
                self.dispatch_errors[f"restart-dispatch:{session_id}"] = error

    async def aclose(self):
        if self._recovery_retry is not None:
            self._recovery_retry.cancel()
            await asyncio.gather(self._recovery_retry, return_exceptions=True)
        try:
            await super().aclose()
        finally:
            if self._startup_connection is not None:
                await self._db(self._startup_connection.close)
