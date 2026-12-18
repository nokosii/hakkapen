"""The key tool refuses to run without a database setting and never needs one to print help."""
import pytest

from hakka_gateway import cli


def test_without_a_database_url_the_tool_exits_with_an_error(monkeypatch, capsys):
    monkeypatch.delenv("HAKKAGPT_GATEWAY_DATABASE_URL", raising=False)
    assert cli.main(["list"]) == 2
    assert "HAKKAGPT_GATEWAY_DATABASE_URL" in capsys.readouterr().err


def test_issue_requires_a_name():
    with pytest.raises(SystemExit):
        cli.main(["issue"])
