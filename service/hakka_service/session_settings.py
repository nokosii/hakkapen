"""The session's Hakka dialect: set by the caller's API or by the conversation.

Text translation (and later voice recognition, translation and speech) read
this one value. A run reads it once when it starts, so a change applies from
the next turn; a session without a row uses ``sixian``.
"""
from gohakka_kit.core.translation import DEFAULT_DIALECT, DIALECTS, Dialect
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from .models import SessionSettings

# The service's dialects are gohakka's (gohakka-kit); the gateway's public schema mirrors them.
__all__ = ["DEFAULT_DIALECT", "DIALECTS", "DIALECT_LABELS", "Dialect", "SessionSettingsStore", "unsupported_dialect"]
DIALECT_LABELS = {"sixian": "四縣", "hailu": "海陸"}


def unsupported_dialect(dialect: str) -> str:
    """The tools' fixed answer for a dialect they do not support."""
    return f"不支援的腔調：{dialect}，請使用 sixian（四縣）或 hailu（海陸）"


class SessionSettingsStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    def dialect(self, session_id: str) -> str:
        with Session(self.engine) as db:
            value = db.scalar(select(SessionSettings.dialect).where(SessionSettings.session_id == str(session_id)))
        return value if value in DIALECTS else DEFAULT_DIALECT

    def set_dialect(self, session_id: str, user_id: str, dialect: str) -> None:
        """Store the dialect; the caller has already checked the session is the user's."""
        if dialect not in DIALECTS:
            raise ValueError(f"unknown dialect {dialect!r}")
        statement = insert(SessionSettings).values(session_id=str(session_id), user_id=user_id, dialect=dialect)
        statement = statement.on_conflict_do_update(
            index_elements=[SessionSettings.session_id],
            set_={"dialect": dialect, "updated_at": statement.excluded.updated_at})
        with Session(self.engine) as db, db.begin():
            db.execute(statement)
