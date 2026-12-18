"""Short-lived user tokens and user revocations (ADR-0016, Spec #7 R1-1).

A user token is random text bound to one user and to the API key that issued
it. Like a key, only its SHA-256 is stored. A token is valid while all of these
hold, checked in the database on every request (no cache):

- it has not expired (`expires_at`, set by the database clock);
- the API key that issued it is not revoked;
- it was issued after the user's latest revocation, if any.

Every time here comes from the database clock (`now()`), so issue, expiry and
revocation times of different gateway processes and of the key tool compare on
one clock.
"""
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.orm import Mapped, mapped_column

from .keys import ApiKey, Base

TOKEN_PREFIX = "hkt_"


class UserToken(Base):
    __tablename__ = "gateway_user_tokens"
    __table_args__ = (Index("ix_gateway_user_tokens_expires_at", "expires_at"),)

    token_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    key_id: Mapped[str] = mapped_column(String(36), ForeignKey("gateway_api_keys.key_id"), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class UserRevocation(Base):
    """The latest "revoke user" per user: tokens issued at or before it are dead."""
    __tablename__ = "gateway_user_revocations"

    user_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    revoked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)


@dataclass(frozen=True)
class IssuedToken:
    token: str
    token_id: str
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class TokenGrant:
    """A live token: whom it acts for, which key issued it, and when."""
    token_id: str
    user_id: str
    key_id: str
    issued_at: datetime


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


async def issue(engine: AsyncEngine, *, key_id: str, user_id: str, ttl_seconds: int) -> IssuedToken:
    """Create a token for ``user_id`` issued by ``key_id``; the token text is returned only here."""
    token, token_id = new_token(), str(uuid4())
    async with engine.begin() as db:
        row = (await db.execute(insert(UserToken).values(
            token_id=token_id, token_hash=hash_token(token), user_id=user_id, key_id=key_id,
            issued_at=func.now(), expires_at=func.now() + timedelta(seconds=ttl_seconds),
        ).returning(UserToken.issued_at, UserToken.expires_at))).one()
    return IssuedToken(token, token_id, row.issued_at, row.expires_at)


async def verify(engine: AsyncEngine, token: str) -> TokenGrant | None:
    """The grant of a live token, or None for an unknown, expired or revoked one."""
    if not token.startswith(TOKEN_PREFIX):
        return None
    digest = hash_token(token)
    query = (select(UserToken.token_id, UserToken.user_id, UserToken.key_id, UserToken.issued_at)
             .join(ApiKey, ApiKey.key_id == UserToken.key_id)
             .outerjoin(UserRevocation, UserRevocation.user_id == UserToken.user_id)
             .where(UserToken.token_hash == digest, UserToken.expires_at > func.now(), ApiKey.revoked_at.is_(None),
                    or_(UserRevocation.revoked_at.is_(None), UserToken.issued_at > UserRevocation.revoked_at)))
    async with engine.connect() as db:
        row = (await db.execute(query)).first()
    if row is None:
        return None
    return TokenGrant(row.token_id, row.user_id, row.key_id, row.issued_at)


async def revoke_user(engine: AsyncEngine, user_id: str) -> datetime:
    """End every token of ``user_id`` issued until now; return the revocation time.

    A later revocation never moves the time back.
    """
    statement = insert(UserRevocation).values(user_id=user_id, revoked_at=func.now())
    statement = statement.on_conflict_do_update(
        index_elements=[UserRevocation.user_id],
        set_={"revoked_at": func.greatest(UserRevocation.revoked_at, statement.excluded.revoked_at)},
    ).returning(UserRevocation.revoked_at)
    async with engine.begin() as db:
        return (await db.execute(statement)).scalar_one()


async def delete_expired(engine: AsyncEngine, *, older_than: timedelta) -> int:
    """Remove tokens that expired more than ``older_than`` ago; they can never be valid again."""
    async with engine.begin() as db:
        result = await db.execute(UserToken.__table__.delete().where(
            UserToken.expires_at < func.now() - older_than))
    return result.rowcount or 0
