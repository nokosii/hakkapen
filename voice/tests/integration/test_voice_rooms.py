"""Voice passes on a real LiveKit: dispatch, the join check, and revocation (#12, Spec #7 R1-1).

A browser is played by a `livekit.rtc.Room` that joins with a pass from the
real gateway; the real voice worker is dispatched to the room. Revocations go
through the gateway (revoke user) and the key tool (revoke key).
"""
import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import pytest
from livekit import api, rtc

from hakka_voice.kit import FORBIDDEN_CALLER, SET_LANGUAGE_RPC

from .conftest import eventually

pytestmark = pytest.mark.integration

REMOVED_WITHIN = 10  # Spec #7 R1-1: a revoked user's or key's voice room is removed within 10 seconds


class Browser:
    """One participant: joins with a token and notes when the server disconnects it."""

    def __init__(self):
        self.room = rtc.Room()
        self.gone = asyncio.Event()
        self.gone_reason = None
        self.room.on("disconnected", self._disconnected)

    def _disconnected(self, reason):
        self.gone_reason = reason
        self.gone.set()

    async def join(self, url, token):
        await self.room.connect(url, token)
        return self

    def agent(self):
        return next((participant for participant in self.room.remote_participants.values()
                     if participant.kind == rtc.ParticipantKind.PARTICIPANT_KIND_AGENT), None)

    async def leave(self):
        if not self.gone.is_set():
            await self.room.disconnect()


async def new_pass(stack, key, user_id, session_id=None, language="zh"):
    async with stack.client(key, user_id) as client:
        if session_id is None:
            response = await client.post("/api/v2/assistant/sessions")
            assert response.status_code == 201, response.text
            session_id = response.json()["session_id"]
        response = await client.post("/api/v2/assistant/voice/pass",
                                     json={"session_id": session_id, "voice_language": language})
    assert response.status_code == 201, response.text
    return response.json()


async def joined_with_agent(stack, voice_pass, timeout=20):
    browser = await Browser().join(voice_pass["url"], voice_pass["token"])
    await eventually(lambda: browser.agent() is not None, timeout=timeout)
    return browser


async def refused(stack, voice_pass, timeout=15):
    """Join with ``voice_pass``; it must be removed from the room, with no conversation started."""
    browser = Browser()
    try:
        await browser.join(voice_pass["url"], voice_pass["token"])
    except rtc.ConnectError:
        return "connect_refused"
    await asyncio.wait_for(browser.gone.wait(), timeout)
    return browser.gone_reason


async def rooms(stack):
    async with api.LiveKitAPI(stack.livekit_url.replace("ws://", "http://"), stack.livekit_key,
                              stack.livekit_secret) as livekit:
        return {room.name: room for room in (await livekit.room.list_rooms(api.ListRoomsRequest())).rooms}


async def test_a_pass_dispatches_the_voice_agent_and_the_room_carries_the_pass(stack, worker, user):
    _, key, user_id = user
    voice_pass = await new_pass(stack, key, user_id, language="en")
    browser = await joined_with_agent(stack, voice_pass)
    try:
        assert browser.room.name == voice_pass["room"]
        assert browser.room.local_participant.identity == user_id
        # The room was created from the pass's room configuration, metadata included.
        room = (await rooms(stack))[voice_pass["room"]]
        metadata = json.loads(room.metadata)
        assert (metadata["user_id"], metadata["session_id"], metadata["voice_language"]) == (
            user_id, voice_pass["session_id"], "en")
        # The agent is in the room before its admission check is logged.
        await eventually(lambda: b"voice_pass_admitted" in worker.read_bytes())
    finally:
        await browser.leave()


