"""The voice pass contract shared by the gateway (issues passes, removes rooms) and the Agent Service
(checks a pass before the voice worker takes a join).

A voice pass is a LiveKit access token for one new room. Its participant
metadata, and the room's own metadata, carry `PassMetadata` as compact JSON;
LiveKit signs it, so the voice worker can trust it. The voice worker
(voice/hakka_voice/voice_pass.py) reads the same fields; keep the two in step.

A pass is valid while its API key is not revoked and it dates from after the
user's latest revocation (`credential_at`, the database time of the credential
that asked for it). Expiry is LiveKit's: the token must be used to join within
its lifetime (10 minutes by default).
"""
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime

from sqlalchemy import text

# Marks participant/room metadata as a hakkaGPT voice pass (other LiveKit users may share the server).
TRANSPORT = "hakkagpt-voice"
# The LiveKit agent name the pass dispatches the room to (the voice worker registers under it).
AGENT_NAME = "hakkagpt-voice"
ROOM_PREFIX = "hakka-"
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
ROOM = re.compile(rf"^{ROOM_PREFIX}(?P<user_id>.+)-(?P<session_id>{_UUID})-(?P<suffix>[0-9a-f]{{8}})$")


@dataclass(frozen=True)
class PassMetadata:
    user_id: str
    session_id: str
    voice_language: str
    key_id: str
    credential_at: str  # ISO 8601 with offset, the database clock
    pass_id: str
    # When an unused pass stops admitting a first join (database clock). LiveKit's own
    # token expiry allows about a minute of clock leeway; the worker's check does not.
    expires_at: str
    transport: str = TRANSPORT

    def to_json(self) -> str:
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def from_json(cls, raw: str | None) -> "PassMetadata | None":
        """The pass metadata, or None when ``raw`` is not a hakkaGPT voice pass."""
        try:
            data = json.loads(raw or "")
            if not isinstance(data, dict) or data.get("transport") != TRANSPORT:
                return None
            meta = cls(**{name: data[name] for name in cls.__dataclass_fields__})
            datetime.fromisoformat(meta.credential_at)
            datetime.fromisoformat(meta.expires_at)
        except (ValueError, TypeError, KeyError):
            return None
        if not all(isinstance(value, str) and value for value in asdict(meta).values()):
            return None
        return meta


def room_name(user_id: str, session_id: str, suffix: str) -> str:
    """`hakka-<user>-<session>-<8 hex>`: the room names its user and session."""
    return f"{ROOM_PREFIX}{user_id}-{session_id}-{suffix}"


def room_owner(room: str) -> tuple[str, str] | None:
    """The (user ID, session ID) a room name was issued for, or None."""
    match = ROOM.fullmatch(room)
    return None if match is None else (match["user_id"], match["session_id"])


# One query decides a pass: its key is live and the user's latest revocation is
# older than the credential that asked for it. Same rule as a user token.
REVOKED_REASON = text("""
    SELECT CASE
        WHEN NOT EXISTS (SELECT 1 FROM gateway_api_keys WHERE key_id = :key_id AND revoked_at IS NULL)
            THEN 'api_key_revoked'
        WHEN EXISTS (SELECT 1 FROM gateway_user_revocations
                     WHERE user_id = :user_id AND revoked_at >= :credential_at)
            THEN 'user_revoked'
    END
""")


def revoked_params(*, key_id: str, user_id: str, credential_at: datetime | str) -> dict:
    """REVOKED_REASON's parameters for a pass with this key, user and credential time."""
    if isinstance(credential_at, str):
        credential_at = datetime.fromisoformat(credential_at)
    return {"key_id": key_id, "user_id": user_id, "credential_at": credential_at}
