"""Single-owner text transport: durable acceptance, owned execution and live delivery.

Ported from Morari agent/service/text.py (Morari 48997079) without quick
commands. A Hakka voice turn's reply is translated unit by unit on its way out
(gohakka-kit's HakkaReply, ADR-0017); verbatim marks never reach the wire or
the saved reply in any turn (Morari-work#336, ADR-0020). Busy sessions keep accepted input in the
durable Coordinator queue. A retry reads that same request; it never runs it
again. A disconnected client re-follows a request (its live replay, when one
is still complete) or reads its status; `sync_required` tells it to reload.
"""
import asyncio
import logging
from collections import OrderedDict
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

from agentscope.agent import ContextConfig, ReActConfig
from agentscope.app._execution import current_run
from agentscope.app.storage import AgentData, AgentRecord, SessionConfig, SessionNaming
from agentscope.event import EventBase, TextBlockDeltaEvent
from agentscope.message import Msg, TextBlock
from agentscope.middleware import MiddlewareBase
from gohakka_kit.core.reply_units import strip_marks
from gohakka_kit.core.translation import TranslationHealth
from gohakka_kit.service.hakka_reply import HakkaReply, plain_wire_delta
from hakka_common.errors import ApiError
from hakka_common.logs import detached_task
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.exc import IntegrityError, NoResultFound
from sqlalchemy.orm import Session
from voice_agent_kit.service.diagnostics import observe_setup_failure
from voice_agent_kit.service.streaming import (FOLLOWER_LIMIT, REPLAY_REQUEST_LIMIT, TOTAL_FOLLOWER_LIMIT, LiveReplay,
                                               LiveSubscription, event_frame, sse)

from .coordinator import NotPromotable, PendingInputLimit
from .hakka_reply import read_turn_units
from .identity import IdentityError, leader_id_for_user
from .models import ReplyUnitRow, Request, RequestState, Run, RunState, SessionCursor, TextReceipt
from .outcomes import classify_run_outcome
from .prompts import SYSTEM_PROMPT
from .schemas import (PendingRequests, SessionResponse, TextAcceptance, TextCancellationResponse,
                      TextPromotionResponse)
from .session_settings import DEFAULT_DIALECT, SessionSettingsStore
from .sessions import SessionAccessDenied, SessionNotFound, SessionStore, present_tool_event
from .storage import without_nul
from .titles import UNTITLED, SessionTitles
from .translation import HakkaTranslator
from .translation import logger as translation_logger


class TextMiddleware(MiddlewareBase):
    """Publishes each native event of a run to its live subscribers and keeps the reply."""

    def __init__(self, transport, hakka=None):
        self.transport, self.hakka = transport, hakka

    async def on_reply(self, agent, input_kwargs, next_handler):
        ref = current_run.get()
        replay = self.transport.begin_replay(ref.request_id) if ref is not None else None
        # The final Msg holds only the last model call's text. The reply is
        # every text delta of this run as streamed, so it matches the live text.
        # A Hakka voice turn's reply is its units' text instead.
        streamed, hakka = [], self.hakka

        def publish(wire_event):
            frame = event_frame({"request_id": ref.request_id,
                                 "session_id": ref.session_id, "run_id": ref.run_id, "event": wire_event})
            replay.publish(frame)
            for subscriber in self.transport.subscriptions.get(ref.request_id, ()):
                subscriber.publish(frame)
        try:
            async for event in next_handler(**input_kwargs):
                if isinstance(event, TextBlockDeltaEvent):
                    streamed.append(event.delta)
                if ref is not None and isinstance(event, Msg) and event.role == "assistant":
                    reply = "".join(streamed) or "".join(
                        block.text for block in event.content if isinstance(block, TextBlock))
                    if hakka is not None:
                        async for wire_event in hakka.flush():
                            publish(wire_event)
                        if not hakka.units and reply:
                            async for wire_event in hakka.unstreamed(event):
                                publish(wire_event)
                        reply = hakka.text()
                    # Verbatim marks are never shown or spoken, in any turn (Morari-work#336).
                    await self.transport.core.db.run_or_cancel(
                        self.transport.save_reply, ref.request_id, strip_marks(reply))
                if ref is not None and isinstance(event, EventBase):
                    # Wire copy only: `event` itself is yielded unchanged below.
                    if hakka is not None:
                        async for wire_event in hakka.wire(event):
                            publish(wire_event)
                    if hakka is None or not isinstance(event, TextBlockDeltaEvent):
                        # Native error details never leave the Service; neither do verbatim marks.
                        publish(plain_wire_delta(present_tool_event(event.model_dump(mode="json", exclude={"error"}))))
                yield event
        finally:
            if ref is not None:
                self.transport.replays.pop(ref.request_id, None)


