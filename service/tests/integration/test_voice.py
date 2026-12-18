"""Voice turns through the Agent Service's voice routes, beside text, on the real stack (#12).

The voice worker's side of the protocol is driven here over HTTP exactly as
voice/hakka_voice/voice_bridge.py sends it; the worker itself is exercised
against these routes in test_voice_worker.py.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import text as sql

from hakka_gateway.keys import KeyStore

from .conftest import SERVICE_TOKEN
from .flows import eventually, new_session, reached, send, status

pytestmark = pytest.mark.integration

SERVICE = {"X-Service-Token": SERVICE_TOKEN}


class Voice:
    """One user's utterances, as the voice worker reports them."""

    def __init__(self, service, user_id, session_id):
        self.service, self.user_id, self.session_id = service, user_id, session_id

    async def session(self):
        response = await self.service.post("/internal/voice/session",
                                           json={"user_id": self.user_id, "session_id": self.session_id})
        assert response.status_code == 200, response.text
        return response.json()

    async def event(self, request_id, event, *, expect=200, **extra):
        response = await self.service.post("/internal/voice", json={
            "user_id": self.user_id, "session_id": self.session_id, "request_id": request_id, "event": event,
            **extra})
        assert response.status_code == expect, response.text
        return response.json()

    async def start(self, *, expect=200, expected_run_id="current"):
        request_id = str(uuid4())
        if expected_run_id == "current":
            expected_run_id = (await self.session())["active_run_id"]
        await self.event(request_id, "start", expect=expect, command_id=str(uuid4()),
                         expected_run_id=expected_run_id)
        return request_id

    async def utter(self, words, language="zh"):
        """A whole utterance: start, end, final. Returns its request ID."""
        request_id = await self.start()
        await self.event(request_id, "end")
        await self.event(request_id, "final", text=words, language=language, language_source="manual")
        return request_id

    async def outcome(self, request_id):
        async def final():
            response = await self.service.post("/internal/voice/status", json={
                "user_id": self.user_id, "session_id": self.session_id, "request_id": request_id})
            assert response.status_code == 200, response.text
            body = response.json()
            return body if body["status"] not in ("queued", "running") else None
        return await eventually(final)


@pytest.fixture
async def voice_user(running, api_key):
    user_id = f"voice-{uuid4().hex[:8]}"
    client = running.client(api_key[1], user_id)
    service = running.service_client(SERVICE)
    session_id = await new_session(client)
    yield client, Voice(service, user_id, session_id)
    await client.aclose()
    await service.aclose()


async def test_a_voice_turn_is_answered_and_stored_in_the_same_history_as_text(voice_user, stack):
    client, voice = voice_user
    request_id, stream = send(client, voice.session_id, "打字的問題")
    await stream
    spoken = await voice.utter("說出來的問題")
    outcome = await voice.outcome(spoken)
    assert (outcome["status"], outcome["reply"], outcome["failure"], outcome["tts_eligible"]) == (
        "completed", "回覆：說出來的問題", None, True)
    history = (await client.get(f"/api/v2/assistant/sessions/{voice.session_id}/messages")).json()["items"]
    texts = [block.get("text") for item in history for block in item.get("content", [])
             if isinstance(block, dict) and block.get("type") == "text"]
    assert texts == ["打字的問題", "回覆：打字的問題", "說出來的問題", "回覆：說出來的問題"]
    # The voice turn's model call carried the user's whole session, text turn included.
    call = next(entry for entry in stack.model_log if entry["request_id"] == spoken)
    assert call["user_texts"] == ["打字的問題", "說出來的問題"]


@pytest.mark.parametrize(("language", "instruction"), [
    ("zh", "使用者這一則是用華語說的語音，請用繁體華語回答。"),
    ("en", "The user spoke this message in English: answer in English."),
])
async def test_a_voice_turn_is_answered_in_the_language_it_was_spoken_in(voice_user, stack, language, instruction):
    client, voice = voice_user
    spoken = await voice.utter("Hello there" if language == "en" else "你好", language=language)
    await voice.outcome(spoken)
    _, typed = send(client, voice.session_id, "typed")
    await typed
    calls = {entry["user_texts"][-1]: entry["system"] for entry in stack.model_log
             if entry["session_id"] == voice.session_id}
    assert instruction in calls["Hello there" if language == "en" else "你好"]
    # A typed turn gets no voice instruction.
    assert "# 語音對話" not in calls["typed"]


