"""Short-lived user tokens: exchange, binding to user and key, expiry, and revocation (#11)."""
import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from hakka_gateway import tokens
from hakka_gateway.keys import KeyStore
from hakka_gateway.revocation import RevocationWatch

from .sse import events

pytestmark = pytest.mark.integration

INVALID_KEY = {"error": "invalid_api_key", "message": "A valid API key is required."}
INVALID_TOKEN = {"error": "invalid_token", "message": "The user token is invalid or expired."}
NOT_FOUND = {"error": "session_not_found", "message": "The session was not found."}


def user() -> str:
    return f"user-{uuid4().hex[:8]}"


async def exchange(running, key: str, user_id: str) -> dict:
    async with running.client(key, user_id) as client:
        response = await client.post("/api/v2/auth/tokens")
    assert response.status_code == 201, response.text
    return response.json()


async def create_session(client, **kwargs):
    return await client.post("/api/v2/assistant/sessions", **kwargs)


async def send(client, session_id: str, message: str = "你好"):
    return await client.post("/api/v2/assistant/text/stream",
                             json={"request_id": str(uuid4()), "session_id": session_id, "text": message})


@pytest.fixture
def key_store(stack_urls):
    store = KeyStore(stack_urls[0])
    yield store
    store.close()


async def test_a_token_needs_an_api_key_and_a_user_id_and_lasts_15_minutes(running, api_key, sync_engine):
    user_id = user()
    async with running.client() as client:
        no_key = await client.post("/api/v2/auth/tokens", headers={"X-User-ID": user_id})
        wrong_key = await client.post("/api/v2/auth/tokens",
                                      headers={"X-User-ID": user_id, "Authorization": "Bearer hkg_wrong"})
        no_user = await client.post("/api/v2/auth/tokens", headers={"Authorization": f"Bearer {api_key[1]}"})
    granted = await exchange(running, api_key[1], user_id)

    assert no_key.status_code == 401 and no_key.json() == INVALID_KEY
    assert wrong_key.status_code == 401 and wrong_key.json() == INVALID_KEY
    assert no_user.status_code == 400 and no_user.json()["error"] == "invalid_user_id"
    assert granted["token"].startswith("hkt_") and granted["token_type"] == "Bearer"
    assert granted["user_id"] == user_id and granted["expires_in"] == 900
    with sync_engine.connect() as db:
        row = db.execute(text("SELECT token_hash, user_id, key_id, expires_at - issued_at AS lifetime "
                              "FROM gateway_user_tokens WHERE user_id=:u"), {"u": user_id}).one()
        stored = db.execute(text("SELECT * FROM gateway_user_tokens")).all()
    # Bound to the user and the issuing key; the token itself is never stored.
    assert (row.user_id, row.key_id, row.lifetime) == (user_id, api_key[0], timedelta(minutes=15))
    assert all(granted["token"] not in str(tuple(r)) for r in stored)


async def test_a_token_cannot_mint_tokens_or_revoke_users(running, api_key):
    token = (await exchange(running, api_key[1], user()))["token"]
    async with running.client(token) as client:
        mint = await client.post("/api/v2/auth/tokens")
        revoke = await client.post("/api/v2/auth/users/revoke")
    assert mint.status_code == 401 and mint.json() == INVALID_KEY
    assert revoke.status_code == 401 and revoke.json() == INVALID_KEY


async def test_a_token_acts_for_its_user_without_a_user_header(running, api_key, stack):
    user_id = user()
    token = (await exchange(running, api_key[1], user_id))["token"]
    async with running.client(token) as client:
        session_id = (await create_session(client)).json()["session_id"]
        reply = events((await send(client, session_id)).text)
    async with running.client(api_key[1], user_id) as client:
        # The same session, reached by the server with the API key: one user.
        again = events((await send(client, session_id, "再一次")).text)

    assert reply[-1][1]["status"] == "completed" and again[-1][1]["status"] == "completed"
    assert {call["user_id"] for call in stack.model_log if call["session_id"] == session_id} == {user_id}


async def test_a_token_naming_another_user_is_invalid(running, api_key):
    user_id = user()
    token = (await exchange(running, api_key[1], user_id))["token"]
    async with running.client(token) as client:
        other = await create_session(client, headers={"X-User-ID": user()})
        same = await create_session(client, headers={"X-User-ID": user_id})
    assert other.status_code == 401 and other.json() == INVALID_TOKEN
    assert same.status_code == 201


