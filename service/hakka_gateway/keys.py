"""API keys: issued once, stored only as SHA-256, revoked one by one.

A key is high-entropy random text, so a plain SHA-256 is enough to make the
stored value useless to a reader of the database; no salt or slow hash is needed.
A key is looked up by its SHA-256 in the database, never compared in Python:
timing can reveal at most how a guess's hash compares to stored hashes, which
says nothing about any key (the same holds for user tokens).
"""
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, String, create_engine, false, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

KEY_PREFIX = "hkg_"


class Base(DeclarativeBase):
    pass


class ApiKey(Base):
    __tablename__ = "gateway_api_keys"

    key_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    # An administrator key may read the console endpoints (`/api/v2/admin`); nothing else differs.
    admin: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


@dataclass(frozen=True)
class KeyGrant:
    """A live key, the database time at which it was found live, and whether it is an administrator key."""
    key_id: str
    checked_at: datetime
    admin: bool = False


async def verify(engine: AsyncEngine, key: str) -> KeyGrant | None:
    """The grant of a live key, or None for an unknown or revoked one.

    Read from the database on every call (no cache), so a revocation takes
    effect on the caller's next request.
    """
    if not key.startswith(KEY_PREFIX):
        return None
    async with engine.connect() as db:
        row = (await db.execute(select(ApiKey.key_id, ApiKey.revoked_at, ApiKey.admin,
                                       func.now().label("checked_at"))
                                .where(ApiKey.key_hash == hash_key(key)))).first()
    if row is None or row.revoked_at is not None:
        return None
    return KeyGrant(row.key_id, row.checked_at, bool(row.admin))


class KeyStore:
    """Synchronous key administration for the command-line tool."""

    def __init__(self, database_url: str):
        url = make_url(database_url).set(drivername="postgresql+psycopg")
        self.engine = create_engine(url)

    def close(self):
        self.engine.dispose()

    def issue(self, name: str, *, admin: bool = False) -> tuple[str, str]:
        """Create a key; return ``(key_id, key)``. The key is never retrievable again.

        An ``admin`` key may only read the console endpoints; it is issued for the console's server.
        """
        if not name.strip() or len(name) > 128:
            raise ValueError("name must be 1-128 characters")
        key = new_key()
        key_id = str(uuid4())
        with Session(self.engine) as db, db.begin():
            db.add(ApiKey(key_id=key_id, name=name, key_hash=hash_key(key), created_at=func.now(), admin=admin))
        return key_id, key

    def revoke(self, key_id: str) -> bool:
        """Revoke a key; False when no such key exists. Revoking twice keeps the first time."""
        with Session(self.engine) as db, db.begin():
            row = db.get(ApiKey, key_id)
            if row is None:
                return False
            if row.revoked_at is None:
                # The database clock, like every other credential time, so open
                # streams compare revocation and issue times on one clock.
                row.revoked_at = func.now()
            return True

    def list(self) -> list[ApiKey]:
        with Session(self.engine) as db:
            return list(db.scalars(select(ApiKey).order_by(ApiKey.created_at)))