async def test_speech_start_stops_the_running_turn_it_expects(voice_user, stack):
    client, voice = voice_user
    held, stream = send(client, voice.session_id, "[wait:long] 長篇回答")
    await reached(stack, "long")
    active = (await voice.session())["active_run_id"]
    assert active is not None
    spoken = await voice.start()
    assert (await status(client, voice.session_id, held))["status"] in ("running", "cancelled")
    stack.gates.release["long"].set()
    assert (await stream)[-1][1]["status"] == "cancelled"
    await voice.event(spoken, "end")
    await voice.event(spoken, "final", text="改問這個", language="zh", language_source="auto")
    assert (await voice.outcome(spoken))["reply"] == "回覆：改問這個"


async def test_speech_start_with_a_stale_expected_run_is_refused(voice_user, stack):
    client, voice = voice_user
    _, stream = send(client, voice.session_id, "[wait:busy] 忙")
    await reached(stack, "busy")
    await voice.start(expect=409, expected_run_id=None)
    await voice.start(expect=409, expected_run_id=str(uuid4()))
    stack.gates.release["busy"].set()
    assert (await stream)[-1][1]["status"] == "completed"


async def test_a_full_text_queue_does_not_block_speech_and_voice_is_answered_first(voice_user, stack):
    client, voice = voice_user
    _, running = send(client, voice.session_id, "[wait:hold] 進行中")
    await reached(stack, "hold")
    backlog = []
    for n in range(5):
        backlog.append(send(client, voice.session_id, f"排隊 {n}"))
        await eventually(lambda n=n: _pending_count(client, voice.session_id, n + 2))
    refused = await client.post("/api/v2/assistant/text/stream", json={
        "request_id": str(uuid4()), "session_id": voice.session_id, "text": "第七則"})
    assert refused.status_code == 429
    spoken = await voice.utter("語音插隊")
    stack.gates.release["hold"].set()
    assert (await voice.outcome(spoken))["reply"] == "回覆：語音插隊"
    await running
    for _, task in backlog:
        await task
    order = [entry["user_texts"][-1] for entry in stack.model_log if entry["session_id"] == voice.session_id]
    assert order == ["[wait:hold] 進行中", "語音插隊", *[f"排隊 {n}" for n in range(5)]]


async def test_text_typed_while_speaking_waits_for_the_utterance(voice_user, stack):
    client, voice = voice_user
    spoken = await voice.start()
    typed, stream = send(client, voice.session_id, "邊說邊打")
    # The utterance is waiting for its text: the typed message is queued behind it.
    await asyncio.sleep(0.5)
    assert (await status(client, voice.session_id, typed))["status"] == "queued"
    assert not [entry for entry in stack.model_log if entry["session_id"] == voice.session_id]
    await voice.event(spoken, "end")
    await voice.event(spoken, "final", text="先說完", language="zh", language_source="auto")
    await stream
    order = [entry["user_texts"][-1] for entry in stack.model_log if entry["session_id"] == voice.session_id]
    assert order == ["先說完", "邊說邊打"]


async def test_a_failed_or_abandoned_utterance_releases_the_text_behind_it(voice_user, stack):
    client, voice = voice_user
    spoken = await voice.start()
    typed, stream = send(client, voice.session_id, "後面的訊息")
    await asyncio.sleep(0.3)
    abandoned = await client.post("/api/v2/assistant/voice/abandon",
                                  json={"session_id": voice.session_id, "request_id": spoken})
    assert abandoned.status_code == 200, abandoned.text
    # It never became a turn: no run, so its outcome is unknown-to-the-model `interrupted`, with the reason.
    assert (abandoned.json()["status"], abandoned.json()["failure"]) == ("interrupted", "abandoned")
    assert (await stream)[-1][1]["reply"] == "回覆：後面的訊息"
    failed = await voice.start()
    await voice.event(failed, "failed")
    assert (await voice.outcome(failed))["failure"] == "failed"
    # A final after the failure never becomes a turn.
    late = await voice.event(failed, "final", text="太晚了", language="zh", language_source="auto")
    assert late["failure"] == "failed"


async def test_voice_has_its_own_queue_budget(voice_user, stack):
    client, voice = voice_user
    _, running = send(client, voice.session_id, "[wait:full] 進行中")
    await reached(stack, "full")
    run_id = (await voice.session())["active_run_id"]
    waiting = []
    for _ in range(5):
        request_id = str(uuid4())
        await voice.event(request_id, "start", command_id=str(uuid4()), expected_run_id=run_id)
        waiting.append(request_id)
    over = await voice.event(str(uuid4()), "start", expect=429, command_id=str(uuid4()), expected_run_id=run_id)
    assert over["error"] == "voice_pending_limit"
    for request_id in waiting:
        await voice.event(request_id, "abandoned")
    stack.gates.release["full"].set()
    await running


