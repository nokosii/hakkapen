#!/usr/bin/env bash
# Browser tests of the read-only console on a disposable real stack:
# PostgreSQL + Redis (compose.integration.yml), the Agent Service with the
# scripted model, the gateway, and the console server holding a seeded
# administrator key. Nothing outside the stack is called. Removed afterwards.
#
#   V2_CONSOLE_E2E_PROJECT=hakkagpt_v2_console_<task> console/tests/e2e/run.sh [playwright args]
# Its own project variable: the gate may run it while V2_INTEGRATION_PROJECT is in use by make v2-integration.
#
# CONSOLE_E2E_SHOTS=<dir> also writes the acceptance screenshots there.
# CONSOLE_E2E_HOLD=<file> starts the stack, writes its console URL to <file> and keeps it up until killed.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../../.." && pwd)
project=${V2_CONSOLE_E2E_PROJECT:-hakkagpt_v2_console_e2e}
case "$project" in hakkagpt|hakkagpt-v2-test) echo "refusing to use a deployment project name" >&2; exit 2;; esac
compose=(docker compose -f "$root/compose.integration.yml" -p "$project")
service="$root/service"
console="$root/console"
work=$(mktemp -d)
chmod 700 "$work"
pids=()

cleanup() {
	for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
	wait 2>/dev/null || true
	"${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
	rm -rf "$work"
}
trap cleanup EXIT

free_port() { uv run --no-project python -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'; }

wait_for() { # url, pid
	for _ in $(seq 1 300); do
		kill -0 "$2" 2>/dev/null || { echo "process for $1 exited" >&2; return 1; }
		curl -fsS -o /dev/null "$1" 2>/dev/null && return 0
		sleep 0.2
	done
	echo "timed out waiting for $1" >&2
	return 1
}

"${compose[@]}" up -d --wait >/dev/null 2>&1
database="postgresql://hakkagpt_v2_test:hakkagpt_v2_test@$("${compose[@]}" port postgres 5432)/hakkagpt_v2_test"  # gitleaks:allow (fake test credential)
redis="redis://$("${compose[@]}" port redis 6379)/0"
(cd "$service" && HAKKAGPT_V2_DATABASE_URL="$database" uv run --locked alembic upgrade head >/dev/null)
(cd "$console" && bun run build >"$work/build.log" 2>&1) || { cat "$work/build.log" >&2; exit 1; }

service_port=$(free_port); gateway_port=$(free_port); console_port=$(free_port)
token="console-e2e-service-token-$(uv run --no-project python -c 'import secrets; print(secrets.token_hex(16))')"
async_db="${database/postgresql:/postgresql+asyncpg:}"

(cd "$service" && exec env HAKKAGPT_SERVICE_DATABASE_URL="$async_db" HAKKAGPT_SERVICE_REDIS_URL="$redis" \
	HAKKAGPT_SERVICE_WORKSPACE_DIR="$work/workspaces" HAKKAGPT_SERVICE_OPENROUTER_API_KEY=console-e2e-no-network \
	HAKKAGPT_SERVICE_OPENROUTER_BASE_URL=http://127.0.0.1:9/v1 HAKKAGPT_INTERNAL_SERVICE_TOKEN="$token" \
	uv run --locked python -m tests.integration.service_process --port "$service_port" >"$work/service.log" 2>&1) &
pids+=($!)
wait_for "http://127.0.0.1:$service_port/health" "${pids[-1]}"

(cd "$service" && exec env HAKKAGPT_GATEWAY_DATABASE_URL="$async_db" \
	HAKKAGPT_GATEWAY_AGENT_SERVICE_URL="http://127.0.0.1:$service_port" HAKKAGPT_INTERNAL_SERVICE_TOKEN="$token" \
	uv run --locked python -m hakka_gateway --port "$gateway_port" >"$work/gateway.log" 2>&1) &
pids+=($!)
wait_for "http://127.0.0.1:$gateway_port/health" "${pids[-1]}"

(cd "$service" && uv run --locked python -m tests.console_seed "http://127.0.0.1:$gateway_port" "$database") >"$work/seed.json"
admin_key=$(uv run --no-project python -c 'import json, sys; print(json.load(open(sys.argv[1]))["admin_key"])' "$work/seed.json")

(cd "$service" && exec env HAKKAGPT_CONSOLE_ADMIN_KEY="$admin_key" HAKKAGPT_CONSOLE_GATEWAY_URL="http://127.0.0.1:$gateway_port" \
	HAKKAGPT_CONSOLE_STATIC_DIR="$console/build" \
	uv run --locked python -m hakka_console --port "$console_port" >"$work/console.log" 2>&1) &
pids+=($!)
wait_for "http://127.0.0.1:$console_port/console/" "${pids[-1]}"

if [ -n "${CONSOLE_E2E_HOLD:-}" ]; then
	# Keep the stack up for a manual look; the seed (with the admin key) stays in the private work dir.
	echo "console: http://127.0.0.1:$console_port/console/  seed: $work/seed.json" | tee "$CONSOLE_E2E_HOLD"
	while :; do sleep 3600 & wait $!; done
fi
status=0
(cd "$console" && CONSOLE_E2E_BASE_URL="http://127.0.0.1:$console_port/console/" CONSOLE_E2E_SEED="$work/seed.json" \
	CONSOLE_E2E_GATEWAY_URL="http://127.0.0.1:$gateway_port" \
	./node_modules/.bin/playwright test "$@") || status=$?
# The held key must never appear in what the processes logged.
if grep -qF "$admin_key" "$work"/*.log; then echo "the administrator key appeared in a log" >&2; status=1; fi
if [ "$status" -ne 0 ]; then tail -n 40 "$work"/*.log >&2 || true; fi
exit "$status"
