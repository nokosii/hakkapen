"""U+0000 in stored conversations (#44).

PostgreSQL keeps a `json` column's text as written, `\\u0000` escapes included,
but refuses to turn such a value into text: any `payload->>'...'` read of that
row fails. A fetched binary file once put NULs into a tool output, and the
console and its owner's session list answered 503 on both sites.

- A turn whose tool output holds NULs is stored without them, nothing else
  changed, and reads back everywhere.
- Rows stored before the fix still list: one damaged row never fails the page.
"""
import json
from datetime import UTC, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from hakka_gateway.keys import KeyStore
from hakka_service.titles import SessionTitles
from tests.console_seed import append, tool_conversation

from .flows import eventually, new_session
from .flows import send as stream
from .test_hakka_assistant import Gohakka, assistant_stack, send, tools

pytestmark = pytest.mark.integration

SESSIONS = "/api/v2/assistant/sessions"
ADMIN = "/api/v2/admin/sessions"
# A fetched PDF's bytes as text: NULs beside other control characters, which stay.
BINARY = "%PDF-1.5\x00\x00obj\x01\x7f\t<<\x00>>\ufeff客"


@pytest.fixture
def admin_key(stack_urls):
    store = KeyStore(stack_urls[0])
    try:
        yield store.issue("nul-admin", admin=True)[1]
    finally:
        store.close()


def stored(sync_engine, session_id: str) -> list[str]:
    """The session's stored payloads as PostgreSQL keeps them."""
    with sync_engine.connect() as db:
        return [*db.execute(text("SELECT payload::text FROM sessions WHERE id=:id"), {"id": session_id}).scalars(),
                *db.execute(text("SELECT payload::text FROM messages WHERE session_id=:id"),
                            {"id": session_id}).scalars()]


