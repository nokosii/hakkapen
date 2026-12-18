"""Read-only console reads (#16): administrator keys only, every user's sessions, verbatim messages."""
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text

from hakka_gateway.keys import KeyStore
from tests.console_seed import append, tool_conversation

from .flows import new_session, send

pytestmark = pytest.mark.integration

ADMIN = "/api/v2/admin"
INVALID_KEY = {"error": "invalid_api_key", "message": "A valid API key is required."}
ADMIN_REQUIRED = {"error": "admin_key_required", "message": "An administrator API key is required."}


def user() -> str:
    return f"user-{uuid4().hex[:8]}"


@pytest.fixture
def admin_key(stack_urls):
    store = KeyStore(stack_urls[0])
    try:
        yield store.issue("console-admin", admin=True)
    finally:
        store.close()


async def token_for(running, key: str, user_id: str) -> str:
    async with running.client(key, user_id) as client:
        response = await client.post("/api/v2/auth/tokens")
    assert response.status_code == 201, response.text
    return response.json()["token"]


async def get(running, path: str, key: str | None = None, **kwargs):
    async with running.client(key) as client:
        return await client.get(ADMIN + path, **kwargs)


async def test_only_an_administrator_key_reads(running, api_key, admin_key, stack_urls):
    session_id = str(uuid4())
    token = await token_for(running, api_key[1], user())
    store = KeyStore(stack_urls[0])
    try:
        revoked_id, revoked = store.issue("revoked-admin", admin=True)
        store.revoke(revoked_id)
    finally:
        store.close()
    for path in ("/sessions", f"/sessions/{session_id}", f"/sessions/{session_id}/messages"):
        none = await get(running, path)
        unknown = await get(running, path, "hkg_not-a-real-key")
        dead = await get(running, path, revoked)
        dead_token = await get(running, path, "hkt_not-a-real-token")
        ordinary = await get(running, path, api_key[1])
        user_token = await get(running, path, token)
        assert none.status_code == 401 and none.json() == INVALID_KEY, path
        assert unknown.status_code == 401 and unknown.json() == INVALID_KEY, path
        assert dead.status_code == 401 and dead.json() == INVALID_KEY, path
        assert dead_token.status_code == 401 and dead_token.json() == INVALID_KEY, path
        assert ordinary.status_code == 403 and ordinary.json() == ADMIN_REQUIRED, path
        assert user_token.status_code == 403 and user_token.json() == ADMIN_REQUIRED, path
    # A malformed query tells a non-administrator nothing more than a good one.
    assert (await get(running, "/sessions?limit=0", api_key[1])).status_code == 403
    assert (await get(running, "/sessions?limit=0", token)).status_code == 403
    assert (await get(running, "/sessions?limit=0")).status_code == 401
    assert (await get(running, "/sessions?limit=0", admin_key[1])).status_code == 422
    assert (await get(running, "/sessions", admin_key[1])).status_code == 200


async def test_admin_routes_take_no_write_method(running, admin_key):
    async with running.client(admin_key[1]) as client:
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            response = await client.request(method, f"{ADMIN}/sessions")
            assert response.status_code == 405, method


async def test_lists_every_users_sessions_with_the_deleted_mark(running, api_key, admin_key):
    first, second = user(), user()
    async with running.client(api_key[1], first) as client:
        kept = await new_session(client)
        await send(client, kept, "你好")[1]
    async with running.client(api_key[1], second) as client:
        gone = await new_session(client)
        assert (await client.delete(f"/api/v2/assistant/sessions/{gone}")).status_code == 204

    everyone = await get(running, "/sessions", admin_key[1])
    assert everyone.status_code == 200
    assert everyone.headers["cache-control"] == "no-store"
    rows = {row["session_id"]: row for row in everyone.json()["items"]}
    assert rows[kept]["user_id"] == first and rows[kept]["deleted"] is False and rows[kept]["deleted_at"] is None
    assert rows[kept]["message_count"] == 2
    assert rows[gone]["user_id"] == second and rows[gone]["deleted"] is True
    assert datetime.fromisoformat(rows[gone]["deleted_at"]).tzinfo is not None
    activity = [row["activity_at"] for row in everyone.json()["items"]]
    assert activity == sorted(activity, reverse=True)

    only = (await get(running, "/sessions", admin_key[1], params={"user_id": second})).json()
    assert [row["session_id"] for row in only["items"]] == [gone]
    capped = (await get(running, "/sessions", admin_key[1], params={"limit": 1})).json()
    assert len(capped["items"]) == 1 and capped["has_more"] is True

    detail = await get(running, f"/sessions/{gone}", admin_key[1])
    assert detail.status_code == 200 and detail.json()["deleted"] is True
    assert (await get(running, f"/sessions/{uuid4()}", admin_key[1])).status_code == 404


