"""The AgentScope execution hooks over the durable Coordinator.

Ported from Morari agent/service/execution_coordinator.py (Morari 48997079)
with its voice timers (#12), without background results and retries. One local owner per
process; the Coordinator, not this adapter, decides what may run.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import asdict

from agentscope.app import AdmissionDecision, RunAdmission, RunRef, StopKind, StopRequest, TerminalReceipt
from agentscope.message import UserMsg

from hakka_common.logs import detached_task
from voice_agent_kit.service.diagnostics import failure_reason, log_failure_receipt, log_pending_tasks, setup_failure

from .coordinator import Coordinator
from .models import RunState

logger = logging.getLogger(__name__)

# Fit inside the disposal half of the process grace: normal cleanup first,
# then one escalation with time for its persistence receipt and outer disposal.
OWNED_STOP_TIMEOUT = 5
OWNED_STOP_ESCALATION_TIMEOUT = 2


class ExecutionCoordinator:
    """Implement AgentScope's ``ExecutionHooks`` at the integration boundary."""

    def __init__(self, core: Coordinator):
        self.core = core
        # Every Coordinator call runs on its database threads; the in-process
        # tables below are only touched on the event loop.
        self._db = core.db.run
        self._dispatch_lock = asyncio.Lock()
        self._services: dict[tuple[str, str, str], object] = {}
        self._epochs: dict[tuple[str, str, str], int] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        # One timer per utterance waiting for its final transcript (its deadline).
        self._voice_timers: dict[str, asyncio.Task] = {}
        self._closing = False
        self.dispatch_errors: dict[str, Exception] = {}
        self._withdrawn: dict[str, RunRef] = {}
        self._cancel_inflight: set[str] = set()
        self._stop_deadline: float | None = None
        # Called with each run's RunRef once its request is terminal.
        self.terminal_listeners: list = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        await self.aclose()

    async def aclose(self):
        """Stop owned runs before their Service storage and bus are closed."""
        self._closing = True
        # A dispatch already allocating holds this lock: its run starts first
        # and is then stopped like any other owned run.
        async with self._dispatch_lock:
            stopping = [run_id for run_id, task in self._tasks.items()
                        if not task.done() and not task.cancelling()]
        if stopping:
            await self._db(self.core.record_shutdown, stopping)
        for timer in list(self._voice_timers.values()):
            timer.cancel()
        await asyncio.gather(*self._voice_timers.values(), return_exceptions=True)
        tasks = list(self._tasks.values())
        for task in tasks:
            if not task.done() and not task.cancelling():
                task.cancel()
        await self._join_shutdown_tasks(tasks)

    async def _join_shutdown_tasks(self, tasks):
        if not tasks:
            return
        loop = asyncio.get_running_loop()
        if self._stop_deadline is None:
            self._stop_deadline = loop.time() + OWNED_STOP_TIMEOUT
        _, pending = await asyncio.wait(tasks, timeout=max(0, self._stop_deadline - loop.time()))
        if pending:
            log_pending_tasks(pending)
            await self._db(self.core.record_shutdown_timeout, [
                run_id for run_id, task in self._tasks.items() if task in pending
            ])
            # The first cancellation was allowed to finish normally. Only an
            # expired shutdown budget may interrupt its abandoned cleanup.
            for task in pending:
                task.cancel()
            _, unfinished = await asyncio.wait(
                pending, timeout=max(0, self._stop_deadline + OWNED_STOP_ESCALATION_TIMEOUT - loop.time()),
            )
            if unfinished:
                log_pending_tasks(unfinished)
        for task in tasks:
            if task.done() and not task.cancelled():
                task.exception()

    def _finished(self, run_id, task):
        self._tasks.pop(run_id, None)
        self._withdrawn.pop(run_id, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            self.dispatch_errors[run_id] = error

    async def submit_text(self, **kwargs):
        return await self._db(self.core.submit_text, **kwargs)

    # --- voice (Morari ExecutionCoordinator) ---------------------------------

    async def begin_voice(self, service, **kwargs):
        admission = await self._db(self.core.begin_voice, **kwargs)
        await self.resume_voice_timeouts(service, kwargs["user_id"], kwargs["agent_id"], kwargs["session_id"],
                                         owner_epoch=1)
        await self.deliver_pending_cancels(service, kwargs["user_id"], kwargs["agent_id"], kwargs["session_id"])
        return admission

    async def end_voice(self, service, *, owner_epoch: int, **kwargs) -> None:
        await self._db(self.core.end_voice, **kwargs)
        timer = self._voice_timers.pop(kwargs["request_id"], None)
        if timer is not None:
            timer.cancel()
        await self.resume_voice_timeouts(service, kwargs["user_id"], kwargs["agent_id"], kwargs["session_id"],
                                         owner_epoch=owner_epoch)

    async def finish_voice(self, service, *, owner_epoch: int, **kwargs):
        admission = await self._db(self.core.finish_voice, **kwargs)
        if (timer := self._voice_timers.get(kwargs["request_id"])) is not None:
            timer.cancel()
        await self.dispatch_next(service, kwargs["user_id"], kwargs["agent_id"], kwargs["session_id"],
                                 owner_epoch=owner_epoch)
        return admission

    async def abort_voice(self, service, *, owner_epoch: int, **kwargs):
        await self._db(self.core.abort_voice, **kwargs)
        if (timer := self._voice_timers.get(kwargs["request_id"])) is not None:
            timer.cancel()
        await self.dispatch_next(service, kwargs["user_id"], kwargs["agent_id"], kwargs["session_id"],
                                 owner_epoch=owner_epoch)

    async def abandon_waiting_voice(self, *, user_id: str, agent_id: str, session_id: str) -> None:
        request_ids = await self._db(self.core.abandon_waiting_voice,
                                     user_id=user_id, agent_id=agent_id, session_id=session_id)
        for request_id in request_ids:
            if (timer := self._voice_timers.get(request_id)) is not None:
                timer.cancel()

    async def resume_voice_timeouts(self, service, user_id: str, agent_id: str, session_id: str, *,
                                    owner_epoch: int) -> None:
        """Arm a timer for each persisted deadline of the session that has none yet."""
        if self._closing:
            return
        pending = await self._db(self.core.pending_voice_timeouts,
                                 user_id=user_id, agent_id=agent_id, session_id=session_id)
        for request_id, delay in pending:
            if self._closing or request_id in self._voice_timers:
                continue
            task = asyncio.create_task(self._voice_timeout(service, user_id, agent_id, session_id, request_id,
                                                           delay, owner_epoch))
            self._voice_timers[request_id] = task
            task.add_done_callback(lambda done, identity=request_id: self._voice_timer_finished(identity, done))

    async def _voice_timeout(self, service, user_id, agent_id, session_id, request_id, delay, owner_epoch):
        while True:
            await asyncio.sleep(delay)
            await self._db(self.core.expire_voice_inputs, user_id=user_id, agent_id=agent_id, session_id=session_id)
            pending = dict(await self._db(self.core.pending_voice_timeouts,
                                          user_id=user_id, agent_id=agent_id, session_id=session_id))
            if request_id not in pending:
                break
            delay = pending[request_id]
        # An expired utterance no longer holds back the input behind it.
        await self.dispatch_next(service, user_id, agent_id, session_id, owner_epoch=owner_epoch)

    def _voice_timer_finished(self, request_id, task):
        if self._voice_timers.get(request_id) is task:
            self._voice_timers.pop(request_id, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            self.dispatch_errors[f"voice:{request_id}"] = error

    async def promote(self, service, *, user_id: str, agent_id: str, session_id: str,
                      request_id: str, command_id: str, expected_run_id: str | None) -> str:
        result = await self._db(
            self.core.promote, user_id=user_id, agent_id=agent_id, session_id=session_id,
            request_id=request_id, command_id=command_id, expected_run_id=expected_run_id,
        )
        if result in {"accepted", "duplicate", "already_stopping"}:
            await self.deliver_pending_cancels(service, user_id, agent_id, session_id)
        elif result == "promoted":
            # Nothing was running: the promoted request may start now.
            await self.dispatch_next(service, user_id, agent_id, session_id, owner_epoch=1)
        return result

    async def deliver_pending_cancels(self, service, user_id: str, agent_id: str, session_id: str) -> None:
        """Resume durable cancellation without ever issuing a session-only stop."""
        pending = await self._db(self.core.pending_cancels,
                                 user_id=user_id, agent_id=agent_id, session_id=session_id)
        for command in pending:
            if command.command_id in self._cancel_inflight:
                continue
            self._cancel_inflight.add(command.command_id)
            try:
                identity = dict(command_id=command.command_id, expected_run_id=command.run.run_id,
                                owner_epoch=command.run.owner_epoch)
                if not await self._db(self.core.begin_cancel_delivery, **identity):
                    continue
                response = await service.stop(StopRequest(
                    command.command_id, RunRef(**asdict(command.run)), StopKind.CHAT,
                ))
                await self._db(self.core.record_cancel_delivery, **identity, response=response)
            finally:
                self._cancel_inflight.discard(command.command_id)

    async def capture_trigger(self, trigger) -> None:
        """Internal triggers (wakeups, schedules) are not enabled in V2; refuse them."""
        raise RuntimeError(f"internal run trigger {trigger.kind!r} is not supported")

    async def dispatch_next(self, service, user_id: str, agent_id: str, session_id: str, *, owner_epoch: int):
        """Allocate before starting a native Service run; response loss stays blocked."""
        async with self._dispatch_lock:
            if self._closing:
                return None
            source = (user_id, agent_id, session_id)
            self._services[source] = service
            self._epochs[source] = max(owner_epoch, self._epochs.get(source, 0))
            allocation = await self._db(
                self.core.allocate_next,
                user_id=user_id, agent_id=agent_id, session_id=session_id, owner_epoch=owner_epoch,
            )
            if allocation is None:
                return None
            return await self._start_allocated(service, allocation)

    async def _start_allocated(self, service, allocation):
        # Dispatch calls this under the dispatch lock after its own closing
        # check; shutdown lists the runs to stop only once it holds that lock.
        ref = RunRef(**asdict(allocation))
        if not await self._db(self.core.matches_run_identity, **asdict(ref)):
            raise ValueError("unknown execution allocation")
        source = (ref.user_id, ref.agent_id, ref.session_id)
        self._services[source] = service
        self._epochs[source] = max(ref.owner_epoch, self._epochs.get(source, 0))
        if ref.run_id not in self._tasks:
            # The allocation is committed before native execution starts.
            # Unknown dispatch failure remains recoverable.
            task = detached_task(self._execute(service, ref), name=f"coordinator-run:{ref.run_id}")
            self._tasks[ref.run_id] = task
            task.add_done_callback(lambda done: self._finished(ref.run_id, done))
        return ref

    async def join_run(self, ref):
        """Wait for a locally owned run without cancelling it with its caller."""
        if (task := self._tasks.get(ref.run_id)) is not None:
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                if not task.cancelled():
                    raise

    async def _execute(self, service, ref):
        setup_failure.set(None)
        await service.run(
            ref.user_id, ref.session_id, ref.agent_id,
            UserMsg(name="user", content=await self._db(self.core.request_text, ref.request_id)), run_ref=ref,
        )
        if self._withdrawn.pop(ref.run_id, None) is not None:
            # The exact pre-execution admission rejected this allocation and
            # native Service.run has now returned. No model/state mutation ran.
            await self._db(
                self.core.finalize_withdrawn_before_execution,
                run_id=ref.run_id, request_id=ref.request_id, owner_epoch=ref.owner_epoch,
                user_id=ref.user_id, agent_id=ref.agent_id, session_id=ref.session_id,
            )
            await self.dispatch_next(
                service, ref.user_id, ref.agent_id, ref.session_id, owner_epoch=ref.owner_epoch + 1,
            )

    async def admit_run(self, admission: RunAdmission) -> AdmissionDecision:
        ref = admission.ref
        # Only explicitly allocated user input may enter; wakeups, reruns and
        # HITL resumes are not V2 sources.
        if admission.source != "chat":
            return AdmissionDecision.DEFER
        if not await self._db(self.core.matches_run_identity, **asdict(ref)):
            return AdmissionDecision.DEFER
        decision = await self._db(
            self.core.admit_run,
            run_id=ref.run_id, request_id=ref.request_id, owner_epoch=ref.owner_epoch,
            user_id=ref.user_id, agent_id=ref.agent_id, session_id=ref.session_id,
        )
        if decision == "withdrawn":
            self._withdrawn[ref.run_id] = ref
            return AdmissionDecision.DEFER
        if decision != "accepted":
            return AdmissionDecision.DEFER
        return AdmissionDecision.ACCEPT

    async def request_stop(self, request: StopRequest) -> str:
        if request.kind is not StopKind.CHAT or not isinstance(request.expected, RunRef):
            return "stale"
        ref = request.expected
        if not await self._db(self.core.matches_run_identity, **asdict(ref)):
            return "stale"
        state = await self._db(
            self.core.accept_cancel_delivery,
            command_id=request.command_id, expected_run_id=ref.run_id, owner_epoch=ref.owner_epoch,
        )
        # The native service owns actual cancellation and has its own live-run
        # duplicate guard. A previously persisted command is still its first
        # delivery attempt, so it must be passed through once.
        return "accepted" if state in {"accepted", "duplicate", "already_stopping"} else state

    async def acknowledge_terminal(self, receipt: TerminalReceipt) -> None:
        reason = failure_reason(receipt)
        log_failure_receipt(receipt, reason)
        state = await self._db(
            self.core.acknowledge_terminal,
            run_id=receipt.ref.run_id, owner_epoch=receipt.ref.owner_epoch, outcome=receipt.outcome,
            persisted=receipt.persisted, owner_stopped=receipt.owner_stopped, failure_reason=reason,
        )
        if state == RunState.RECOVERY:
            logger.warning("run_in_recovery", extra={
                "run_id": receipt.ref.run_id, "session_id": receipt.ref.session_id, "persisted": receipt.persisted,
                "owner_stopped": receipt.owner_stopped, "outcome": receipt.outcome})
        if state == RunState.TERMINAL:
            for listener in self.terminal_listeners:
                try:
                    listener(receipt.ref)
                except Exception as error:
                    logger.warning("terminal_listener_failed", exc_info=error)
        if state != RunState.TERMINAL and not (state == RunState.RECOVERY and receipt.owner_stopped):
            return
        service = self._services.get((receipt.ref.user_id, receipt.ref.agent_id, receipt.ref.session_id))
        if service is not None:
            await self.dispatch_next(
                service, receipt.ref.user_id, receipt.ref.agent_id, receipt.ref.session_id,
                owner_epoch=receipt.ref.owner_epoch + 1,
            )
