"""The command-line tool issues and revokes API keys; only their hashes reach the database."""
import hashlib

import pytest
from sqlalchemy import text

from hakka_gateway import cli

pytestmark = pytest.mark.integration


def test_issue_list_and_revoke(stack_urls, sync_engine, monkeypatch, capsys):
    monkeypatch.setenv("HAKKAGPT_GATEWAY_DATABASE_URL", stack_urls[0])

    assert cli.main(["issue", "--name", "cli-test"]) == 0
    issued = capsys.readouterr()
    key = issued.out.strip()
    key_id = issued.err.split("key_id: ")[1].split()[0]
    assert key.startswith("hkg_") and len(key) > 40

    with sync_engine.connect() as db:
        row = db.execute(text("SELECT * FROM gateway_api_keys WHERE key_id=:id"), {"id": key_id}).mappings().one()
    assert row["key_hash"] == hashlib.sha256(key.encode()).hexdigest()
    assert key not in " ".join(str(value) for value in row.values())

    assert cli.main(["list"]) == 0
    listing = capsys.readouterr().out
    assert f"{key_id}\tcli-test\t" in listing and "\tactive" in listing and key not in listing

    assert cli.main(["revoke", key_id]) == 0
    capsys.readouterr()
    assert cli.main(["revoke", "00000000-0000-0000-0000-000000000000"]) == 1
    with sync_engine.connect() as db:
        assert db.scalar(text("SELECT revoked_at FROM gateway_api_keys WHERE key_id=:id"), {"id": key_id}) is not None


def test_issue_an_administrator_key(stack_urls, sync_engine, monkeypatch, capsys):
    monkeypatch.setenv("HAKKAGPT_GATEWAY_DATABASE_URL", stack_urls[0])
    assert cli.main(["issue", "--name", "cli-admin", "--admin"]) == 0
    key_id = capsys.readouterr().err.split("key_id: ")[1].split()[0]
    assert cli.main(["issue", "--name", "cli-plain"]) == 0
    plain_id = capsys.readouterr().err.split("key_id: ")[1].split()[0]
    with sync_engine.connect() as db:
        flags = dict(db.execute(text("SELECT key_id, admin FROM gateway_api_keys WHERE key_id IN (:a, :b)"),
                                {"a": key_id, "b": plain_id}).all())
    assert flags == {key_id: True, plain_id: False}
    assert cli.main(["list"]) == 0
    listing = capsys.readouterr().out
    assert f"{key_id}\tcli-admin\tadmin\t" in listing and f"{plain_id}\tcli-plain\tordinary\t" in listing
