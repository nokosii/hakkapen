"""Read-only console reads across every user (#16, Spec #7 V2-ADMIN).

Ported in spirit from Morari agent/service/console_reads.py: SQL reads of the
stored rows, with no native loader, recovery, model or tool call, and nothing
written. Unlike the per-user reads in `sessions.py`:

- every user's sessions are listed, deleted (tombstoned) ones included with
  their deletion time;
- a session's messages are returned verbatim as stored, tool calls and tool
  results included; as in Morari's `present_debug_history`, each item also
  carries `raw_json` (the stored message) and `user_display` (what the
  per-user history shows), so a rewritten error or interruption can be seen
  beside its original. A damaged message becomes its raw JSON with a
  `presentation_error` and never hides its neighbours.

The caller is the gateway's administrator route; ownership comes from storage,
never from the request.
"""
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .hakka_reply import read_message_units
from .sessions import SessionNotFound, decode_cursor, encode_cursor, present_history, utc
from .storage import nul_safe_json


class ConsoleReader:
    def __init__(self, engine: Engine):
        self.engine = engine

    def sessions(self, *, user_id: str | None, limit: int) -> dict:
        """Sessions newest stored activity first; ``user_id`` narrows to one user."""
        rows = self._summaries("CAST(:user AS text) IS NULL OR s.user_id=:user",
                               {"user": user_id, "limit": limit + 1})
        return {"items": [summary(row) for row in rows[:limit]], "has_more": len(rows) > limit}

    def session(self, session_id: str) -> dict:
        rows = self._summaries("s.id=:id", {"id": session_id, "limit": 1})
        if not rows:
            raise SessionNotFound("Session not found")
        return summary(rows[0])

    def _summaries(self, condition: str, params: dict) -> list:
        """The one summary query behind the list and the single read, so both always agree."""
        with self.engine.connect() as db:
            return db.execute(text(f"""
                SELECT s.id, s.user_id, s.created_at,
                       nullif({nul_safe_json('s.payload')}->'config'->>'name', '') AS title,
                       coalesce(m.latest, s.created_at) AS activity,
                       coalesce(m.count, 0) AS message_count,
                       d.deleted_at
                FROM sessions s
                LEFT JOIN hakka_session_tombstones d ON d.session_id=s.id
                LEFT JOIN LATERAL (SELECT max(created_at) AS latest, count(*) AS count
                                   FROM messages WHERE session_id=s.id) m ON true
                WHERE {condition}
                ORDER BY activity DESC, s.created_at DESC, s.id DESC
                LIMIT :limit
            """), params).mappings().all()

    def history(self, session_id: str, *, cursor: str | None, limit: int) -> dict:
        """One page of stored messages, oldest first, verbatim; `next_cursor` reads the page before it.

        The cursor format is the per-user history's, so a cursor of one session is refused for another.
        """
        self.session(session_id)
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
            # A Hakka voice turn's user display shows its units (#13); the raw message stays Mandarin.
            units = read_message_units(db, session_id, [row["msg_id"] for row in rows])
        return {"items": [present_debug(row["payload"], units.get(row["msg_id"])) for row in rows], "has_more": more,
                "next_cursor": encode_cursor(session_id, rows[0]["created_at"], rows[0]["msg_id"]) if more else None}


def summary(row) -> dict:
    return {"session_id": row["id"], "user_id": row["user_id"], "title": row["title"],
            "created_at": utc(row["created_at"]), "activity_at": utc(row["activity"]),
            "message_count": row["message_count"], "deleted": row["deleted_at"] is not None,
            "deleted_at": utc(row["deleted_at"]) if row["deleted_at"] is not None else None}


def present_debug(message, units=None) -> dict:
    """The stored message verbatim, with the user-side presentation as a separate field."""
    try:
        if not isinstance(message, dict):
            raise TypeError("not a message object")
        return {**message, "raw_json": message, "user_display": present_history(message, units)}
    except (AttributeError, TypeError, ValueError):
        return {"raw_json": message, "presentation_error": "紀錄格式損壞", "user_display": None}
