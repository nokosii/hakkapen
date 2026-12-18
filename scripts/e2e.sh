#!/usr/bin/env bash
# V2 tests against the real external services (OpenRouter, gohakka Pro, search providers,
# RAGFlow), on a disposable PostgreSQL and Redis that are removed afterwards.
# Keys come only from an explicit, git-ignored env file (ADR-0006):
# HAKKAGPT_V2_E2E_ENV_FILE, default <repo>/.env.v2-e2e. These tests spend real quota.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
env_file=${HAKKAGPT_V2_E2E_ENV_FILE:-$root/.env.v2-e2e}
[ -f "$env_file" ] || { echo "missing V2 e2e env file: $env_file" >&2; exit 2; }
project=${V2_INTEGRATION_PROJECT:-hakkagpt_v2_e2e}
case "$project" in hakkagpt|hakkagpt-v2-test) echo "refusing to use a deployment project name" >&2; exit 2;; esac
compose=(docker compose -f "$root/compose.integration.yml" -p "$project")

cleanup() { "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT
"${compose[@]}" up -d --wait
postgres=$("${compose[@]}" port postgres 5432)
redis=$("${compose[@]}" port redis 6379)
export HAKKAGPT_V2_TEST_DATABASE_URL="postgresql://hakkagpt_v2_test:hakkagpt_v2_test@${postgres}/hakkagpt_v2_test"  # gitleaks:allow (fake test credential)
export HAKKAGPT_V2_TEST_REDIS_URL="redis://${redis}/0"
export HAKKAGPT_V2_E2E_ENV_FILE="$env_file"
cd "$root/service"
HAKKAGPT_V2_DATABASE_URL="$HAKKAGPT_V2_TEST_DATABASE_URL" uv run --locked alembic upgrade head
# Arguments replace the default test path, so a single file can be run on its own.
uv run --locked pytest -m e2e -q "${@:-tests/e2e}"
