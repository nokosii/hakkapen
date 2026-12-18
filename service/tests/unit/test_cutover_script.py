"""deploy/test-site/cutover.sh `env`: which names the destination gets (#43).

Production keeps its fixed names; a destination env file that already names its own site (a rehearsal
between two disposable copies) keeps those, so the script never reaches production from there.
"""
import os
import stat
import subprocess
from pathlib import Path

import pytest

CUTOVER = Path(__file__).resolve().parents[3] / "deploy" / "test-site" / "cutover.sh"
GIT = """#!/usr/bin/env bash
case "$*" in *check-ignore*) exit 0 ;; esac
exec "$REAL_GIT" "$@"
"""
SOURCE = """HAKKAGPT_V2_TEST_PROJECT=hakkagpt-reh-src
HAKKAGPT_V2_TEST_PORT=25480
HAKKAGPT_V2_TEST_DB_NAME=reh_src
HAKKAGPT_V2_DATABASE_URL=postgresql+psycopg://reh_src:secret@db/reh_src
HAKKAGPT_SERVICE_DATABASE_URL=postgresql+asyncpg://reh_src:secret@db/reh_src
HAKKAGPT_GATEWAY_DATABASE_URL=postgresql+asyncpg://reh_src:secret@db/reh_src
HAKKAGPT_V2_TEST_COMPOSE_EXTRA=/tmp/src-extra.yml
HAKKA_TESTUI_API_KEY=shared-key
LIVEKIT_API_SECRET=shared-secret
"""


@pytest.fixture
def cutover(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    git = bin_dir / "git"
    git.write_text(GIT)
    git.chmod(git.stat().st_mode | stat.S_IXUSR)
    source, target = tmp_path / "src.env", tmp_path / "dst.env"
    source.write_text(SOURCE)

    def run(*args, target_text=None):
        if target_text is not None:
            target.write_text(target_text)
            target.chmod(0o600)
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "TEST_ENV": str(source),
               "PROD_ENV": str(target), "EVIDENCE_DIR": str(tmp_path / "evidence"),
               "REAL_GIT": subprocess.check_output(["which", "git"], text=True).strip()}
        done = subprocess.run(["bash", str(CUTOVER), *args], env=env, capture_output=True, text=True, timeout=120)
        values = dict(line.split("=", 1) for line in target.read_text().splitlines() if "=" in line) \
            if target.exists() else {}
        return done, values

    return run


def test_a_new_destination_gets_the_production_names(cutover):
    done, values = cutover("env")
    assert done.returncode == 0, done.stderr
    assert values["HAKKAGPT_V2_TEST_PROJECT"] == "hakkagpt-prod"
    assert values["HAKKAGPT_V2_TEST_PORT"] == "25440"
    assert values["HAKKAGPT_V2_TEST_DB_NAME"] == values["HAKKAGPT_V2_TEST_DB_ROLE"] == "hakkagpt_prod"
    assert values["HAKKA_TESTUI_API_KEY"] == "shared-key"
    # Per site, never copied: the database URLs and a disposable copy's extra compose file.
    assert not {"HAKKAGPT_V2_DATABASE_URL", "HAKKAGPT_SERVICE_DATABASE_URL", "HAKKAGPT_GATEWAY_DATABASE_URL",
                "HAKKAGPT_V2_TEST_COMPOSE_EXTRA"} & set(values)
    assert "secret" not in done.stdout + done.stderr


def test_a_destination_that_names_its_own_site_keeps_those_names(cutover):
    done, values = cutover("env", target_text="HAKKAGPT_V2_TEST_PROJECT=hakkagpt-reh-dst\n"
                                              "HAKKAGPT_V2_TEST_PORT=25490\n"
                                              "HAKKAGPT_V2_TEST_DB_NAME=reh_dst\nHAKKAGPT_V2_TEST_DB_ROLE=reh_dst\n")
    assert done.returncode == 0, done.stderr
    assert values["HAKKAGPT_V2_TEST_PROJECT"] == "hakkagpt-reh-dst"
    assert values["HAKKAGPT_V2_TEST_PORT"] == "25490"
    assert values["HAKKAGPT_V2_TEST_DB_NAME"] == "reh_dst"
    assert "hakkagpt-prod" not in "".join(values.values())
    assert values["LIVEKIT_API_SECRET"] == "shared-secret"


def test_source_and_destination_must_differ(cutover):
    done, _ = cutover("env", target_text="HAKKAGPT_V2_TEST_PROJECT=hakkagpt-reh-src\n")
    assert done.returncode != 0
    assert "same compose project" in done.stderr
