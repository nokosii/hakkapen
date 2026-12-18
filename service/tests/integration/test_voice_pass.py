"""The voice pass endpoint and the pass's content, field by field (#12, Spec #7 voice pass)."""
import json
from datetime import datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from livekit import api

from .flows import new_session

pytestmark = pytest.mark.integration

LIVEKIT_KEY = "integration-livekit-key"
LIVEKIT_SECRET = "integration-livekit-secret-0123456789abcdef"  # gitleaks:allow (fake test value)
# Nothing listens here: issuing a pass never calls LiveKit.
LIVEKIT = dict(livekit_url="http://127.0.0.1:9", livekit_public_url="wss://voice.example.test",
               livekit_api_key=LIVEKIT_KEY, livekit_api_secret=LIVEKIT_SECRET)
PASS = "/api/v2/assistant/voice/pass"


@pytest.fixture
async def gateway(stack):
    async with stack.running(**LIVEKIT) as running:
        yield running


async def test_a_pass_admits_only_its_user_to_a_new_room_of_the_session(gateway, api_key):
    key_id, key = api_key
    user_id = f"user-{uuid4().hex[:6]}:a.b@c"
    async with gateway.client(key, user_id) as client:
        session_id = await new_session(client)
        response = await client.post(PASS, json={"session_id": session_id, "voice_language": "en"})
    assert response.status_code == 201, response.text
    body = response.json()
    claims = api.TokenVerifier(LIVEKIT_KEY, LIVEKIT_SECRET).verify(body["token"])
    raw = jwt.decode(body["token"], options={"verify_signature": False})

    # The room name carries the user and the session, and is new for each pass.
    assert body["room"].startswith(f"hakka-{user_id}-{session_id}-") and len(body["room"].rsplit("-", 1)[1]) == 8
    assert (body["session_id"], body["voice_language"], body["url"]) == (session_id, "en",
                                                                          "wss://voice.example.test")
    # The participant identity is the user ID; the grant is for this room only, and fixed metadata.
    assert claims.identity == user_id
    assert claims.video.room_join is True and claims.video.room == body["room"]
    assert claims.video.can_update_own_metadata is False and not claims.video.room_admin
    assert not claims.video.room_create and not claims.video.room_list
    # The metadata carries the session, the starting language and the credential behind the pass.
    metadata = json.loads(claims.metadata)
    assert metadata["transport"] == "hakkagpt-voice"
    assert (metadata["user_id"], metadata["session_id"], metadata["voice_language"], metadata["key_id"]) == (
        user_id, session_id, "en", key_id)
    datetime.fromisoformat(metadata["credential_at"])
    # The pass's own expiry, which the worker holds a first join to.
    assert abs((datetime.fromisoformat(metadata["expires_at"])
                - datetime.fromisoformat(body["expires_at"])).total_seconds()) < 1
    # The room is dispatched to hakkaGPT's voice agent, and carries the same pass.
    assert [agent.agent_name for agent in claims.room_config.agents] == ["hakkagpt-voice"]
    assert json.loads(claims.room_config.metadata) == metadata
    # Unused, the pass dies after 10 minutes.
    assert raw["exp"] - raw["nbf"] == 600
    expires_at = datetime.fromisoformat(body["expires_at"])
    assert abs((expires_at - datetime.fromtimestamp(raw["exp"], expires_at.tzinfo)).total_seconds()) < 5
    assert body["room"] != (await _another_pass(gateway, key, user_id, session_id))["room"]


async def _another_pass(gateway, key, user_id, session_id):
    async with gateway.client(key, user_id) as client:
        response = await client.post(PASS, json={"session_id": session_id})
    assert response.status_code == 201
    return response.json()


async def test_a_user_token_gets_a_pass_for_its_own_user_and_the_default_language(gateway, api_key):
    _, key = api_key
    user_id = f"user-{uuid4().hex[:6]}"
    async with gateway.client(key, user_id) as server:
        session_id = await new_session(server)
        token = (await server.post("/api/v2/auth/tokens")).json()["token"]
    async with gateway.client(token) as browser:
        response = await browser.post(PASS, json={"session_id": session_id})
    assert response.status_code == 201, response.text
    claims = api.TokenVerifier(LIVEKIT_KEY, LIVEKIT_SECRET).verify(response.json()["token"])
    assert claims.identity == user_id
    assert json.loads(claims.metadata)["voice_language"] == "zh"


@pytest.mark.parametrize("language", ["zh", "hak", "en", "auto"])
async def test_every_starting_language_can_be_chosen(gateway, api_key, language):
    _, key = api_key
    async with gateway.client(key, f"user-{uuid4().hex[:6]}") as client:
        session_id = await new_session(client)
        response = await client.post(PASS, json={"session_id": session_id, "voice_language": language})
    assert response.status_code == 201
    claims = api.TokenVerifier(LIVEKIT_KEY, LIVEKIT_SECRET).verify(response.json()["token"])
    assert json.loads(claims.metadata)["voice_language"] == language


async def test_a_pass_is_only_for_the_users_own_live_session(gateway, api_key):
    _, key = api_key
    async with gateway.client(key, "owner-1") as owner, gateway.client(key, "other-1") as other:
        session_id = await new_session(owner)
        for client, body in ((other, {"session_id": session_id}),
                             (owner, {"session_id": str(uuid4())})):
            response = await client.post(PASS, json=body)
            assert (response.status_code, response.json()["error"]) == (404, "session_not_found")
        assert (await owner.delete(f"/api/v2/assistant/sessions/{session_id}")).status_code == 204
        response = await owner.post(PASS, json={"session_id": session_id})
        assert response.status_code == 404
        response = await owner.post(PASS, json={"session_id": session_id, "voice_language": "fr"})
        assert response.status_code == 422


async def test_without_a_credential_or_voice_configuration_there_is_no_pass(gateway, running, api_key):
    async with gateway.client() as anonymous:
        response = await anonymous.post(PASS, json={"session_id": str(uuid4())})
    assert (response.status_code, response.json()["error"]) == (401, "invalid_api_key")
    _, key = api_key
    async with running.client(key, "user-1") as client:
        session_id = await new_session(client)
        response = await client.post(PASS, json={"session_id": session_id})
    assert (response.status_code, response.json()["error"]) == (503, "voice_unavailable")


def test_the_pass_lifetime_is_ten_minutes_by_default():
    from hakka_gateway.settings import GatewaySettings
    assert GatewaySettings(database_url="postgresql+asyncpg://x/y").voice_pass_ttl_seconds == 600
    assert timedelta(seconds=600) == timedelta(minutes=10)
