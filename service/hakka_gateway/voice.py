"""Voice passes and the removal of revoked voice rooms (#12, Spec #7 R1-1).

A voice pass is a LiveKit access token for one new room named after its user
and session (`hakka_common/voice_pass.py`). Its participant and room metadata
carry the pass's identity: user, session, starting language, the API key
behind it and the database time of the credential that asked for it.

`VoiceRooms` removes the rooms of passes that are no longer valid. It reacts to
every revocation the `RevocationWatch` announces (any gateway process, within
about a second), re-checks all rooms at startup and every
`voice_reconcile_seconds`, and is idempotent, so every gateway process may do
the same. A room is deleted through the LiveKit server API, which disconnects
everyone in it; the voice worker's job then ends. Rooms of other services on
the same LiveKit (no `hakka-` prefix or no hakkaGPT pass metadata) are never touched.
"""
import asyncio
import logging
import secrets
from datetime import timedelta
from uuid import uuid4

from livekit import api
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from hakka_common.logs import detached_task
from hakka_common.voice_pass import (AGENT_NAME, REVOKED_REASON, ROOM_PREFIX, PassMetadata, revoked_params,
                                     room_name)

from .revocation import Revocation

logger = logging.getLogger(__name__)

# Each LiveKit call gets this long; a hung server never holds back later revocations.
LIVEKIT_CALL_TIMEOUT = 2
# A revocation's rooms must go within 10 seconds of it (Spec #7 R1-1); it reaches this
# process within about a second, so a failed pass is retried for this long.
REVOCATION_RETRY_SECONDS = 7


def configured(settings) -> bool:
    return bool(settings.livekit_api_key and settings.livekit_api_secret.get_secret_value())


async def issue_pass(settings, engine: AsyncEngine, *, user_id: str, session_id: str, voice_language: str,
                     key_id: str, credential_at) -> dict:
    """A voice pass: the LiveKit token and where to use it."""
    async with engine.connect() as db:
        now = (await db.execute(select(func.now()))).scalar_one()
    ttl = timedelta(seconds=settings.voice_pass_ttl_seconds)
    room = room_name(user_id, session_id, secrets.token_hex(4))
    metadata = PassMetadata(user_id=user_id, session_id=session_id, voice_language=voice_language,
                            key_id=key_id, credential_at=credential_at.isoformat(), pass_id=str(uuid4()),
                            expires_at=(now + ttl).isoformat()).to_json()
    token = (
        api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret.get_secret_value())
        .with_identity(user_id)
        .with_metadata(metadata)
        .with_ttl(ttl)
        .with_grants(api.VideoGrants(room_join=True, room=room, can_publish=True, can_subscribe=True,
                                     can_publish_data=True, can_update_own_metadata=False))
        # The room carries the pass too, so rooms can be checked without listing participants.
        .with_room_config(api.RoomConfiguration(metadata=metadata,
                                                agents=[api.RoomAgentDispatch(agent_name=AGENT_NAME)]))
        .to_jwt()
    )
    return {"token": token, "url": settings.livekit_public_url, "room": room, "session_id": session_id,
            "voice_language": voice_language, "expires_at": now + ttl}


class VoiceRooms:
    def __init__(self, settings, engine: AsyncEngine):
        self.settings, self.engine = settings, engine
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._api: api.LiveKitAPI | None = None

    async def start(self, revocations) -> None:
        if not configured(self.settings):
            return
        self._api = api.LiveKitAPI(self.settings.livekit_url, self.settings.livekit_api_key,
                                   self.settings.livekit_api_secret.get_secret_value())
        revocations.subscribe(self.on_revocation)
        self._task = detached_task(self._reconcile_forever(), name="gateway-voice-rooms")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        if self._api is not None:
            await self._api.aclose()
            self._api = None

    async def on_revocation(self, revocation: Revocation) -> None:
        """Remove the rooms this revocation ends; every pass of every room is re-checked.

        A pass that fails (LiveKit or the database unreachable) is retried with a short
        backoff for REVOCATION_RETRY_SECONDS; then the periodic pass takes over.
        """
        deadline = asyncio.get_running_loop().time() + REVOCATION_RETRY_SECONDS
        delay = 0.2
        while True:
            try:
                # Each attempt, lock wait and database included, ends by the deadline.
                async with asyncio.timeout(max(deadline - asyncio.get_running_loop().time(), 0.5)):
                    removed = await self.reconcile()
            except Exception as failure:
                if asyncio.get_running_loop().time() + delay >= deadline:
                    raise
                logger.warning("voice_rooms_reconcile_retry", extra={"trigger": revocation.kind,
                                                                     "exc_type": type(failure).__name__})
                await asyncio.sleep(delay)
                delay = min(delay * 2, 2)
                continue
            logger.info("voice_rooms_reconciled", extra={"trigger": revocation.kind, "removed": removed})
            return

    async def _reconcile_forever(self) -> None:
        while True:
            try:
                await self.reconcile()
            except Exception as failure:
                logger.warning("voice_rooms_reconcile_failed", exc_info=failure)
            await asyncio.sleep(self.settings.voice_reconcile_seconds)

    async def reconcile(self) -> int:
        """Delete every hakkaGPT voice room whose pass is no longer valid; return how many."""
        async with self._lock:
            async with asyncio.timeout(LIVEKIT_CALL_TIMEOUT):
                rooms = (await self._api.room.list_rooms(api.ListRoomsRequest())).rooms
            passes = {}
            for room in rooms:
                meta = PassMetadata.from_json(room.metadata) if room.name.startswith(ROOM_PREFIX) else None
                if meta is not None:
                    passes[room.name] = meta
            if not passes:
                return 0
            async with self.engine.connect() as db:
                revoked = {name: reason for name, meta in passes.items()
                           if (reason := (await db.execute(REVOKED_REASON, revoked_params(
                               key_id=meta.key_id, user_id=meta.user_id, credential_at=meta.credential_at))).scalar())}
            async def delete(name):
                try:
                    async with asyncio.timeout(LIVEKIT_CALL_TIMEOUT):
                        await self._api.room.delete_room(api.DeleteRoomRequest(room=name))
                except api.TwirpError as error:
                    if error.code != "not_found":
                        raise
                logger.info("voice_room_removed", extra={"room": name, "reason": revoked[name],
                                                         "user_id": passes[name].user_id,
                                                         "key_id": passes[name].key_id})

            # All at once: one room that cannot be deleted neither delays nor keeps the others.
            results = await asyncio.gather(*(delete(name) for name in revoked), return_exceptions=True)
            failed = {name: result for name, result in zip(revoked, results) if isinstance(result, BaseException)}
            if failed:
                logger.warning("voice_rooms_not_removed", extra={"rooms": sorted(failed)})
                raise next(iter(failed.values()))
            return len(revoked)
