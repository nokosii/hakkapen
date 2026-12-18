"""Synthetic conversations for the read-only console, shared by its integration and browser tests.

A conversation with tool calls is appended to a real session as stored native
messages, in the shape AgentScope 2.0.8 writes them (`messages.payload`): a
user message, then an assistant message whose blocks are tool calls with their
results and the final text. The tool names and inputs are hakkaGPT's
(`hakka_translate`, `search_web`, `read_url`); outputs are fixed fake values.

    uv run --locked python -m tests.console_seed GATEWAY_URL DATABASE_URL

seeds a disposable stack through its gateway (ordinary key, two users, one
deleted session) and prints JSON with the session IDs and an administrator
key. Refuses any database whose name does not end in `_test`.
"""
import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine, make_url

from hakka_gateway.keys import KeyStore

TRANSLATED = "食飯了無？"
# search_web returns its results as one JSON line (hakka_service/assistant_tools.py).
SEARCH_OUTPUT = json.dumps([
    {"title": "客家委員會 - 最新消息", "url": "https://www.hakka.gov.tw/Content/Content?NodeID=34&PageID=50123",
     "snippet": "2026 客家桐花祭活動開跑，各地場次陸續公布，歡迎民眾踴躍參加。"},
    {"title": "講客廣播電臺 - 節目表", "url": "https://www.hakkaradio.org.tw/program",
     "snippet": "每日客語新聞與生活節目，四縣、海陸、大埔、饒平、詔安腔輪流播出。"}], ensure_ascii=False)


def _stamp(base: datetime, seconds: float) -> str:
    # Native block times are naive local wall-clock strings; keep that shape.
    return (base + timedelta(seconds=seconds)).replace(tzinfo=None).isoformat()


def tool_conversation(base: datetime) -> list[dict]:
    """One question answered with a translation, a web search and a page read."""
    user_id, reply_id = uuid4().hex, uuid4().hex
    call = {"translate": uuid4().hex, "search": uuid4().hex, "read": uuid4().hex}

    def block(kind: str, at: float, **fields) -> dict:
        return {"type": kind, "id": uuid4().hex, "created_at": _stamp(base, at), "finished_at": _stamp(base, at + .4),
                **fields}

    def tool(name: str, key: str, at: float, args: dict, output: str) -> list[dict]:
        return [
            {"type": "tool_call", "id": call[key], "name": name, "input": json.dumps(args, ensure_ascii=False),
             "state": "finished", "created_at": _stamp(base, at)},
            {"type": "tool_result", "id": call[key], "name": name, "output": output, "state": "success",
             "created_at": _stamp(base, at + .2), "finished_at": _stamp(base, at + 1.1)},
        ]

    question = {
        "id": user_id, "name": "user", "role": "user", "metadata": {}, "usage": None, "error": None,
        "structured_output": None, "finished_reason": None,
        "created_at": _stamp(base, 0), "finished_at": _stamp(base, 0),
        "content": [block("text", 0, text="「吃飯了沒？」客語怎麼講？順便查一下客家委員會最近有什麼活動。")],
    }
    answer = {
        "id": reply_id, "name": "hakkaGPT", "role": "assistant", "metadata": {}, "error": None,
        "structured_output": None, "finished_reason": "completed",
        "usage": {"input_tokens": 1834, "output_tokens": 212, "cache_input_tokens": 0, "cache_creation_input_tokens": 0},
        "created_at": _stamp(base, 1), "finished_at": _stamp(base, 9.6),
        "content": [
            *tool("hakka_translate", "translate", 1.5, {"text": "吃飯了沒？"}, TRANSLATED),
            *tool("search_web", "search", 3.2, {"query": "客家委員會 最新活動", "limit": 5}, SEARCH_OUTPUT),
            *tool("read_url", "read", 5.4, {"url": "https://www.hakka.gov.tw/news"},
                  "客家委員會最新消息：2026 客家桐花祭將於四月至五月在各縣市舉行。"),
            block("text", 7.8, text=(f"四縣腔的說法是「{TRANSLATED}」。\n\n客家委員會最近的活動是 **2026 客家桐花祭**，"
                                      "四月到五月在各縣市舉行，場次可以到客委會最新消息頁查詢。")),
        ],
    }
    return [question, answer]


def append(engine: Engine, session_id: str, messages: list[dict], *, start: datetime | None = None) -> None:
    """Store messages after the session's existing ones, as the native store does (row times naive UTC)."""
    start = start or datetime.now(UTC)
    with engine.begin() as db:
        for offset, message in enumerate(messages):
            db.execute(text("INSERT INTO messages (session_id, msg_id, created_at, payload) "
                            "VALUES (:session, :msg, :created, CAST(:payload AS json))"),
                       {"session": session_id, "msg": message["id"],
                        "created": (start + timedelta(seconds=offset)).astimezone(UTC).replace(tzinfo=None),
                        "payload": json.dumps(message, ensure_ascii=False)})


def set_title(engine: Engine, session_id: str, title: str) -> None:
    with engine.begin() as db:
        db.execute(text("UPDATE sessions SET payload = jsonb_set(payload::jsonb, '{config,name}', to_jsonb(CAST(:t AS text)))::json "
                        "WHERE id=:id"), {"t": title, "id": session_id})


async def seed(gateway_url: str, database_url: str) -> dict:
    url = make_url(database_url)
    if not (url.database or "").endswith("_test"):
        raise SystemExit("refusing to seed a database whose name does not end in _test")
    store = KeyStore(database_url)
    try:
        _, ordinary = store.issue("console-e2e")
        _, admin = store.issue("console-e2e-admin", admin=True)
    finally:
        store.close()
    engine = create_engine(url.set(drivername="postgresql+psycopg"))
    sessions = {}
    try:
        async with httpx.AsyncClient(base_url=gateway_url, timeout=60) as client:
            async def open_session(user: str) -> str:
                response = await client.post("/api/v2/assistant/sessions",
                                             headers={"Authorization": f"Bearer {ordinary}", "X-User-ID": user})
                response.raise_for_status()
                return response.json()["session_id"]

            async def say(user: str, session: str, message: str) -> None:
                response = await client.post("/api/v2/assistant/text/stream", headers={
                    "Authorization": f"Bearer {ordinary}", "X-User-ID": user},
                    json={"request_id": str(uuid4()), "session_id": session, "text": message})
                response.raise_for_status()

            now = datetime.now(UTC)
            sessions["chat"] = await open_session("teacher-chen")
            await say("teacher-chen", sessions["chat"], "「謝謝」用海陸腔怎麼說？")
            set_title(engine, sessions["chat"], "謝謝的海陸腔說法")
            sessions["deleted"] = await open_session("student-lin")
            await say("student-lin", sessions["deleted"], "早安")
            set_title(engine, sessions["deleted"], "早安問候")
            response = await client.delete(f"/api/v2/assistant/sessions/{sessions['deleted']}", headers={
                "Authorization": f"Bearer {ordinary}", "X-User-ID": "student-lin"})
            response.raise_for_status()
            sessions["tools"] = await open_session("student-lin")
            append(engine, sessions["tools"], tool_conversation(now.astimezone()), start=now + timedelta(seconds=5))
            set_title(engine, sessions["tools"], "吃飯了沒的客語與桐花祭活動")
            sessions["empty"] = await open_session("guest-01")
    finally:
        engine.dispose()
    return {"sessions": sessions, "admin_key": admin, "ordinary_key": ordinary}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(seed(sys.argv[1], sys.argv[2]))))
