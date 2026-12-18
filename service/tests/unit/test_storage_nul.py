"""Stored JSON loses U+0000 and nothing else (#44)."""
import json

from hakka_service.storage import storage_engine, stored_json, without_nul


def test_only_nul_is_removed_from_every_string_keys_included():
    value = {"a\x00b": ["%PDF\x00\x01\x7f\t\n\ufeff客", {"n": 1, "f": 1.5, "t": True, "z": None}], "k": ("\x00",)}
    assert without_nul(value) == {"ab": ["%PDF\x01\x7f\t\n\ufeff客", {"n": 1, "f": 1.5, "t": True, "z": None}],
                                  "k": [""]}
    # Text that merely looks like the escape is ordinary text and stays.
    assert without_nul("C:\\u0000") == "C:\\u0000"


def test_stored_json_is_the_default_serialisation_without_nul():
    value = {"text": "客\x00語\x01", "list": [1, "\\u0000"]}
    assert stored_json(value) == json.dumps({"text": "客語\x01", "list": [1, "\\u0000"]})


def test_the_storage_engine_writes_json_through_it():
    engine = storage_engine("postgresql+asyncpg://user:pass@127.0.0.1:1/db")
    assert engine.sync_engine.dialect._json_serializer is stored_json
