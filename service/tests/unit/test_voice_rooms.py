"""Removing revoked voice rooms: every room is tried, and a failed pass is retried (hakka_gateway/voice.py)."""
import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from livekit import api

from hakka_common.voice_pass import PassMetadata
from hakka_gateway import voice
from hakka_gateway.revocation import Revocation

SESSION = "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11"


def room(user, suffix, key="key-1"):
    meta = PassMetadata(user_id=user, session_id=SESSION, voice_language="zh", key_id=key,
                        credential_at="2026-11-18T10:00:00+00:00", pass_id="p", expires_at="2026-11-18T10:10:00+00:00")
    return SimpleNamespace(name=f"hakka-{user}-{SESSION}-{suffix}", metadata=meta.to_json())


class Database:
    """Answers the pass query: the users in `revoked` are revoked, the others admitted."""

    def __init__(self, revoked):
        self.revoked = revoked

    def connect(self):
        database = self

        class Connection:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                return False

            async def execute(self, _statement, params):
                reason = "user_revoked" if params["user_id"] in database.revoked else None
                return SimpleNamespace(scalar=lambda: reason)
        return Connection()


class LiveKit:
    def __init__(self, rooms, failing=(), list_failures=0):
        self.rooms, self.failing, self.list_failures = rooms, set(failing), list_failures
        self.deleted = []

    async def list_rooms(self, _request):
        if self.list_failures == "hang":
            await asyncio.sleep(3600)
        if self.list_failures:
            self.list_failures -= 1
            raise ConnectionError("LiveKit unreachable")
        return SimpleNamespace(rooms=self.rooms)

    async def delete_room(self, request):
        if request.room in self.failing:
            raise api.TwirpError("internal", "boom", status=500)
        self.deleted.append(request.room)


def rooms_of(livekit, revoked):
    rooms = voice.VoiceRooms(SimpleNamespace(), Database(revoked))
    rooms._api = SimpleNamespace(room=livekit)
    return rooms


async def test_only_rooms_whose_pass_was_revoked_are_deleted_and_others_are_left():
    livekit = LiveKit([room("a", "00000001"), room("b", "00000002"), SimpleNamespace(name="other-room", metadata=""),
                       SimpleNamespace(name="hakka-x-room", metadata='{"transport": "agent-service"}')])
    assert await rooms_of(livekit, {"a"}).reconcile() == 1
    assert livekit.deleted == [f"hakka-a-{SESSION}-00000001"]


async def test_one_room_that_cannot_be_deleted_does_not_keep_the_others():
    failing = f"hakka-a-{SESSION}-00000001"
    livekit = LiveKit([room("a", "00000001"), room("a", "00000002")], failing=[failing])
    with pytest.raises(api.TwirpError):
        await rooms_of(livekit, {"a"}).reconcile()
    assert livekit.deleted == [f"hakka-a-{SESSION}-00000002"]


async def test_a_revocation_retries_a_failed_pass(monkeypatch):
    livekit = LiveKit([room("a", "00000001")], list_failures=2)
    revocation = Revocation("user", "a", datetime.now(timezone.utc))
    await asyncio.wait_for(rooms_of(livekit, {"a"}).on_revocation(revocation), 5)
    assert livekit.deleted == [f"hakka-a-{SESSION}-00000001"]


async def test_a_revocation_gives_up_after_its_retry_window(monkeypatch):
    monkeypatch.setattr(voice, "REVOCATION_RETRY_SECONDS", 0.5)
    livekit = LiveKit([room("a", "00000001")], list_failures=100)
    with pytest.raises(ConnectionError):
        await rooms_of(livekit, {"a"}).on_revocation(Revocation("user", "a", datetime.now(timezone.utc)))


async def test_a_hung_attempt_is_cut_at_the_retry_deadline(monkeypatch):
    monkeypatch.setattr(voice, "REVOCATION_RETRY_SECONDS", 0.6)
    livekit = LiveKit([room("a", "00000001")], list_failures="hang")
    started = asyncio.get_running_loop().time()
    with pytest.raises(TimeoutError):
        await rooms_of(livekit, {"a"}).on_revocation(Revocation("user", "a", datetime.now(timezone.utc)))
    assert asyncio.get_running_loop().time() - started < 2