async def test_another_users_session_and_request_are_not_found(voice_user, running):
    client, voice = voice_user
    spoken = await voice.utter("我的")
    stranger = Voice(voice.service, "someone-else", voice.session_id)
    response = await voice.service.post("/internal/voice/session",
                                        json={"user_id": "someone-else", "session_id": voice.session_id})
    assert response.status_code == 404
    await stranger.event(spoken, "abandoned", expect=404)
    other = Voice(voice.service, voice.user_id, await new_session(client))
    await other.event(spoken, "abandoned", expect=404)


async def test_deleting_the_session_abandons_its_waiting_utterance(voice_user, sync_engine):
    client, voice = voice_user
    spoken = await voice.start()
    assert (await client.delete(f"/api/v2/assistant/sessions/{voice.session_id}")).status_code == 204
    with sync_engine.connect() as db:
        row = db.execute(sql("""SELECT r.state, v.failure FROM coordinator_requests r
                                JOIN coordinator_voice_inputs v USING (request_id) WHERE request_id = :r"""),
                         {"r": spoken}).one()
    assert tuple(row) == ("terminal", "abandoned")
    response = await voice.service.post("/internal/voice/session",
                                        json={"user_id": voice.user_id, "session_id": voice.session_id})
    assert response.status_code == 404


async def test_the_session_lookup_reports_the_sessions_dialect(voice_user):
    client, voice = voice_user
    assert (await voice.session())["dialect"] == "sixian"
    assert (await client.patch(f"/api/v2/assistant/sessions/{voice.session_id}",
                               json={"dialect": "hailu"})).status_code == 200
    assert (await voice.session())["dialect"] == "hailu"


async def _pending_count(client, session_id, count):
    response = await client.get(f"/api/v2/assistant/sessions/{session_id}/pending")
    return len(response.json()["requests"]) == count


# --- admission: a voice pass may join only while its key and user are not revoked ---


async def admission(service, user_id, session_id, key_id, credential_at):
    response = await service.post("/internal/voice/admission", json={
        "user_id": user_id, "session_id": session_id, "key_id": key_id,
        "credential_at": credential_at.isoformat()})
    assert response.status_code == 200, response.text
    return response.json()


async def test_admission_follows_key_and_user_revocations(running, stack_urls, sync_engine):
    store = KeyStore(stack_urls[0])
    key_id, key = store.issue("voice-admission")
    user_id = f"admit-{uuid4().hex[:8]}"
    client = running.client(key, user_id)
    service = running.service_client(SERVICE)
    try:
        session_id = await new_session(client)
        before = datetime.now(timezone.utc) - timedelta(seconds=5)
        assert await admission(service, user_id, session_id, key_id, before) == {"admitted": True, "reason": "ok"}
        assert (await client.post("/api/v2/auth/users/revoke")).status_code == 200
        with sync_engine.connect() as db:
            revoked_at = db.execute(sql("SELECT revoked_at FROM gateway_user_revocations WHERE user_id = :u"),
                                    {"u": user_id}).scalar_one()
        # A pass asked for before the revocation is refused; one asked for after it is admitted.
        assert await admission(service, user_id, session_id, key_id, before) == {
            "admitted": False, "reason": "user_revoked"}
        assert await admission(service, user_id, session_id, key_id, revoked_at) == {
            "admitted": False, "reason": "user_revoked"}
        after = revoked_at + timedelta(microseconds=1)
        assert (await admission(service, user_id, session_id, key_id, after))["admitted"] is True
        # Another user's or a deleted session is not admitted.
        assert (await admission(service, "someone-else", session_id, key_id, after))["reason"] == "session_not_found"
        # A first join is held to the pass's expiry; a rejoin (no expiry sent) is not.
        response = await service.post("/internal/voice/admission", json={
            "user_id": user_id, "session_id": session_id, "key_id": key_id,
            "credential_at": after.isoformat(), "expires_at": (after - timedelta(seconds=1)).isoformat()})
        assert response.json() == {"admitted": False, "reason": "pass_expired"}
        # A room the pass created before its expiry (a worker taking over a long call) is admitted.
        response = await service.post("/internal/voice/admission", json={
            "user_id": user_id, "session_id": session_id, "key_id": key_id, "credential_at": after.isoformat(),
            "expires_at": (after - timedelta(seconds=1)).isoformat(),
            "used_at": (after - timedelta(seconds=2)).isoformat()})
        assert response.json() == {"admitted": True, "reason": "ok"}
        response = await service.post("/internal/voice/admission", json={
            "user_id": user_id, "session_id": session_id, "key_id": key_id, "credential_at": after.isoformat(),
            "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat()})
        assert response.json() == {"admitted": True, "reason": "ok"}
        store.revoke(key_id)
        assert await admission(service, user_id, session_id, key_id, after) == {
            "admitted": False, "reason": "api_key_revoked"}
    finally:
        await client.aclose()
        await service.aclose()
        store.close()
