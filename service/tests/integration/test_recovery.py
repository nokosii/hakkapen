"""Startup recovery ends what a stopped process left running, and never revives deleted sessions."""
import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from hakka_service.coordinator import Coordinator
from hakka_service.identity import leader_id_for_user

from .sse import events

pytestmark = pytest.mark.integration


@pytest.fixture
def coordinator(stack_urls):
    core = Coordinator(make_url(stack_urls[0]).set(drivername="postgresql+psycopg").render_as_string(
        hide_password=False), threads=1)
    yield core
    core.close()


async def test_a_run_left_running_by_a_dead_process_ends_interrupted_and_the_queue_moves_on(
        stack, api_key, coordinator, sync_engine):
    user_id = f"user-{uuid4().hex[:8]}"
    async with stack.running() as running, running.client(api_key[1], user_id) as client:
        session_id = (await client.post("/api/v2/assistant/sessions")).json()["session_id"]
    # A process accepted and started this run, then died before any receipt.
    agent_id = leader_id_for_user(user_id)
    stranded, waiting = str(uuid4()), str(uuid4())
    for request_id, message in ((stranded, "被中斷的一則"), (waiting, "排隊中的一則")):
        coordinator.submit_text(user_id=user_id, agent_id=agent_id, session_id=session_id,
                                request_id=request_id, text=message)
    run = coordinator.allocate_next(user_id=user_id, agent_id=agent_id, session_id=session_id, owner_epoch=1)
    assert coordinator.admit_run(run_id=run.run_id, request_id=stranded, owner_epoch=1, user_id=user_id,
                                 agent_id=agent_id, session_id=session_id) == "accepted"

    async with stack.running() as running, running.client(api_key[1], user_id) as client:
        resent = events((await client.post("/api/v2/assistant/text/stream", json={
            "request_id": stranded, "session_id": session_id, "text": "被中斷的一則"})).text)
        # Recovery dispatches the queued message; wait for its turn to end.
        for _ in range(100):
            with sync_engine.connect() as db:
                if db.scalar(text("SELECT state FROM coordinator_requests WHERE request_id=:id"),
                             {"id": waiting}) == "terminal":
                    break
            await asyncio.sleep(.1)
        queued = events((await client.post("/api/v2/assistant/text/stream", json={
            "request_id": waiting, "session_id": session_id, "text": "排隊中的一則"})).text)

    assert resent == [("sync_required", resent[0][1])] and resent[0][1]["status"] == "interrupted"
    assert queued[0][0] == "sync_required" and queued[0][1]["status"] == "completed"
    with sync_engine.connect() as db:
        assert db.scalar(text("SELECT state FROM coordinator_requests WHERE request_id=:id"),
                         {"id": stranded}) == "terminal"
    assert stranded not in [call["request_id"] for call in stack.model_log]
    assert waiting in [call["request_id"] for call in stack.model_log]


def test_deleted_sessions_and_foreign_assistants_are_never_dispatched_after_recovery(coordinator, sync_engine):
    user_id = f"user-{uuid4().hex[:8]}"
    leader = leader_id_for_user(user_id)
    deleted, live, foreign = str(uuid4()), str(uuid4()), str(uuid4())
    for session_id, agent_id in ((deleted, leader), (live, leader), (foreign, "some-other-agent")):
        coordinator.submit_text(user_id=user_id, agent_id=agent_id, session_id=session_id,
                                request_id=str(uuid4()), text="排隊")
    with sync_engine.begin() as db:
        db.execute(text("INSERT INTO hakka_session_tombstones (session_id, user_id) VALUES (:s, :u)"),
                   {"s": deleted, "u": user_id})

    sources = {source for source in coordinator.queued_sources() if source[0] == user_id}
    assert sources == {(user_id, leader, live)}