async def test_reads_a_deleted_conversation_with_every_tool_call_verbatim(running, api_key, admin_key, sync_engine):
    owner = user()
    async with running.client(api_key[1], owner) as client:
        session = await new_session(client)
        await send(client, session, "你好")[1]
        stored = tool_conversation(datetime.now(UTC).astimezone())
        append(sync_engine, session, stored)
        assert (await client.delete(f"/api/v2/assistant/sessions/{session}")).status_code == 204
        # The user can no longer read it; the administrator can.
        assert (await client.get(f"/api/v2/assistant/sessions/{session}/messages")).status_code == 404

    page = await get(running, f"/sessions/{session}/messages", admin_key[1])
    assert page.status_code == 200 and page.headers["cache-control"] == "no-store"
    items = page.json()["items"]
    assert [item["role"] for item in items] == ["user", "assistant", "user", "assistant"]
    # Verbatim: the stored message, its raw JSON and the user-side presentation beside it.
    assert {key: value for key, value in items[-1].items() if key not in ("raw_json", "user_display")} == stored[1]
    assert items[-1]["raw_json"] == stored[1]
    calls = [(block["type"], block["name"]) for block in items[-1]["content"] if block["type"].startswith("tool_")]
    assert calls == [("tool_call", "hakka_translate"), ("tool_result", "hakka_translate"),
                     ("tool_call", "search_web"), ("tool_result", "search_web"),
                     ("tool_call", "read_url"), ("tool_result", "read_url")]

    older = await get(running, f"/sessions/{session}/messages", admin_key[1], params={"limit": 3})
    assert older.json()["has_more"] is True
    rest = await get(running, f"/sessions/{session}/messages", admin_key[1],
                     params={"limit": 3, "cursor": older.json()["next_cursor"]})
    assert [item["id"] for item in rest.json()["items"] + older.json()["items"]] == [item["id"] for item in items]
    foreign = await get(running, f"/sessions/{uuid4()}/messages", admin_key[1],
                        params={"cursor": older.json()["next_cursor"]})
    assert foreign.status_code == 404


async def test_a_damaged_message_shows_its_raw_json_and_spares_its_neighbours(running, api_key, admin_key,
                                                                              sync_engine):
    async with running.client(api_key[1], user()) as client:
        session = await new_session(client)
    with sync_engine.begin() as db:
        db.execute(text("INSERT INTO messages (session_id, msg_id, created_at, payload) "
                        "VALUES (:s, 'damaged', now(), CAST('[1, 2]' AS json))"), {"s": session})
    append(sync_engine, session, tool_conversation(datetime.now(UTC).astimezone()))
    items = (await get(running, f"/sessions/{session}/messages", admin_key[1])).json()["items"]
    assert items[0] == {"raw_json": [1, 2], "presentation_error": "紀錄格式損壞", "user_display": None}
    assert [item["role"] for item in items[1:]] == ["user", "assistant"]


async def test_admin_reads_write_nothing(running, api_key, admin_key, sync_engine):
    async with running.client(api_key[1], user()) as client:
        session = await new_session(client)
        await send(client, session, "你好")[1]

    def snapshot():
        with sync_engine.connect() as db:
            tables = db.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY 1")).scalars()
            return [(table, *db.execute(text(
                f'SELECT count(*), md5(coalesce(string_agg(x::text, \',\' ORDER BY x::text), \'\')) FROM "{table}" x'
            )).one()) for table in list(tables)]

    before = snapshot()
    for path in ("/sessions", f"/sessions/{session}", f"/sessions/{session}/messages"):
        assert (await get(running, path, admin_key[1])).status_code == 200
    assert snapshot() == before