async def test_a_token_never_reaches_another_users_session_nor_reveals_it_exists(running, api_key, stack):
    owner, intruder = user(), user()
    async with running.client(api_key[1], owner) as as_owner:
        owners_session = (await create_session(as_owner)).json()["session_id"]
    token = (await exchange(running, api_key[1], intruder))["token"]
    async with running.client(token) as as_intruder:
        foreign = await send(as_intruder, owners_session, "偷看")
        missing = await send(as_intruder, str(uuid4()), "偷看")

    # Another user's session answers exactly like one that does not exist.
    assert (foreign.status_code, foreign.json()) == (missing.status_code, missing.json()) == (404, NOT_FOUND)
    assert all(call["session_id"] != owners_session for call in stack.model_log)


async def test_an_expired_token_gets_401(running, api_key, sync_engine):
    granted = await exchange(running, api_key[1], user())
    async with running.client(granted["token"]) as client:
        assert (await create_session(client)).status_code == 201
        with sync_engine.begin() as db:
            db.execute(text("UPDATE gateway_user_tokens SET expires_at = now() - interval '1 second' "
                            "WHERE user_id=:u"), {"u": granted["user_id"]})
        response = await create_session(client)
    assert response.status_code == 401 and response.json() == INVALID_TOKEN
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("token", ["hkt_not-a-real-token", "hkt_", "hkt"])
async def test_unknown_tokens_get_401(running, token):
    async with running.client(token) as client:
        response = await create_session(client)
    assert response.status_code == 401 and response.json()["error"] in ("invalid_token", "invalid_api_key")


async def test_renewing_gives_a_new_token_and_the_old_one_still_works_until_it_expires(running, api_key):
    user_id = user()
    first = await exchange(running, api_key[1], user_id)
    second = await exchange(running, api_key[1], user_id)
    assert first["token"] != second["token"]
    for granted in (first, second):
        async with running.client(granted["token"]) as client:
            assert (await create_session(client)).status_code == 201


async def test_revoking_a_user_ends_their_earlier_tokens_at_once(running, api_key):
    user_id, bystander = user(), user()
    earlier_tokens = [(await exchange(running, api_key[1], user_id))["token"] for _ in range(2)]
    bystanders = (await exchange(running, api_key[1], bystander))["token"]
    async with running.client(api_key[1], user_id) as server:
        revoked = await server.post("/api/v2/auth/users/revoke")
        # The server can still act for the user, and mint a fresh token after logout.
        assert (await create_session(server)).status_code == 201
    fresh = (await exchange(running, api_key[1], user_id))["token"]

    assert revoked.status_code == 200 and revoked.json()["user_id"] == user_id
    for token in earlier_tokens:
        async with running.client(token) as client:
            response = await create_session(client)
        assert response.status_code == 401 and response.json() == INVALID_TOKEN
    for token in (fresh, bystanders):
        async with running.client(token) as client:
            assert (await create_session(client)).status_code == 201


async def test_revoking_an_api_key_ends_the_key_and_every_token_it_issued(running, api_key, key_store):
    user_id = user()
    doomed_id, doomed = key_store.issue("doomed")
    from_doomed = (await exchange(running, doomed, user_id))["token"]
    from_other = (await exchange(running, api_key[1], user_id))["token"]
    assert key_store.revoke(doomed_id)

    async with running.client(doomed, user_id) as client:
        by_key = await create_session(client)
    async with running.client(from_doomed) as client:
        by_token = await create_session(client)
    async with running.client(from_other) as client:
        by_other = await create_session(client)
    assert by_key.status_code == 401 and by_key.json() == INVALID_KEY
    assert by_token.status_code == 401 and by_token.json() == INVALID_TOKEN
    # The same user's token from a live key is untouched.
    assert by_other.status_code == 201


