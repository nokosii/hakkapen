"""Stopping answers with a confirmed result; a confirmed stop ends `cancelled`, never `interrupted`."""
import asyncio
from uuid import uuid4

import pytest

from .flows import eventually, new_session, pending, reached, send, status

pytestmark = pytest.mark.integration

CANCEL = "/api/v2/assistant/text/cancel"


async def running_run(client, session_id):
    async def check():
        listed = await pending(client, session_id)
        return listed["active_run_id"] if listed["requests"] and listed["requests"][0]["status"] == "running" \
            else None
    return await eventually(check)


async def test_stop_is_accepted_then_already_stopping_and_the_turn_ends_cancelled(running, api_key, stack):
    async with running.client(api_key[1], "user-stop") as client:
        session_id = await new_session(client)
        request_id, done = send(client, session_id, "[wait:st1][slowstop:st1-stop] 說個很長的故事")
        await reached(stack, "st1")
        run_id = await running_run(client, session_id)
        queued_id, queued_done = send(client, session_id, "下一則")
        await eventually(lambda: _queued(client, session_id))
        first_command = str(uuid4())
        first = await client.post(CANCEL, json={"session_id": session_id, "command_id": first_command,
                                                "expected_run_id": run_id})
        # The run is still cleaning up: a second stop finds it stopping.
        second = await client.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                                 "expected_run_id": run_id})
        resent = await client.post(CANCEL, json={"session_id": session_id, "command_id": first_command,
                                                 "expected_run_id": run_id})
        while_stopping = await status(client, session_id, request_id)
        stack.gates.release["st1-stop"].set()
        stream, queued_stream = await asyncio.gather(done, queued_done)
        ended = await client.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                                "expected_run_id": run_id})
        final_status = await status(client, session_id, request_id)

    assert first.status_code == 200
    assert first.json() == {"session_id": session_id, "command_id": first_command, "expected_run_id": run_id,
                            "status": "accepted"}
    assert second.json()["status"] == "already_stopping"
    assert resent.json()["status"] == "already_stopping"
    # Until the run has really stopped, the request is not reported as stopped.
    assert while_stopping["status"] == "running"
    assert stream[-1][0] == "final" and stream[-1][1]["status"] == "cancelled"
    assert final_status["status"] == "cancelled" and final_status["reply"] is None
    assert ended.json()["status"] == "already_ended"
    # The next queued message starts after the stop.
    assert queued_stream[-1][1]["status"] == "completed"
    assert [call["request_id"] for call in stack.model_log] == [request_id, queued_id]


async def _queued(client, session_id):
    listed = await pending(client, session_id)
    return any(r["status"] == "queued" for r in listed["requests"])


async def test_stopping_a_finished_run_is_already_ended_and_its_outcome_stands(running, api_key):
    async with running.client(api_key[1], "user-stop-ended") as client:
        session_id = await new_session(client)
        request_id, done = send(client, session_id, "很快就答完")
        stream = await done
        response = await client.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                                   "expected_run_id": stream[-1][1]["run_id"]})
        after = await status(client, session_id, request_id)

    assert response.json()["status"] == "already_ended"
    assert after["status"] == "completed"


async def test_stopping_an_unknown_or_foreign_run_is_stale(running, api_key, stack):
    async with running.client(api_key[1], "user-stop-owner") as owner, \
            running.client(api_key[1], "user-stop-other") as other:
        session_id = await new_session(owner)
        other_session = await new_session(other)
        request_id, done = send(owner, session_id, "[wait:st3] 別人停不了")
        await reached(stack, "st3")
        run_id = await running_run(owner, session_id)
        unknown = await owner.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                                 "expected_run_id": str(uuid4())})
        # Another user naming this run in their own session cannot stop it.
        foreign = await other.post(CANCEL, json={"session_id": other_session, "command_id": str(uuid4()),
                                                 "expected_run_id": run_id})
        # Nor can they name the owner's session.
        hidden = await other.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                                "expected_run_id": run_id})
        still = await status(owner, session_id, request_id)
        stack.gates.release["st3"].set()
        stream = await done

    assert unknown.json()["status"] == "stale"
    assert foreign.json()["status"] == "stale"
    assert hidden.status_code == 404 and hidden.json()["error"] == "session_not_found"
    assert still["status"] == "running"
    assert stream[-1][1]["status"] == "completed"


async def test_a_stop_that_lands_while_the_turn_is_being_prepared_ends_cancelled(running, api_key, stack):
    async with running.client(api_key[1], "user-stop-early") as client:
        session_id = await new_session(client)
        stack.gates.preparing[session_id] = "prep"
        request_id, done = send(client, session_id, "馬上停掉")
        await reached(stack, "prep")
        run_id = await running_run(client, session_id)
        stopped = await client.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                                  "expected_run_id": run_id})
        stack.gates.release["prep"].set()
        stream = await done
        # The session moves on: the next message is answered normally.
        _, next_done = send(client, session_id, "下一則照常回答")
        next_stream = await next_done
        final_status = await status(client, session_id, request_id)
        again = await client.post(CANCEL, json={"session_id": session_id, "command_id": str(uuid4()),
                                                "expected_run_id": run_id})

    assert stopped.json()["status"] == "accepted"
    # Nothing ran, so nothing reached the model; the confirmed stop is the outcome.
    assert stream[-1][0] == "final" and stream[-1][1]["status"] == "cancelled"
    assert final_status["status"] == "cancelled"
    assert again.json()["status"] == "already_ended"
    assert request_id not in [call["request_id"] for call in stack.model_log]
    assert next_stream[-1][1]["status"] == "completed"
