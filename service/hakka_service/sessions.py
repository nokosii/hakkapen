"""Session ownership, listing, history and deletion over native AgentScope storage.

Ported from Morari agent/service/sessions.py (Morari 48997079) without member
sessions, background visibility and the console reads. A Hakka voice turn's
reply is shown as its translated units (hakka_reply.py).
Deleting a session writes a tombstone: native state and messages are kept,
and every read leaves the session out (V1 rule, ADR-0012).
"""
import base64
import binascii
import json
from copy import deepcopy
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .hakka_reply import present_hakka_history, read_message_units
from .identity import leader_id_for_user
from .models import SessionTombstone
from .storage import nul_safe_json


class SessionNotFound(Exception):
    """The session is absent, deleted, or not of its owner's main assistant."""


class SessionAccessDenied(Exception):
    """The verified user does not own the session."""


class InvalidHistoryCursor(ValueError):
    """A malformed cursor, or one issued for another session."""


def utc(value: datetime) -> datetime:
    """Native storage clocks are naive UTC; say so explicitly."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class SessionStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    def require_active(self, session_id: str, user_id: str) -> str:
        """Return the owner; raise SessionNotFound or SessionAccessDenied otherwise."""
        owner = self.active_owner(session_id)
        if owner != user_id:
            raise SessionAccessDenied("Session access denied")
        return owner

    def active_owner(self, session_id: str) -> str:
        """The stored owner of a non-deleted session of that owner's main assistant."""
        with self.engine.connect() as db:
            row = db.execute(text("""
                SELECT s.user_id, s.agent_id FROM sessions s
                WHERE s.id=:id
                  AND NOT EXISTS (SELECT 1 FROM hakka_session_tombstones d WHERE d.session_id=s.id)
            """), {"id": str(session_id)}).first()
        if row is None or row.agent_id != leader_id_for_user(row.user_id):
            raise SessionNotFound("Session not found")
        return row.user_id

    def list_sessions(self, user_id: str) -> list[dict]:
        """The user's sessions, most recent activity first; deleted ones are left out.

        Activity is the user's last successful reply, as in V1 (ADR-0012): the
        newest completed assistant message, or the session's creation before
        it has one. An untitled session has an empty native name.
        """
        session, message = nul_safe_json("s.payload"), nul_safe_json("payload")
        with self.engine.connect() as db:
            rows = db.execute(text(f"""
                SELECT s.id, s.created_at,
                       coalesce({session}->'config'->>'name', '') AS title,
                       coalesce(m.latest, s.created_at) AS activity
                FROM sessions s
                LEFT JOIN (SELECT session_id, max(created_at) AS latest FROM messages
                           WHERE session_id IN (SELECT id FROM sessions WHERE user_id=:user AND agent_id=:agent)
                             AND {message}->>'role' = 'assistant' AND {message}->>'finished_reason' = 'completed'
                           GROUP BY session_id) m ON m.session_id=s.id
                WHERE s.user_id=:user AND s.agent_id=:agent
                  AND NOT EXISTS (SELECT 1 FROM hakka_session_tombstones d WHERE d.session_id=s.id)
                ORDER BY activity DESC, s.created_at DESC, s.id DESC
            """), {"user": user_id, "agent": leader_id_for_user(user_id)}).mappings().all()
        return [{"session_id": r["id"], "title": r["title"] or None,
                 "created_at": utc(r["created_at"]), "activity_at": utc(r["activity"])} for r in rows]

    def history(self, session_id: str, user_id: str, *, cursor: str | None, limit: int) -> dict:
        """One page of stored messages, oldest first; `next_cursor` reads the page before it."""
        self.require_active(session_id, user_id)
        before = decode_cursor(cursor, session_id) if cursor is not None else None
        params = {"id": session_id, "limit": limit + 1}
        condition = ""
        if before is not None:
            params.update(created=before[0], msg=before[1])
            condition = "AND (created_at, msg_id) < (:created, :msg)"
        with Session(self.engine) as db:
            rows = db.execute(text(f"""
                SELECT msg_id, created_at, payload FROM messages
                WHERE session_id=:id {condition}
                ORDER BY created_at DESC, msg_id DESC LIMIT :limit
            """), params).mappings().all()
            more = len(rows) > limit
            rows = list(reversed(rows[:limit]))
            units = read_message_units(db, session_id, [r["msg_id"] for r in rows])
        return {"items": [present_history(r["payload"], units.get(r["msg_id"])) for r in rows], "has_more": more,
                "next_cursor": encode_cursor(session_id, rows[0]["created_at"], rows[0]["msg_id"]) if more else None}

    def delete_session(self, session_id: str, user_id: str) -> None:
        self.require_active(session_id, user_id)
        with Session(self.engine) as db, db.begin():
            # Never delete native state or messages: a running turn may still
            # save, and every read keeps excluding this tombstone.
            db.execute(insert(SessionTombstone).values(session_id=session_id, user_id=user_id)
                       .on_conflict_do_nothing(index_elements=["session_id"]))


def encode_cursor(session_id, created_at, message_id):
    payload = json.dumps([session_id, created_at.isoformat(), message_id], separators=(",", ":"))
    return "as1." + base64.urlsafe_b64encode(payload.encode()).decode()


def decode_cursor(cursor, session_id):
    try:
        if not cursor.startswith("as1."):
            raise ValueError
        value = json.loads(base64.b64decode(cursor[4:], altchars=b"-_", validate=True))
        if not isinstance(value, list) or len(value) != 3 or value[0] != session_id:
            raise ValueError
        created = datetime.fromisoformat(value[1])
        if created.tzinfo is not None or not isinstance(value[2], str) or not value[2]:
            raise ValueError
        return created, value[2]
    except (ValueError, TypeError, binascii.Error) as error:
        raise InvalidHistoryCursor("Invalid history cursor") from error


# Ported from Morari agent/service/tool_results.py and failure_messages.py:
# history copies only; stored messages stay unchanged as evidence.
NATIVE_INTERRUPTION = "<system-reminder>The tool call has been interrupted by the user.</system-reminder>"
INTERRUPTION = "<system-reminder>The tool call was interrupted.</system-reminder>"
NATIVE_SETUP_MESSAGE = "The session could not be prepared — check the agent's model, tools and knowledge bases."
FAILURE_MESSAGE = "The assistant could not complete this request. Please try again."


def present_tool_event(event: dict) -> dict:
    # The pinned SDK emits this closure delta for both user stops and
    # shutdowns; run outcomes keep the cancel/shutdown distinction.
    if event.get("type") == "TOOL_RESULT_TEXT_DELTA" and event.get("delta") == NATIVE_INTERRUPTION:
        return {**event, "delta": INTERRUPTION}
    return event


def present_history(message: dict, units=None) -> dict:
    """The user's copy of a stored message; `units` are a Hakka voice turn's reply units."""
    result = deepcopy(present_hakka_history(message, units))
    for block in result.get("content", []) if isinstance(result.get("content"), list) else []:
        if not isinstance(block, dict) or block.get("type") != "tool_result" or block.get("state") != "interrupted":
            continue
        output = block.get("output")
        if output == NATIVE_INTERRUPTION:
            block["output"] = INTERRUPTION
        elif isinstance(output, list):
            for item in output:
                if isinstance(item, dict) and item.get("type") == "text" and item.get("text") == NATIVE_INTERRUPTION:
                    item["text"] = INTERRUPTION
    error = result.get("error")
    if isinstance(error, dict) and error.get("type") == "setup" and error.get("message") == NATIVE_SETUP_MESSAGE:
        result["error"] = {**error, "message": FAILURE_MESSAGE}
    return result
