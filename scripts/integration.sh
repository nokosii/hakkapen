#!/usr/bin/env bash
# Run the V2 integration tests against a disposable PostgreSQL and Redis, then remove them.
# Parallel worktrees set V2_INTEGRATION_PROJECT=hakkagpt_v2_integration_<task>.
# Never point these tests at a shared or production database.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
project=${V2_INTEGRATION_PROJECT:-hakkagpt_v2_integration}
case "$project" in hakkagpt|hakkagpt-v2-test) echo "refusing to use a deployment project name" >&2; exit 2;; esac
compose=(docker compose -f "$root/compose.integration.yml" -p "$project")

cleanup() { "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true; }
trap cleanup EXIT
"${compose[@]}" up -d --wait
postgres=$("${compose[@]}" port postgres 5432)
redis=$("${compose[@]}" port redis 6379)
export HAKKAGPT_V2_TEST_DATABASE_URL="postgresql://hakkagpt_v2_test:hakkagpt_v2_test@${postgres}/hakkagpt_v2_test"  # gitleaks:allow (fake test credential)
export HAKKAGPT_V2_TEST_REDIS_URL="redis://${redis}/0"
cd "$root/service"
HAKKAGPT_V2_DATABASE_URL="$HAKKAGPT_V2_TEST_DATABASE_URL" uv run --locked alembic upgrade head
uv run --locked pytest tests/integration -m integration -q "$@"