async def test_the_set_language_rpc_applies_only_a_newer_seq_and_only_from_the_rooms_user(stack, worker, user):
    _, key, user_id = user
    voice_pass = await new_pass(stack, key, user_id)
    browser = await joined_with_agent(stack, voice_pass)
    try:
        agent = browser.agent().identity

        async def select(participant, language, seq):
            return json.loads(await participant.perform_rpc(
                destination_identity=agent, method=SET_LANGUAGE_RPC,
                payload=json.dumps({"language": language, "seq": seq})))

        local = browser.room.local_participant

        async def answering():
            # The agent joins the room a moment before it registers its methods.
            try:
                await local.perform_rpc(destination_identity=agent, method=SET_LANGUAGE_RPC, payload="{}")
            except rtc.RpcError as error:
                return error.code != rtc.RpcError.ErrorCode.UNSUPPORTED_METHOD
            return True
        await eventually(answering)
        assert await select(local, "en", 2) == {"language": "en", "seq": 2, "applied": True}
        assert await select(local, "auto", 1) == {"language": "en", "seq": 2, "applied": False}
        assert await select(local, "hak", 3) == {"language": "hak", "seq": 3, "applied": True}
        # Another participant in the room (an observer token, not a pass) is refused.
        observer_token = (api.AccessToken(stack.livekit_key, stack.livekit_secret).with_identity("observer")
                          .with_grants(api.VideoGrants(room_join=True, room=voice_pass["room"])).to_jwt())
        observer = await Browser().join(voice_pass["url"], observer_token)
        try:
            await eventually(lambda: agent in observer.room.remote_participants)
            with pytest.raises(rtc.RpcError) as refusal:
                await select(observer.room.local_participant, "zh", 9)
            assert refusal.value.code == FORBIDDEN_CALLER
        finally:
            await observer.leave()
        assert await select(local, "zh", 4) == {"language": "zh", "seq": 4, "applied": True}
    finally:
        await browser.leave()


async def test_a_participant_who_is_not_the_passes_user_is_removed(stack, worker, user):
    _, key, user_id = user
    voice_pass = await new_pass(stack, key, user_id)
    claims = api.TokenVerifier(stack.livekit_key, stack.livekit_secret).verify(voice_pass["token"])
    # The same pass and room, but joining as somebody else.
    forged = (api.AccessToken(stack.livekit_key, stack.livekit_secret).with_identity("intruder")
              .with_metadata(claims.metadata)
              .with_grants(api.VideoGrants(room_join=True, room=voice_pass["room"]))
              .with_room_config(claims.room_config).to_jwt())
    assert await refused(stack, {**voice_pass, "token": forged}) == rtc.DisconnectReason.ROOM_DELETED


async def test_revoking_the_user_removes_the_room_within_10_seconds_and_refuses_old_passes(stack, worker, user):
    _, key, user_id = user
    joined_pass = await new_pass(stack, key, user_id)
    unused_pass = await new_pass(stack, key, user_id, session_id=joined_pass["session_id"])
    browser = await joined_with_agent(stack, joined_pass)
    async with stack.client(key, user_id) as server:
        assert (await server.post("/api/v2/auth/users/revoke")).status_code == 200
    revoked = time.monotonic()
    await asyncio.wait_for(browser.gone.wait(), REMOVED_WITHIN)
    assert time.monotonic() - revoked <= REMOVED_WITHIN
    assert browser.gone_reason == rtc.DisconnectReason.ROOM_DELETED
    assert joined_pass["room"] not in await rooms(stack)
    # Passes issued before the revocation are refused: the unused one, and the joined one used again.
    assert await refused(stack, unused_pass) == rtc.DisconnectReason.ROOM_DELETED
    assert await refused(stack, joined_pass) == rtc.DisconnectReason.ROOM_DELETED
    # A pass asked for after the revocation works.
    fresh = await joined_with_agent(stack, await new_pass(stack, key, user_id,
                                                          session_id=joined_pass["session_id"]))
    await asyncio.sleep(2)
    assert not fresh.gone.is_set()
    await fresh.leave()