class TextTransport:
    def __init__(self, settings, manager, *, message_bus, title_model, run_dialect, translate_transport=None):
        """``run_dialect(session_id)`` is the dialect of the session's run being assembled (assistant.py)."""
        self.run_dialect = run_dialect
        self.settings, self.manager = settings, manager
        self.core = manager.core
        self.sessions = SessionStore(self.core.engine)
        # Database reads and writes run on the Coordinator's threads; the
        # tables below stay on the event loop.
        self.db = self.core.db.run
        self._tasks: dict[str, asyncio.Task] = {}
        self._accepting: dict[str, asyncio.Event] = {}
        self.subscriptions: dict[str, set[LiveSubscription]] = {}
        self.replays: OrderedDict[str, LiveReplay] = OrderedDict()
        self.titles = SessionTitles(self.core.engine, self.db, message_bus, title_model,
                                    completed=lambda request_id: self.response(request_id).status == "completed")
        # A session is titled after a completed reply, never delaying the run or its stream.
        manager.terminal_listeners.append(lambda ref: self.titles.after_terminal(ref.session_id, ref.request_id))
        # Hakka voice replies (#13): one unit per call, bounded by its own timeout.
        self.reply_translator = HakkaTranslator(
            api_key=settings.gohakka_pro_api_key.get_secret_value(), url=settings.hakka_translate_url,
            timeout=settings.hakka_reply_translate_timeout_seconds, transport=translate_transport)
        self.translation_health = TranslationHealth(logger=translation_logger)

    async def close(self):
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.titles.close()
        await self.manager.aclose()

    async def middlewares(self, *_args):
        # Decided while the run is assembled, never inside the reply (Morari-work#130).
        ref = current_run.get()
        hakka = await self.hakka_reply(ref) if ref is not None else None
        return [TextMiddleware(self, hakka)]

    async def hakka_reply(self, ref):
        """The translating projection of a Hakka voice turn's reply, or None for any other turn.

        Its dialect is the run's, read once with the assistant's prompt and
        tools: the one the turn's speech was recognised in (assistant.py).
        """
        # RAG-first review: candidates must remain verbatim, including in voice mode.
        # Do not auto-translate the answer while the user is still choosing.
        return None

    def save_unit(self, row):
        with Session(self.core.engine) as db, db.begin():
            # A unit index is written once per run; merge keeps a retried write harmless.
            db.merge(ReplyUnitRow(**row))

    @observe_setup_failure("session_configuration")
    async def create_session(self, user_id: str, dialect: str = DEFAULT_DIALECT) -> SessionResponse:
        storage = self.manager.storage
        agent_id = leader_id_for_user(user_id)
        agent = await storage.get_agent(user_id, agent_id)
        # The prompt lives on the user's agent record; a new session brings an
        # older record up to the current prompt for this and every later run.
        if agent is None or agent.data.system_prompt != SYSTEM_PROMPT:
            await storage.upsert_agent(user_id, AgentRecord(id=agent_id, user_id=user_id, data=AgentData(
                name="hakkaGPT", system_prompt=SYSTEM_PROMPT,
                context_config=ContextConfig(), react_config=ReActConfig(),
            )) if agent is None else agent.model_copy(update={
                "data": agent.data.model_copy(update={"system_prompt": SYSTEM_PROMPT})}))
        session_id = str(uuid4())
        # The dialect row goes first: if creating the session then fails, the
        # row names no session; a session never exists with the wrong dialect.
        if dialect != DEFAULT_DIALECT:
            await self.db(SessionSettingsStore(self.core.engine).set_dialect, session_id, user_id, dialect)
        # Untitled until its first completed reply (titles.py); native
        # auto-naming stays off, so only hakkaGPT's V1 rules name a session.
        await storage.upsert_session(user_id, agent_id, SessionConfig(
            name=UNTITLED, naming=SessionNaming(auto=False), workspace_id=session_id,
            chat_model_config=await storage.chat_model(user_id),
        ), session_id=session_id)
        return SessionResponse(session_id=session_id, dialect=dialect)

    async def set_dialect(self, session_id: str, user_id: str, dialect: str) -> SessionResponse:
        """Change the session's dialect; it applies from the session's next turn."""
        def write():
            self.sessions.require_active(session_id, user_id)
            SessionSettingsStore(self.core.engine).set_dialect(session_id, user_id, dialect)
        await self.db(write)
        return SessionResponse(session_id=session_id, dialect=dialect)

    def save_reply(self, request_id, reply):
        # A text column refuses U+0000 outright; the stored message drops it too (#44).
        reply = without_nul(reply)
        with Session(self.core.engine) as db, db.begin():
            receipt = db.get(TextReceipt, request_id)
            if receipt is None:
                db.add(TextReceipt(request_id=request_id, reply=reply))
            else:
                receipt.reply = reply

    def response(self, request_id) -> TextAcceptance:
        """The durable state of one request; frozen once it is terminal."""
        with Session(self.core.engine) as db, db.begin():
            request = db.get_one(Request, request_id)
            receipt = db.get(TextReceipt, request_id)
            if receipt is not None and receipt.response is not None:
                return TextAcceptance.model_validate(receipt.response)
            if request.state == RequestState.TERMINAL:
                # Concurrent readers of a finished request save one response:
                # create its receipt row if absent, then take that row's lock.
                if receipt is None:
                    db.execute(postgres_insert(TextReceipt).values(request_id=request_id).on_conflict_do_nothing())
                receipt = db.get(TextReceipt, request_id, with_for_update=True, populate_existing=True)
                if receipt is not None and receipt.response is not None:
                    return TextAcceptance.model_validate(receipt.response)
            cursor = db.get(SessionCursor, (request.user_id, request.agent_id, request.session_id))
            run = db.get(Run, request.run_id) if request.run_id else None
            reply = None
            if request.state == RequestState.TERMINAL:
                status = classify_run_outcome(db, run)
                reply = receipt.reply if status == "completed" and receipt is not None else None
                if status == "completed" and reply is None:
                    status = "failed"
            elif request.state in (RequestState.QUEUED, RequestState.WAITING_INPUT):
                # An utterance waiting for its final transcript reads as queued.
                status = "queued"
            else:
                # A missing local task does not prove interruption: recovery
                # must establish a stopped or unknown outcome.
                status = "interrupted" if run is None or run.state == RunState.RECOVERY else "running"
            # A Hakka voice turn's reply is the Hakka shown; these are its units, in order.
            units = read_turn_units(db, request_id) if reply is not None else []
            response = TextAcceptance(
                request_id=request_id, session_id=request.session_id, accepted_seq=request.accepted_seq,
                run_id=request.run_id, status=status, reply=reply, units=units or None,
                active_run_id=cursor.active_run_id if status == "queued" and cursor else None)
            if request.state == RequestState.TERMINAL:
                receipt.response = response.model_dump(mode="json")
            return response

    def _accepted(self, session_id, user_id, request_id):
        """Check the session; return the accepted request with this id, if any."""
        self.sessions.require_active(session_id, user_id)
        with Session(self.core.engine) as db:
            return db.get(Request, request_id)

    @asynccontextmanager
    async def _one_acceptance(self, request_id):
        """Accept one request id at a time, from duplicate lookup to dispatch."""
        while (busy := self._accepting.get(request_id)) is not None:
            await busy.wait()
        self._accepting[request_id] = done = asyncio.Event()
        try:
            yield
        finally:
            del self._accepting[request_id]
            done.set()

    async def _accept(self, data):
        """Accept and dispatch once; return this process's task for the request, if any."""
        request_id, session_id = str(data.request_id), str(data.session_id)
        existing = await self.db(self._accepted, session_id, data.user_id, request_id)
        if existing is not None:
            if (existing.user_id, existing.session_id, existing.text) != (data.user_id, session_id, data.text):
                raise ApiError(409, "request_id_conflict",
                                     "This request ID was already used for a different message.")
            return self._tasks.get(request_id)
        try:
            await self.manager.submit_text(user_id=data.user_id, agent_id=leader_id_for_user(data.user_id),
                                           session_id=session_id, request_id=request_id, text=data.text,
                                           pending_limit=self.settings.pending_input_limit)
        except PendingInputLimit as error:
            raise ApiError(429, "pending_input_limit",
                                 f"This session already has {error.limit} pending messages.") from error
        except (IdentityError, IntegrityError) as error:
            raise ApiError(409, "request_id_conflict",
                                 "This request ID was already used for a different message.") from error
        # Acceptance commits before dispatch; the Coordinator serializes sessions
        # and dispatches their next input only after saved-state/stop confirmation.
        self.begin_replay(request_id)
        ref = await self.manager.dispatch_next(self.manager.service, data.user_id,
                                               leader_id_for_user(data.user_id), session_id, owner_epoch=1)
        # Whoever starts a run registers its waiter, so a waiting submission still joins its turn.
        if ref is not None and ref.request_id not in self._tasks:
            dispatched = ref.request_id
            task = detached_task(self._run(ref), name=f"text:{dispatched}")
            self._tasks[dispatched] = task
            task.add_done_callback(lambda done: self._finished(dispatched, done))
        return self._tasks.get(request_id)

    def begin_replay(self, request_id):
        existing = self.replays.get(request_id)
        if existing is not None:
            return existing
        replay = LiveReplay()
        self.replays[request_id] = replay
        if len(self.replays) > REPLAY_REQUEST_LIMIT:
            _, evicted = self.replays.popitem(last=False)
            evicted.discard()  # The producing middleware may still hold it.
        return replay

    def add_subscriber(self, request_id, subscriber):
        followers = self.subscriptions.get(request_id, set())
        if len(followers) >= FOLLOWER_LIMIT or sum(map(len, self.subscriptions.values())) >= TOTAL_FOLLOWER_LIMIT:
            return False
        self.subscriptions.setdefault(request_id, set()).add(subscriber)
        return True

    def remove_subscriber(self, request_id, subscriber):
        followers = self.subscriptions.get(request_id)
        if followers is not None:
            followers.discard(subscriber)
            if not followers:
                self.subscriptions.pop(request_id, None)

    async def status(self, session_id, request_id, user_id) -> TextAcceptance:
        return await self.db(self._status, str(session_id), str(request_id), user_id)

    def _status(self, session_id, request_id, user_id):
        self.sessions.require_active(session_id, user_id)
        with Session(self.core.engine) as db:
            request = db.get(Request, request_id)
            if request is None or (request.session_id, request.user_id) != (session_id, user_id):
                raise ApiError(404, "request_not_found", "The request was not found.")
        return self.response(request_id)

    async def open_stream(self, data):
        request_id, session_id = str(data.request_id), str(data.session_id)
        # One acceptance at a time from duplicate lookup to registration: a
        # retry cannot replace the original subscriber or replay any prefix of its text.
        async with self._one_acceptance(request_id):
            existing = await self.db(self._accepted, session_id, data.user_id, request_id)
            subscriber = LiveSubscription() if existing is None else None
            if subscriber is not None and not self.add_subscriber(request_id, subscriber):
                subscriber = None
            try:
                await self._accept(data)
            except BaseException:
                if subscriber is not None:
                    self.remove_subscriber(request_id, subscriber)
                raise
        result = await self.db(self.response, request_id)
        if subscriber is None:
            return self._snapshot_stream(result)
        return self._live_stream(data, result, subscriber)

    async def _snapshot_stream(self, result):
        yield sse("sync_required", result.model_dump(mode="json"))

    async def _live_stream(self, data, accepted, subscriber, prefix=()):
        request_id = str(data.request_id)
        try:
            yield sse("accepted", accepted.model_dump(mode="json"))
            if prefix:
                await self.db(self.sessions.require_active, str(data.session_id), data.user_id)
            for frame in prefix:
                yield frame
            while True:
                result = await self.status(data.session_id, request_id, data.user_id)
                if subscriber.overflow:
                    yield sse("sync_required", result.model_dump(mode="json"))
                    return
                if not subscriber.queue.empty():
                    yield subscriber.queue.get_nowait()
                    continue
                if result.status not in ("queued", "running"):
                    yield sse("final", result.model_dump(mode="json"))
                    return
                try:
                    frame = await asyncio.wait_for(subscriber.queue.get(), timeout=1)
                except TimeoutError:
                    yield b": keepalive\n\n"
                else:
                    # Recheck visibility after waiting; deleted sessions must
                    # not keep delivering events already in flight.
                    await self.db(self.sessions.require_active, str(data.session_id), data.user_id)
                    yield frame
        except (SessionNotFound, SessionAccessDenied):
            return
        finally:
            self.remove_subscriber(request_id, subscriber)

    async def follow_stream(self, session_id, request_id, user_id):
        """Re-follow one request: its whole live text so far, then the rest, then `final`.

        A finished request gets only `final`. When the text so far can no
        longer be replayed in full, the stream is only `sync_required`.
        """
        # Prefix snapshot and registration have no await between them. The
        # status read before them may be stale; the live stream rechecks it.
        result = await self.status(session_id, request_id, user_id)
        request_id = str(request_id)
        if result.status not in ("queued", "running"):
            return self._final_stream(result)
        replay = self.replays.get(request_id)
        if (replay is None and result.status == "running") or (replay is not None and replay.overflow):
            return self._snapshot_stream(result)
        subscriber = LiveSubscription()
        if not self.add_subscriber(request_id, subscriber):
            return self._snapshot_stream(result)
        prefix = tuple(replay.frames) if replay is not None else ()
        data = SimpleNamespace(session_id=session_id, request_id=request_id, user_id=user_id)
        return self._live_stream(data, result, subscriber, prefix)

    async def _final_stream(self, result):
        yield sse("final", result.model_dump(mode="json"))

    async def pending(self, session_id, user_id) -> PendingRequests:
        return await self.db(self._pending, str(session_id), user_id)

    def _pending(self, session_id, user_id):
        self.sessions.require_active(session_id, user_id)
        agent_id = leader_id_for_user(user_id)
        with Session(self.core.engine) as db:
            rows = db.execute(select(Request.request_id, Request.text).where(
                Request.session_id == session_id, Request.user_id == user_id, Request.agent_id == agent_id,
                Request.state != RequestState.TERMINAL, Request.origin == "text",
            ).order_by(Request.accepted_seq)).all()
            cursor = db.get(SessionCursor, (user_id, agent_id, session_id))
            active_run_id = cursor.active_run_id if cursor else None
        requests = []
        for request_id, accepted_text in rows:
            # Reuse the durable status, including recovery and a request
            # finishing after the query above.
            response = self.response(request_id)
            if response.status in ("queued", "running"):
                requests.append({"request_id": response.request_id, "accepted_seq": response.accepted_seq,
                                 "text": accepted_text, "status": response.status, "run_id": response.run_id})
        return PendingRequests(requests=requests, active_run_id=active_run_id)

    async def promote(self, data) -> TextPromotionResponse:
        session_id, request_id = str(data.session_id), str(data.request_id)
        await self.db(self.sessions.require_active, session_id, data.user_id)
        try:
            status = await self.manager.promote(
                self.manager.service, user_id=data.user_id, agent_id=leader_id_for_user(data.user_id),
                session_id=session_id, request_id=request_id, command_id=str(data.command_id),
                expected_run_id=str(data.expected_run_id) if data.expected_run_id else None)
        except NoResultFound as error:
            raise ApiError(404, "request_not_found", "The request was not found.") from error
        except NotPromotable as error:
            raise ApiError(409, "request_not_promotable", "Only a queued text message can be promoted.") from error
        except IdentityError as error:
            raise ApiError(409, "command_id_conflict",
                           "This command ID was already used for a different operation.") from error
        # Resending a promotion repeats its answer: the stop it asked for stands.
        status = {"duplicate": "accepted"}.get(status, status)
        return TextPromotionResponse(request_id=request_id, session_id=session_id, status=status)

    async def cancel(self, data) -> TextCancellationResponse:
        session_id, run_id = str(data.session_id), str(data.expected_run_id)

        def owner_epoch():
            self.sessions.require_active(session_id, data.user_id)
            with Session(self.core.engine) as db:
                run = db.get(Run, run_id)
                if run is None or (run.user_id, run.agent_id, run.session_id) != (
                        data.user_id, leader_id_for_user(data.user_id), session_id):
                    return None
                return run.owner_epoch
        epoch = await self.db(owner_epoch)
        if epoch is None:
            return TextCancellationResponse(**data.model_dump(exclude={"user_id"}), status="stale")
        try:
            status = await self.db(self.core.request_cancel, command_id=str(data.command_id),
                                   expected_run_id=run_id, owner_epoch=epoch)
        except IdentityError as error:
            raise ApiError(409, "command_id_conflict",
                           "This command ID was already used for a different operation.") from error
        if status in {"accepted", "duplicate", "already_stopping"}:
            await self.manager.deliver_pending_cancels(self.manager.service, data.user_id,
                                                       leader_id_for_user(data.user_id), session_id)
        status = {"duplicate": "already_stopping", "already_terminal": "already_ended"}.get(status, status)
        return TextCancellationResponse(**data.model_dump(exclude={"user_id"}), status=status)

    def _finished(self, request_id, task):
        self._tasks.pop(request_id, None)
        if not task.cancelled():
            task.exception()  # retrieve errors even if the HTTP caller disconnected

    async def _run(self, ref):
        await self.manager.join_run(ref)
        return await self.db(self.response, ref.request_id)
