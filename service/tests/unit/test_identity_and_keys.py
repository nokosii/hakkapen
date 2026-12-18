"""Pure rules: assistant identity, key hashing and caller input validation."""
import hashlib
import re

import pytest
from pydantic import ValidationError

from hakka_gateway import keys
from hakka_common.errors import USER_ID_PATTERN
from hakka_gateway.schemas import TextSubmission
from hakka_service.identity import leader_id_for_user
from hakka_service.schemas import UserIdentity
from hakka_service.settings import ServiceSettings


def test_the_main_assistant_id_is_a_hash_of_the_user_id():
    assert leader_id_for_user("user-1") == "leader-" + hashlib.sha256(b"user-1").hexdigest()
    assert leader_id_for_user("user-1") == leader_id_for_user("user-1")
    assert leader_id_for_user("user-1") != leader_id_for_user("user-2")


def test_new_keys_are_random_and_stored_only_as_sha256():
    first, second = keys.new_key(), keys.new_key()
    assert first != second and first.startswith("hkg_") and len(first) >= 40
    assert keys.hash_key(first) == hashlib.sha256(first.encode()).hexdigest()
    assert first not in keys.hash_key(first)


@pytest.mark.parametrize("user_id", ["1", "user-42", "a.b_c:d@e", "x" * 128])
def test_accepted_user_ids(user_id):
    assert re.fullmatch(USER_ID_PATTERN, user_id)
    assert UserIdentity(user_id=user_id).user_id == user_id


@pytest.mark.parametrize("user_id", ["", " user", "has space", "x" * 129, "-first", "a/b", "使用者"])
def test_refused_user_ids(user_id):
    with pytest.raises(ValidationError):
        UserIdentity(user_id=user_id)


def test_blank_messages_are_refused():
    with pytest.raises(ValidationError):
        TextSubmission(request_id="3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d",
                       session_id="8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11", text=" \n ")


def test_the_coordinator_uses_the_same_database_through_psycopg():
    settings = ServiceSettings(database_url="postgresql+asyncpg://u:p@db.internal:5432/v2", redis_url="redis://r")
    assert settings.coordinator_database_url == "postgresql+psycopg://u:p@db.internal:5432/v2"


def test_settings_never_read_an_implicit_env_file():
    assert ServiceSettings.model_config.get("env_file") is None