def strings(value):
    """Every string in a parsed JSON value, keys included."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


async def test_a_tool_output_with_nul_is_stored_without_it_and_reads_everywhere(stack_urls, api_key, admin_key,
                                                                                sync_engine):
    owner = f"user-{uuid4().hex[:8]}"
    async with assistant_stack(stack_urls, [], Gohakka()) as running:
        async with running.client(api_key[1], owner) as client:
            session = (await client.post(SESSIONS)).json()["session_id"]
            reply = await send(client, session, tools(["hakka_translate", {"text": BINARY}]))
            listed = await client.get(SESSIONS)
            history = await client.get(f"{SESSIONS}/{session}/messages")
        async with running.client(admin_key) as admin:
            console = await admin.get(ADMIN)
            one = await admin.get(f"{ADMIN}/{session}")
            debug = await admin.get(f"{ADMIN}/{session}/messages")

    clean = BINARY.replace("\x00", "")
    assert reply.endswith(clean), reply  # the reply as stored: only its NULs are gone
    assert listed.status_code == 200, listed.text
    assert session in [item["session_id"] for item in listed.json()]
    assert history.status_code == 200, history.text
    outputs = [block["output"] for item in history.json()["items"] for block in item["content"]
               if block["type"] == "tool_result"]
    assert len(outputs) == 1
    output = outputs[0] if isinstance(outputs[0], str) else "".join(part["text"] for part in outputs[0])
    assert output.endswith(clean), output
    assert console.status_code == 200, console.text
    assert session in [item["session_id"] for item in console.json()["items"]]
    assert one.status_code == 200 and debug.status_code == 200, (one.text, debug.text)
    texts = [value for row in stored(sync_engine, session) for value in strings(json.loads(row))]
    assert texts and not [value for value in texts if "\x00" in value]
    # Everything but the NULs is stored as it was: the tool output and the reply keep the rest.
    assert sum(value.endswith(clean) for value in texts) >= 2


async def test_rows_stored_with_nul_before_the_fix_still_list(running, api_key, admin_key, sync_engine):
    owner = f"user-{uuid4().hex[:8]}"
    async with running.client(api_key[1], owner) as client:
        healthy = await new_session(client)
        await stream(client, healthy, "你好")[1]
        damaged = await new_session(client)
    # As the 2026-12-06 rows: NULs in the session state and in an assistant message.
    with sync_engine.begin() as db:
        payload = json.loads(db.execute(text("SELECT payload::text FROM sessions WHERE id=:id"),
                                        {"id": damaged}).scalar_one())
        payload["config"]["name"] = "PDF 摘要"
        payload["state"]["junk"] = BINARY
        db.execute(text("UPDATE sessions SET payload=CAST(:p AS json) WHERE id=:id"),
                   {"p": json.dumps(payload), "id": damaged})
    conversation = tool_conversation(datetime.now(UTC).astimezone(ZoneInfo("Asia/Taipei")))
    conversation[1]["content"][-1]["text"] = BINARY
    append(sync_engine, damaged, conversation)
    # An escaped backslash before `u0000` is ordinary text, not a NUL.
    with sync_engine.begin() as db:
        db.execute(text("UPDATE sessions SET payload=CAST(:p AS json) WHERE id=:id"), {
            "p": json.dumps({**json.loads(db.execute(text("SELECT payload::text FROM sessions WHERE id=:id"),
                                                     {"id": healthy}).scalar_one()),
                             "note": "C:\\u0000\\ and \\\\u0000"}),
            "id": healthy})
    assert any("\x00" in value for row in stored(sync_engine, damaged) for value in strings(json.loads(row)))

    async with running.client(api_key[1], owner) as client:
        listed = await client.get(SESSIONS)
        history = await client.get(f"{SESSIONS}/{damaged}/messages")
    async with running.client(admin_key) as admin:
        console = await admin.get(ADMIN)
        mine = await admin.get(ADMIN, params={"user_id": owner})
        one = await admin.get(f"{ADMIN}/{damaged}")

    assert listed.status_code == 200, listed.text
    titles = {item["session_id"]: item["title"] for item in listed.json()}
    assert set(titles) == {healthy, damaged} and titles[damaged] == "PDF 摘要"
    # The damaged session's completed reply still counts as its latest activity.
    assert [item["session_id"] for item in listed.json()] == [damaged, healthy]
    assert history.status_code == 200, history.text
    assert console.status_code == 200, console.text
    assert {healthy, damaged} <= {item["session_id"] for item in console.json()["items"]}
    rows = {item["session_id"]: item for item in mine.json()["items"]}
    assert rows[damaged]["title"] == "PDF 摘要" and rows[damaged]["message_count"] == 2
    assert rows[healthy]["message_count"] == 2
    assert one.status_code == 200 and one.json()["title"] == "PDF 摘要"


async def test_an_untitled_session_stored_with_nul_still_gets_its_title(running, api_key, sync_engine):
    owner = f"user-{uuid4().hex[:8]}"
    async with running.client(api_key[1], owner) as client:
        session = await new_session(client)
        await stream(client, session, "你好")[1]
        await eventually(lambda: title_of(client, session))
    # As an old row: untitled, with NULs in its state; nothing native rewrites it afterwards.
    with sync_engine.begin() as db:
        payload = json.loads(db.execute(text("SELECT payload::text FROM sessions WHERE id=:id"),
                                        {"id": session}).scalar_one())
        payload["config"]["name"] = ""
        payload["state"]["junk"] = BINARY
        db.execute(text("UPDATE sessions SET payload=CAST(:p AS json) WHERE id=:id"),
                   {"p": json.dumps(payload), "id": session})
    titles = SessionTitles(sync_engine, None, None, None, completed=None)
    assert titles._untitled_first_text(session) == "你好"
    titles._write(session, "問候")
    # Titling writes the row back without its NULs, and keeps the rest.
    (row,) = stored(sync_engine, session)[:1]
    texts = list(strings(json.loads(row)))
    assert "問候" in texts and BINARY.replace("\x00", "") in texts
    assert not [value for value in texts if "\x00" in value]


async def title_of(client, session_id):
    listed = (await client.get(SESSIONS)).json()
    return next(item["title"] for item in listed if item["session_id"] == session_id)
