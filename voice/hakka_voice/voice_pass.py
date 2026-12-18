"""The voice pass a participant joined with, as the gateway issued it.

The same contract as service/hakka_common/voice_pass.py, which this
project cannot import (separate lock, no AgentScope): the participant's
metadata is the pass, LiveKit-signed JSON with these fields, and the room is
named `hakka-<user ID>-<session ID>-<8 hex>`. Keep the two in step.
"""

import json
import re
from dataclasses import dataclass
from datetime import datetime

TRANSPORT = "hakkagpt-voice"
AGENT_NAME = "hakkagpt-voice"
SELECTIONS = ("zh", "hak", "en", "auto")
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
ROOM = re.compile(rf"^hakka-(?P<user_id>.+)-(?P<session_id>{_UUID})-[0-9a-f]{{8}}$")


class PassRefused(ValueError):
    """The participant's pass does not admit it to this room; the worker does not take the join."""


@dataclass(frozen=True)
class VoicePass:
    user_id: str
    session_id: str
    voice_language: str
    key_id: str
    credential_at: str
    pass_id: str
    expires_at: str


def read_pass(room: str, identity: str, raw_metadata: str | None) -> VoicePass:
    """The pass of a participant who joined ``room`` as ``identity``, or PassRefused.

    The identity must be the pass's user, and the room the one issued for that
    user and session.
    """
    try:
        data = json.loads(raw_metadata or "")
    except ValueError as error:
        raise PassRefused("metadata_unreadable") from error
    if not isinstance(data, dict) or data.get("transport") != TRANSPORT:
        raise PassRefused("not_a_voice_pass")
    try:
        voice_pass = VoicePass(**{name: data[name] for name in VoicePass.__dataclass_fields__})
        datetime.fromisoformat(voice_pass.credential_at)
        datetime.fromisoformat(voice_pass.expires_at)
    except (KeyError, TypeError, ValueError) as error:
        raise PassRefused("metadata_incomplete") from error
    if not all(isinstance(value, str) and value for value in vars(voice_pass).values()):
        raise PassRefused("metadata_incomplete")
    if voice_pass.voice_language not in SELECTIONS:
        raise PassRefused("unknown_language")
    if identity != voice_pass.user_id:
        raise PassRefused("identity_mismatch")
    match = ROOM.fullmatch(room)
    if match is None or (match["user_id"], match["session_id"]) != (voice_pass.user_id, voice_pass.session_id):
        raise PassRefused("room_mismatch")
    return voice_pass
