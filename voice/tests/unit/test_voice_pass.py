"""The worker takes a join only from the pass's user, in the room issued for that user and session."""
import json

import pytest

from hakka_voice.voice_pass import PassRefused, read_pass

SESSION = "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11"
ROOM = f"hakka-user-42-{SESSION}-1a2b3c4d"


def metadata(**changes):
    # The gateway's exact shape (service/hakka_common/voice_pass.py PassMetadata.to_json).
    fields = {"user_id": "user-42", "session_id": SESSION, "voice_language": "en", "key_id": "key-1",
              "credential_at": "2026-11-18T10:00:00.123456+00:00", "pass_id": "p-1", "transport": "hakkagpt-voice",
              "expires_at": "2026-11-18T10:10:00.123456+00:00"}
    fields.update(changes)
    return json.dumps({key: value for key, value in fields.items() if value is not None}, separators=(",", ":"))


def test_a_matching_participant_is_read_with_its_session_language_and_key():
    voice_pass = read_pass(ROOM, "user-42", metadata())
    assert (voice_pass.user_id, voice_pass.session_id, voice_pass.voice_language, voice_pass.key_id) == (
        "user-42", SESSION, "en", "key-1")


def test_user_ids_with_dashes_and_symbols_still_match_their_room():
    room = f"hakka-a-b:c@d.e-{SESSION}-00ff00ff"
    assert read_pass(room, "a-b:c@d.e", metadata(user_id="a-b:c@d.e")).user_id == "a-b:c@d.e"


@pytest.mark.parametrize(("room", "identity", "raw", "reason"), [
    (ROOM, "user-43", metadata(), "identity_mismatch"),
    (f"hakka-user-43-{SESSION}-1a2b3c4d", "user-42", metadata(), "room_mismatch"),
    (f"hakka-user-42-{SESSION.replace('8f', '9f')}-1a2b3c4d", "user-42", metadata(), "room_mismatch"),
    (f"agent-user-42-{SESSION}-1a2b3c4d", "user-42", metadata(), "room_mismatch"),
    (ROOM, "user-42", metadata(transport="agent-service"), "not_a_voice_pass"),
    (ROOM, "user-42", "", "metadata_unreadable"),
    (ROOM, "user-42", metadata(key_id=None), "metadata_incomplete"),
    (ROOM, "user-42", metadata(credential_at="yesterday"), "metadata_incomplete"),
    (ROOM, "user-42", metadata(expires_at=None), "metadata_incomplete"),
    (ROOM, "user-42", metadata(voice_language="fr"), "unknown_language"),
])
def test_anything_else_is_refused(room, identity, raw, reason):
    with pytest.raises(PassRefused, match=reason):
        read_pass(room, identity, raw)
