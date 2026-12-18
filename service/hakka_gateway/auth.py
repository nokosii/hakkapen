"""Who is calling the gateway: an API key plus `X-User-ID`, or a short-lived user token (ADR-0016).

- `caller` admits both. Routes that act for a user depend on it and use
  `who.user_id`; a token reaches only its own user's sessions, because the
  Agent Service checks every session against that user ID.
- `key_holder` admits only an API key: minting tokens and revoking users are
  for the caller's server, never for a browser.

Both read the database on every request (no cache). Every refusal is 401 with
a fixed code and one sentence; an expired, revoked or unknown token gets the
same answer, so a caller learns nothing about which it was.
"""
import logging
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from hakka_common.errors import ApiError, USER_ID_PATTERN

from . import keys, tokens
from .error_catalog import AS_KEY_HOLDER, documented, error
from .schemas import UserRevoked, UserTokenIssued

logger = logging.getLogger(__name__)

USER_ID = re.compile(USER_ID_PATTERN)
INVALID_KEY = error("invalid_api_key")
INVALID_TOKEN = error("invalid_token")
INVALID_USER_ID = error("invalid_user_id")

AUTH_DESCRIPTION = """\
**Server-side callers** send `Authorization: Bearer <API key>` and name the user on every request with
`X-User-ID`. API keys are server-side secrets and never reach a browser.

**Browsers** use a short-lived user token instead. The caller's server exchanges its API key for a token
bound to one user (`POST /api/v2/auth/tokens`) and hands the token to that user's browser, which sends
`Authorization: Bearer <user token>` (no `X-User-ID` needed; a different one is refused). A token reaches
only its own user's sessions. It expires on its own (default 15 minutes); to renew, the server exchanges
again. It also stops working when the user is revoked (`POST /api/v2/auth/users/revoke`, for logout) or
the API key that issued it is revoked.

Credentials are checked on every request. A revocation also ends that user's or key's open streams within
5 seconds: the stream ends without `final`, and the next request gets 401.

Every error is `{"error": <fixed code>, "message": <one sentence>}`.
"""

USER_ID_HEADER = Header(
    description="The user this request acts for, as your product names them (1-128 characters: "
                "letters, digits and `._:@-`). With a user token, leave it out or send the token's own user.",
    examples=["user-42"])
AUTHORIZATION_HEADER = Header(description="`Bearer <API key>` or `Bearer <user token>`.",
                              examples=["Bearer hkt_EXAMPLE-not-a-real-token"])


@dataclass(frozen=True)
class Caller:
    """A verified caller.

    ``since`` is the database time the credential dates from: a token's issue
    time, or the time an API key was found live. A "revoke user" at or after it
    ends this caller's open streams.
    """
    user_id: str
    key_id: str
    since: datetime
    token_id: str | None = None


def bearer(authorization: str | None) -> str | None:
    scheme, _, credential = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not credential.strip():
        return None
    return credential.strip()


async def authenticate(request: Request, authorization: str | None, x_user_id: str | None, *,
                       allow_token: bool) -> Caller:
    """The verified caller, or `ApiError` 401 (no valid credential) or 400 (no valid `X-User-ID`)."""
    engine = request.app.state.engine
    credential = bearer(authorization)
    if allow_token and credential is not None and credential.startswith(tokens.TOKEN_PREFIX):
        token = await tokens.verify(engine, credential)
        # A token is bound to its user: naming anyone else makes it invalid.
        if token is None or (x_user_id is not None and x_user_id != token.user_id):
            raise ApiError(*INVALID_TOKEN)
        return Caller(user_id=token.user_id, key_id=token.key_id, since=token.issued_at, token_id=token.token_id)
    key = await keys.verify(engine, credential) if credential is not None else None
    if key is None:
        raise ApiError(*INVALID_KEY)
    if x_user_id is None or not USER_ID.fullmatch(x_user_id):
        raise ApiError(*INVALID_USER_ID)
    return Caller(user_id=x_user_id, key_id=key.key_id, since=key.checked_at)


async def caller(request: Request,
                 authorization: Annotated[str | None, AUTHORIZATION_HEADER] = None,
                 x_user_id: Annotated[str | None, USER_ID_HEADER] = None) -> Caller:
    """An API key with `X-User-ID`, or a user token."""
    return await authenticate(request, authorization, x_user_id, allow_token=True)


async def key_holder(request: Request,
                     authorization: Annotated[str | None, Header(description="`Bearer <API key>`.",
                                                                 examples=["Bearer hkg_example_api_key"])] = None,
                     x_user_id: Annotated[str | None, USER_ID_HEADER] = None) -> Caller:
    """An API key with `X-User-ID` only; a user token is refused like a missing key."""
    return await authenticate(request, authorization, x_user_id, allow_token=False)


async def refusal_for(request: Request) -> ApiError | None:
    """The refusal ``caller`` would give this request, else None.

    FastAPI validates the body before it runs dependencies, so the 422 handler
    asks this first: a caller without a valid credential learns only that one
    is required, never what is wrong with the body.
    """
    try:
        await authenticate(request, request.headers.get("authorization"), request.headers.get("x-user-id"),
                           allow_token=True)
    except ApiError as refusal:
        return refusal
    return None


router = APIRouter(prefix="/api/v2/auth", tags=["auth"])


@router.post("/tokens", status_code=201, response_model=UserTokenIssued,
             responses={201: {"description": "The new token; show it only to this user's browser."},
                        **documented(*AS_KEY_HOLDER)},
             summary="Exchange the API key for a user token")
async def issue_token(request: Request, who: Annotated[Caller, Depends(key_holder)]):
    """Mint a short-lived token for the user in `X-User-ID`, bound to that user and to this API key.

    Call it from your server and give the token to that user's browser. Renew by calling again before
    `expires_at`; earlier tokens keep working until they expire or are revoked.
    """
    ttl = request.app.state.settings.token_ttl_seconds
    issued = await tokens.issue(request.app.state.engine, key_id=who.key_id, user_id=who.user_id, ttl_seconds=ttl)
    logger.info("user_token_issued", extra={"token_id": issued.token_id, "key_id": who.key_id,
                                            "user_id": who.user_id})
    lifetime = int((issued.expires_at - issued.issued_at).total_seconds())
    return UserTokenIssued(token=issued.token, user_id=who.user_id, expires_at=issued.expires_at, expires_in=lifetime)


@router.post("/users/revoke", response_model=UserRevoked,
             responses={200: {"description": "The user is revoked."},
                        **documented(*AS_KEY_HOLDER)},
             summary="Revoke a user (logout)")
async def revoke_user(request: Request, who: Annotated[Caller, Depends(key_holder)]):
    """End access for the user in `X-User-ID`, for example when they log out of your product.

    Every token issued to this user until now returns 401 from the next request, and the user's open
    streams end within 5 seconds. Tokens exchanged afterwards work again.
    """
    revoked_at = await tokens.revoke_user(request.app.state.engine, who.user_id)
    request.app.state.revocations.wake()
    logger.info("user_revoked", extra={"key_id": who.key_id, "user_id": who.user_id})
    return UserRevoked(user_id=who.user_id, revoked_at=revoked_at)
