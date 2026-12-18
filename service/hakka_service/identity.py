"""Stable service-owned identities; callers supply verified user IDs only.

Ported from Morari agent/service/identity.py (Morari ADR-0007).
"""
from hashlib import sha256


class IdentityError(ValueError):
    """A request or run does not match its claimed identity."""


def leader_id_for_user(user_id: str) -> str:
    """The user's main assistant: a bounded key derived from the verified user ID.

    Authentication belongs to the transport. Hash the exact verified identity,
    never an agent ID or a caller-supplied override.
    """
    return "leader-" + sha256(user_id.encode("utf-8")).hexdigest()
