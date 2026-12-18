"""deploy/test-site/site.sh with docker, git and curl replaced by stubs that record their arguments (#43).

The test site keeps its database names and its building start; the production site names its own
database and role in its env file and starts without building.
"""
import os
import stat
import subprocess
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[3] / "deploy" / "test-site" / "site.sh"

DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "docker $*" >> "$STUB_LOG"
case "$*" in
  *"select count(*)"*) echo 0 ;;                       # no such role or database yet
  "exec -i "*) cat >> "$STUB_LOG" ;;                   # SQL on stdin
  "image inspect "*) for missing in $STUB_MISSING; do [ "$3" = "$missing" ] && exit 1; done; exit 0 ;;
  *" exec "*) exit 1 ;;
esac
exit 0
"""
GIT = """#!/usr/bin/env bash
case "$*" in *check-ignore*) exit 0 ;; esac
exec "$REAL_GIT" "$@"
"""
CURL = """#!/usr/bin/env bash
echo '{"status":"ok"}'
"""


@pytest.fixture
def site(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {"docker": DOCKER, "git": GIT, "curl": CURL}.items():
        path = bin_dir / name
        path.write_text(body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    env_file = tmp_path / "site.env"
    log = tmp_path / "calls.log"

    def run(*args, settings="", missing=""):
        env_file.write_text(settings)
        env_file.chmod(0o600)
        log.write_text("")
        env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "STUB_LOG": str(log),
               "STUB_MISSING": missing, "REAL_GIT": subprocess.check_output(["which", "git"], text=True).strip(),
               "HAKKAGPT_V2_TEST_ENV_FILE": str(env_file), "HAKKAGPT_V2_TEST_STATE_DIR": str(tmp_path / "state")}
        done = subprocess.run(["bash", str(SITE), *args], env=env, capture_output=True, text=True, timeout=120)
        return done, log.read_text(), env_file.read_text()

    return run


READY = ("HAKKA_TESTUI_API_KEY=k1\nHAKKAGPT_CONSOLE_ADMIN_KEY=k2\nHAKKAGPT_GUARD_HOOK_TOKEN=t\n"
         "HAKKAGPT_V2_TEST_GEOIP_DIR={geoip}\n")


def test_create_db_keeps_the_test_names_by_default(site):
    done, calls, env = site("create-db")
    assert done.returncode == 0, done.stderr
    assert "CREATE ROLE hakkagpt_v2_test LOGIN" in calls
    assert "CREATE DATABASE hakkagpt_v2_test OWNER hakkagpt_v2_test" in calls
    assert "@host.docker.internal:2503/hakkagpt_v2_test\n" in env
    assert "postgresql+psycopg://hakkagpt_v2_test:" in env
    assert "hakkagpt_prod" not in calls + env


def test_create_db_uses_the_names_from_the_env_file(site):
    done, calls, env = site("create-db", settings="HAKKAGPT_V2_TEST_DB_NAME=hakkagpt_prod\n"
                                                  "HAKKAGPT_V2_TEST_DB_ROLE=hakkagpt_prod\n")
    assert done.returncode == 0, done.stderr
    assert "CREATE ROLE hakkagpt_prod LOGIN" in calls
    assert "CREATE DATABASE hakkagpt_prod OWNER hakkagpt_prod" in calls
    assert "GRANT CONNECT, TEMPORARY ON DATABASE hakkagpt_prod TO hakkagpt_prod" in calls
    for name in ("HAKKAGPT_V2_DATABASE_URL", "HAKKAGPT_SERVICE_DATABASE_URL", "HAKKAGPT_GATEWAY_DATABASE_URL"):
        line = next(line for line in env.splitlines() if line.startswith(name + "="))
        assert "://hakkagpt_prod:" in line and line.endswith("@host.docker.internal:2503/hakkagpt_prod")
    assert "hakkagpt_v2_test" not in calls
    # The server is given a SCRAM verifier, never the generated password.
    password = env.split("://hakkagpt_prod:", 1)[1].split("@", 1)[0]
    assert "PASSWORD 'SCRAM-SHA-256$4096:" in calls and password not in calls


@pytest.mark.parametrize("line", ["HAKKAGPT_V2_TEST_DB_NAME=x';drop", "HAKKAGPT_V2_TEST_DB_ROLE=Prod",
                                  "HAKKAGPT_V2_TEST_DB_NAME=1prod"])
def test_a_name_that_is_not_a_plain_identifier_is_refused_before_anything_runs(site, line):
    done, calls, _ = site("create-db", settings=line + "\n")
    assert done.returncode != 0
    assert "must match" in done.stderr
    assert calls == ""


def test_up_still_builds_by_default(site, tmp_path):
    done, calls, _ = site("up", settings=READY.format(geoip=tmp_path / "geoip"))
    assert done.returncode == 0, done.stderr
    assert " up -d --build --remove-orphans" in calls
    assert "image inspect" not in calls


def test_up_no_build_starts_from_the_built_images(site, tmp_path):
    settings = READY.format(geoip=tmp_path / "geoip") + "HAKKAGPT_V2_TEST_PROJECT=hakkagpt-prod\n"
    done, calls, _ = site("up", "--no-build", settings=settings)
    assert done.returncode == 0, done.stderr
    assert " -p hakkagpt-prod " in calls
    assert " up -d --no-build --remove-orphans" in calls
    assert "--build" not in calls.replace("--no-build", "")
    for image in ("service", "voice", "testui"):
        assert f"image inspect hakkagpt-prod-{image}:latest" in calls


def test_up_no_build_refuses_when_an_image_is_missing(site, tmp_path):
    settings = READY.format(geoip=tmp_path / "geoip") + "HAKKAGPT_V2_TEST_PROJECT=hakkagpt-prod\n"
    done, calls, _ = site("up", "--no-build", settings=settings, missing="hakkagpt-prod-voice:latest")
    assert done.returncode != 0
    assert "hakkagpt-prod-voice:latest is missing" in done.stderr
    assert " up -d" not in calls


def test_up_refuses_an_unknown_option(site, tmp_path):
    done, calls, _ = site("up", "--fast", settings=READY.format(geoip=tmp_path / "geoip"))
    assert done.returncode != 0
    assert " up -d" not in calls


def test_build_builds_only(site, tmp_path):
    done, calls, _ = site("build", settings=READY.format(geoip=tmp_path / "geoip"))
    assert done.returncode == 0, done.stderr
    assert calls.strip().endswith(" build")
    assert " up " not in calls


def test_down_still_works_with_a_bad_database_name(site):
    done, calls, _ = site("down", settings="HAKKAGPT_V2_TEST_DB_NAME=Bad-Name\n")
    assert done.returncode == 0, done.stderr
    assert " down --remove-orphans" in calls


def test_down_needs_no_env_file_and_keeps_the_project(site):
    done, calls, _ = site("down")
    assert done.returncode == 0, done.stderr
    assert calls.strip() == "docker compose -p hakkagpt-v2-test down --remove-orphans"