async def test_revoking_the_api_key_removes_rooms_of_its_tokens_and_refuses_its_passes(stack, worker, user):
    key_id, key, user_id = user
    async with stack.client(key, user_id) as server:
        session_id = (await server.post("/api/v2/assistant/sessions")).json()["session_id"]
        token = (await server.post("/api/v2/auth/tokens")).json()["token"]
    # The browser's own token, exchanged from the key, asks for the passes.
    joined_pass = await new_pass(stack, token, None, session_id=session_id)
    unused_pass = await new_pass(stack, token, None, session_id=session_id)
    browser = await joined_with_agent(stack, joined_pass)
    # Another key's room of the same user stays.
    other_key_id, other_key = stack.issue_key()
    other = await joined_with_agent(stack, await new_pass(stack, other_key, user_id, session_id=session_id))
    try:
        await asyncio.to_thread(stack.revoke_key, key_id)
        revoked = time.monotonic()
        await asyncio.wait_for(browser.gone.wait(), REMOVED_WITHIN)
        assert time.monotonic() - revoked <= REMOVED_WITHIN
        assert await refused(stack, unused_pass) == rtc.DisconnectReason.ROOM_DELETED
        # Rejoining with the pass that was in the removed room is refused too.
        assert await refused(stack, joined_pass) == rtc.DisconnectReason.ROOM_DELETED
        assert not other.gone.is_set()
    finally:
        await other.leave()


async def test_a_pass_for_a_deleted_session_is_refused_at_join(stack, worker, user):
    _, key, user_id = user
    voice_pass = await new_pass(stack, key, user_id)
    async with stack.client(key, user_id) as server:
        assert (await server.delete(f"/api/v2/assistant/sessions/{voice_pass['session_id']}")).status_code == 204
    assert await refused(stack, voice_pass) == rtc.DisconnectReason.ROOM_DELETED




async def test_a_valid_pass_rejoins_its_room_and_the_conversation_goes_on(stack, worker, user):
    _, key, user_id = user
    voice_pass = await new_pass(stack, key, user_id)
    browser = await joined_with_agent(stack, voice_pass)
    agent = browser.agent().identity
    await browser.leave()
    # A reconnect with the same pass, while the room still exists: checked again and admitted.
    again = await Browser().join(voice_pass["url"], voice_pass["token"])
    try:
        await eventually(lambda: agent in {p.identity for p in again.room.remote_participants.values()})
        await asyncio.sleep(2)
        assert not again.gone.is_set()
        assert b"voice_rejoin_check_failed" not in worker.read_bytes()
    finally:
        await again.leave()


def resigned(stack, voice_pass, *, ttl, **metadata_changes):
    """The pass's own token, signed again like the gateway's with a changed lifetime or metadata."""
    claims = api.TokenVerifier(stack.livekit_key, stack.livekit_secret).verify(voice_pass["token"])
    metadata = json.dumps({**json.loads(claims.metadata), **metadata_changes}, separators=(",", ":"))
    return (api.AccessToken(stack.livekit_key, stack.livekit_secret).with_identity(claims.identity)
            .with_metadata(metadata).with_grants(claims.video).with_room_config(claims.room_config)
            .with_ttl(ttl).to_jwt())


async def test_an_unused_pass_cannot_join_after_it_expires(stack, worker, user):
    _, key, user_id = user
    voice_pass = await new_pass(stack, key, user_id)
    # LiveKit refuses a token well past its expiry...
    with pytest.raises(rtc.ConnectError):
        await Browser().join(voice_pass["url"], resigned(stack, voice_pass, ttl=timedelta(seconds=-120)))
    # ...but allows about a minute of clock leeway, so the worker holds a first join to the
    # pass's own expiry, on the database clock: a pass expired a second ago is removed.
    expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    token = resigned(stack, voice_pass, ttl=timedelta(minutes=10), expires_at=expired)
    assert await refused(stack, {**voice_pass, "token": token}) == rtc.DisconnectReason.ROOM_DELETED
    assert b'"reason": "pass_expired"' in worker.read_bytes()
    # The real pass is still within its 10 minutes.
    browser = await joined_with_agent(stack, voice_pass)
    await browser.leave()