async def test_revocations_are_announced_to_subscribers_whichever_process_made_them(running, api_key, key_store):
    seen = []

    async def subscriber(event):
        seen.append((event.kind, event.subject))
    watch = running.gateway.state.revocations
    watch.subscribe(subscriber)
    user_id = user()
    key_id, _ = key_store.issue("announced")
    async with running.client(api_key[1], user_id) as client:
        assert (await client.post("/api/v2/auth/users/revoke")).status_code == 200
    key_store.revoke(key_id)  # another process: the key tool
    for _ in range(50):
        if {("user", user_id), ("api_key", key_id)} <= set(seen):
            break
        await asyncio.sleep(.1)
    assert ("user", user_id) in seen and ("api_key", key_id) in seen
    # Each revocation is announced once.
    assert seen.count(("user", user_id)) == 1 and seen.count(("api_key", key_id)) == 1


async def test_a_restarted_gateway_announces_only_revocations_made_after_it_started(running, api_key, stack):
    earlier = user()
    async with running.client(api_key[1], earlier) as client:
        assert (await client.post("/api/v2/auth/users/revoke")).status_code == 200
    seen = []

    async def subscriber(event):
        seen.append(event.subject)
    engine = create_async_engine(stack.database_url)
    restarted = RevocationWatch(engine, interval=.2)
    try:
        await restarted.start()
        restarted.subscribe(subscriber)
        later = user()
        await tokens.revoke_user(engine, later)
        for _ in range(50):
            if later in seen:
                break
            await asyncio.sleep(.1)
        await asyncio.sleep(.5)
    finally:
        await restarted.stop()
        await engine.dispose()
    assert seen == [later]


async def test_a_malformed_body_never_hides_a_refused_credential(running, api_key):
    token = (await exchange(running, api_key[1], user()))["token"]
    bad = {"content": b"{not json", "headers": {"Content-Type": "application/json"}}
    async with running.client(token) as client:
        other_user = await client.post("/api/v2/assistant/text/stream", content=bad["content"],
                                       headers={**bad["headers"], "X-User-ID": user()})
        own = await client.post("/api/v2/assistant/text/stream", **bad)
    async with running.client(api_key[1]) as client:
        no_user = await client.post("/api/v2/assistant/text/stream", **bad)
    assert other_user.status_code == 401 and other_user.json() == INVALID_TOKEN
    assert no_user.status_code == 400 and no_user.json()["error"] == "invalid_user_id"
    assert own.status_code == 422 and own.json()["error"] == "invalid_request"


async def test_a_token_reaches_none_of_another_users_session_routes(running, api_key):
    """Every session-scoped route answers another user's session exactly like a missing one."""
    owner, intruder = user(), user()
    async with running.client(api_key[1], owner) as as_owner:
        session_id = (await create_session(as_owner)).json()["session_id"]
        request_id = str(uuid4())
        assert (await send_with_id(as_owner, session_id, request_id)).status_code == 200
    token = (await exchange(running, api_key[1], intruder))["token"]

    async def probe(client, session: str, request: str) -> list:
        base = f"/api/v2/assistant/sessions/{session}"
        answers = []
        for method, path, body in (
                ("GET", f"{base}/messages", None), ("GET", f"{base}/pending", None),
                ("GET", f"{base}/requests/{request}", None), ("GET", f"{base}/requests/{request}/stream", None),
                ("POST", "/api/v2/assistant/text/promote",
                 {"command_id": str(uuid4()), "session_id": session, "request_id": request}),
                ("POST", "/api/v2/assistant/text/cancel",
                 {"command_id": str(uuid4()), "session_id": session, "expected_run_id": str(uuid4())}),
                ("DELETE", base, None)):
            response = await client.request(method, path, json=body)
            answers.append((method, path.replace(session, "{s}").replace(request, "{r}"), response.status_code,
                            response.json()))
        return answers

    async with running.client(token) as as_intruder:
        foreign = await probe(as_intruder, session_id, request_id)
        missing = await probe(as_intruder, str(uuid4()), str(uuid4()))
        listed = (await as_intruder.get("/api/v2/assistant/sessions")).json()
    assert foreign == missing
    assert all(status == 404 for _m, _p, status, _b in foreign), foreign
    assert listed == []
    async with running.client(api_key[1], owner) as as_owner:
        # The owner's session is untouched (the DELETE above did nothing).
        assert [item["session_id"] for item in (await as_owner.get("/api/v2/assistant/sessions")).json()] == [
            session_id]


async def send_with_id(client, session_id: str, request_id: str):
    return await client.post("/api/v2/assistant/text/stream",
                             json={"request_id": request_id, "session_id": session_id, "text": "你好"})
