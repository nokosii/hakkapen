#!/usr/bin/env bash
# Playwright text flow of the test front end against a real local V2 backend:
# disposable PostgreSQL and Redis (compose.integration.yml), the real Agent Service
# with a scripted slow model (e2e/scripted_service.py), the real gateway, a freshly
# issued API key, and the built SvelteKit app. Everything is removed afterwards.
#
#   testui/e2e/run.sh [playwright args]
#
# With TESTUI_E2E_VOICE=1 it runs the voice flows instead (e2e/voice-*.e2e.ts, spends real quota): also a
# disposable LiveKit server, the real voice worker with real xAI speech, gohakka-infra recognition and Hakka
# speech (through e2e/gohakka_relay.py, which can fail requests on purpose) and the real language
# identification models, and gohakka Pro for Hakka replies. Keys come only from the git-ignored env file
# HAKKAGPT_V2_E2E_ENV_FILE (default <repo>/.env.v2-e2e) and are never printed.
#
# With TESTUI_E2E_RAW_LEVEL=1 it runs e2e/raw-level.e2e.ts on the same voice stack instead (#46): the worker takes
# HAKKAGPT_VOICE_RAW_LEVEL from this environment; TESTUI_RAW_LEVEL_EXPECT, _SET and _LABEL say what the run checks.
# HAKKAGPT_V2_E2E_ENV_FILE=- takes the keys from this environment instead of a file (a loader injected them).
#
# With TESTUI_E2E_KIT_RULES=1 it runs e2e/kit-rules.e2e.ts on the same voice stack instead (#47): the worker takes
# HAKKAGPT_VOICE_RAW_LEVEL, _REUSE_LAST_LANGUAGE, _CONFIDENCE_DROP and _NOISE_THRESHOLD from this environment and
# loads the language identification timeout double (e2e/lid_double); TESTUI_KIT_RULES_EXPECT (on|off) and _LABEL
# say what the run checks. TESTUI_ASR_UPSTREAM and TESTUI_ASR_TOKEN_FILE send recognition to a gohakka-infra that
# returns per-segment confidence (an isolated stack) instead of GOHAKKA_ASR_URL; Hakka speech still goes there.
# Only Mandarin replies holding 明天 are long (the 停 case), so fewer real speech requests are spent.
#
# Env: V2_TESTUI_E2E_PROJECT (compose project, default hakkagpt_v2_testui_e2e),
#      V2_TESTUI_E2E_PORT_BASE (consecutive loopback ports from here, default 25261: three for text,
#      eight for voice), TESTUI_SHOTS_DIR (where screenshots go, default testui/test-results/shots),
#      TESTUI_E2E_KEEP_LOGS=<dir> (keep the processes' logs there).
set -euo pipefail
testui=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
root=$(cd -- "$testui/.." && pwd)
service_dir="$root/service"
project=${V2_TESTUI_E2E_PROJECT:-hakkagpt_v2_testui_e2e}
case "$project" in hakkagpt|hakkagpt-v2-test) echo "refusing to use a deployment project name" >&2; exit 2;; esac
base=${V2_TESTUI_E2E_PORT_BASE:-25261}
service_port=$base gateway_port=$((base + 1)) ui_port=$((base + 2))
livekit_port=$((base + 3)) relay_port=$((base + 6)) worker_health_port=$((base + 7))
voice=${TESTUI_E2E_VOICE:-0}
raw_level=${TESTUI_E2E_RAW_LEVEL:-0}
kit_rules=${TESTUI_E2E_KIT_RULES:-0}
[ "$raw_level" = 1 ] && voice=1
[ "$kit_rules" = 1 ] && voice=1
compose=(docker compose -f "$root/compose.integration.yml" -p "$project")
livekit="$project-livekit"
# livekit-server 1.13.11, pinned by digest (as scripts/voice-integration.sh).
livekit_image=livekit/livekit-server@sha256:25cd902de7cacbd5f1f779f6a6ac1eae20ba8f56b0935934ce6b0ab80d1e3d20
logs=$(mktemp -d)
pids=()

cleanup() {
	for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
	for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
	if [ "$voice" = 1 ]; then
		docker logs "$livekit" >"$logs/livekit.log" 2>&1 || true
		docker rm -f "$livekit" >/dev/null 2>&1 || true
	fi
	"${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
	if [ -n "${TESTUI_E2E_KEEP_LOGS:-}" ]; then mkdir -p "$TESTUI_E2E_KEEP_LOGS" && cp -r "$logs"/. "$TESTUI_E2E_KEEP_LOGS"/; fi
	rm -rf "$logs"
}
trap cleanup EXIT

wait_for() { # url, pid, name
	for _ in $(seq 1 240); do
		kill -0 "$2" 2>/dev/null || { echo "$3 exited during startup:" >&2; tail -20 "$logs/$3.log" >&2; exit 1; }
		curl -fsS "$1" >/dev/null 2>&1 && return 0
		sleep 0.5
	done
	echo "$3 did not start" >&2; tail -20 "$logs/$3.log" >&2; exit 1
}

"${compose[@]}" up -d --wait
postgres=$("${compose[@]}" port postgres 5432)
redis=$("${compose[@]}" port redis 6379)
database="hakkagpt_v2_test:hakkagpt_v2_test@${postgres}/hakkagpt_v2_test"  # gitleaks:allow (fake test credential)
service_token=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
export HAKKAGPT_SERVICE_DATABASE_URL="postgresql+asyncpg://$database"
export HAKKAGPT_SERVICE_REDIS_URL="redis://${redis}/0"
export HAKKAGPT_SERVICE_WORKSPACE_DIR="$logs/workspaces"
export HAKKAGPT_SERVICE_OPENROUTER_API_KEY="e2e-no-network"
export HAKKAGPT_SERVICE_OPENROUTER_BASE_URL="http://127.0.0.1:9/v1"
export HAKKAGPT_GATEWAY_DATABASE_URL="postgresql+asyncpg://$database"
export HAKKAGPT_GATEWAY_AGENT_SERVICE_URL="http://127.0.0.1:$service_port"
export HAKKAGPT_INTERNAL_SERVICE_TOKEN="$service_token"

service_args=()
if [ "$voice" = 1 ]; then
	env_file=${HAKKAGPT_V2_E2E_ENV_FILE:-$root/.env.v2-e2e}
	[ "$env_file" = - ] || [ -f "$env_file" ] || { echo "missing V2 e2e env file: $env_file" >&2; exit 2; }
	# Read the keys into this shell (never printed). The env file's ASR address is the containers' view
	# (host.docker.internal); on the host it is loopback.
	eval "$(uv run --no-project --with python-dotenv python - "$env_file" <<'PY'
import os, shlex, sys
from urllib.parse import urlsplit, urlunsplit
from dotenv import dotenv_values
values = dict(os.environ) if sys.argv[1] == "-" else dotenv_values(sys.argv[1])
asr = urlsplit(values["GOHAKKA_ASR_URL"])
values["GOHAKKA_ASR_URL"] = urlunsplit(asr._replace(netloc="127.0.0.1" + (f":{asr.port}" if asr.port else "")))
for name in ("XAI_API_KEY", "XAI_VOICE", "GOHAKKA_ASR_URL", "GOHAKKA_ASR_TOKEN", "GOHAKKA_PRO_API_KEY"):
    print(f"e2e_{name}={shlex.quote(values.get(name) or '')}")
PY
)"
	livekit_key="testui-e2e-$(head -c 4 /dev/urandom | od -An -tx1 | tr -d ' \n')"
	livekit_secret=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
	docker rm -f "$livekit" >/dev/null 2>&1 || true
	docker run -d --name "$livekit" --network host -e LIVEKIT_CONFIG="port: $livekit_port
bind_addresses: [127.0.0.1]
rtc:
  tcp_port: $((livekit_port + 1))
  udp_port: $((livekit_port + 2))
  use_external_ip: false
  node_ip: 127.0.0.1
keys:
  $livekit_key: $livekit_secret" "$livekit_image" >/dev/null
	for _ in $(seq 60); do curl -fs -o /dev/null "http://127.0.0.1:$livekit_port" && break; sleep 1; done
	export HAKKAGPT_GATEWAY_LIVEKIT_URL="http://127.0.0.1:$livekit_port"
	export HAKKAGPT_GATEWAY_LIVEKIT_PUBLIC_URL="ws://127.0.0.1:$livekit_port"
	export HAKKAGPT_GATEWAY_LIVEKIT_API_KEY="$livekit_key" HAKKAGPT_GATEWAY_LIVEKIT_API_SECRET="$livekit_secret"
	service_args=(--voice)
fi

cd "$service_dir"
HAKKAGPT_V2_DATABASE_URL="postgresql+psycopg://$database" uv run --locked alembic upgrade head >"$logs/alembic.log" 2>&1
# TZ=UTC as in the containers: AgentScope stamps stored messages with the local clock, without a zone.
long_voice_marker=""
[ "$kit_rules" = 1 ] && long_voice_marker=明天
HAKKA_TESTUI_E2E_LONG_VOICE_MARKER=$long_voice_marker GOHAKKA_PRO_API_KEY=${e2e_GOHAKKA_PRO_API_KEY:-} TZ=UTC PYTHONPATH=. \
	uv run --locked python "$testui/e2e/scripted_service.py" --port "$service_port" "${service_args[@]}" >"$logs/service.log" 2>&1 &
pids+=($!); wait_for "http://127.0.0.1:$service_port/health" "${pids[-1]}" service
uv run --locked python -m hakka_gateway --port "$gateway_port" >"$logs/gateway.log" 2>&1 &
pids+=($!); wait_for "http://127.0.0.1:$gateway_port/health" "${pids[-1]}" gateway
# The key goes straight into the test UI server's environment; it is never printed.
api_key=$(uv run --locked python -m hakka_gateway.cli issue --name testui-e2e 2>/dev/null)

if [ "$voice" = 1 ]; then
	relay_args=()
	[ -n "${TESTUI_ASR_UPSTREAM:-}" ] && relay_args=(--asr-upstream "$TESTUI_ASR_UPSTREAM" --asr-token-file "$TESTUI_ASR_TOKEN_FILE")
	uv run --locked python "$testui/e2e/gohakka_relay.py" --port "$relay_port" --upstream "$e2e_GOHAKKA_ASR_URL" "${relay_args[@]}" >"$logs/relay.log" 2>&1 &
	pids+=($!); wait_for "http://127.0.0.1:$relay_port/__e2e/calls" "${pids[-1]}" relay
	cd "$root/voice"
	uv sync --locked --quiet
	worker_pythonpath=${PYTHONPATH:-}
	if [ "$kit_rules" = 1 ]; then
		export TESTUI_LID_SLOW_FILE="$logs/lid-slow"
		: >"$TESTUI_LID_SLOW_FILE"
		worker_pythonpath="$testui/e2e/lid_double${worker_pythonpath:+:$worker_pythonpath}"
	fi
	PYTHONPATH=$worker_pythonpath TESTUI_LID_SLOW_FILE=${TESTUI_LID_SLOW_FILE:-} LIVEKIT_URL="ws://127.0.0.1:$livekit_port" LIVEKIT_API_KEY="$livekit_key" LIVEKIT_API_SECRET="$livekit_secret" \
		HAKKAGPT_VOICE_AGENT_SERVICE_URL="http://127.0.0.1:$service_port" HAKKAGPT_VOICE_HEALTH_PORT="$worker_health_port" \
		XAI_API_KEY="$e2e_XAI_API_KEY" XAI_VOICE="${e2e_XAI_VOICE:-eve}" \
		GOHAKKA_ASR_URL="http://127.0.0.1:$relay_port" GOHAKKA_ASR_TOKEN="$e2e_GOHAKKA_ASR_TOKEN" \
		HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR="${HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR:-$HOME/.local/share/hakkagpt-v2/language-id/classifiers}" \
		HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR="${HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR:-${HF_HUB_CACHE:-$HOME/.cache/huggingface/hub}}" \
		uv run --locked python -m hakka_voice.agent start --log-level INFO >"$logs/worker.log" 2>&1 &
	pids+=($!)
	for _ in $(seq 1 240); do
		kill -0 "${pids[-1]}" 2>/dev/null || { echo "voice worker exited during startup:" >&2; tail -20 "$logs/worker.log" >&2; exit 1; }
		grep -q "registered worker" "$logs/worker.log" && break
		sleep 0.5
	done
	grep -q "registered worker" "$logs/worker.log" || { echo "voice worker did not register" >&2; tail -20 "$logs/worker.log" >&2; exit 1; }
	unset e2e_XAI_API_KEY e2e_GOHAKKA_ASR_TOKEN e2e_GOHAKKA_PRO_API_KEY
fi

cd "$testui"
bun run build >"$logs/build.log" 2>&1 || { tail -20 "$logs/build.log" >&2; exit 1; }
HAKKA_TESTUI_GATEWAY_URL="http://127.0.0.1:$gateway_port" HAKKA_TESTUI_API_KEY="$api_key" \
	HOST=127.0.0.1 PORT="$ui_port" ORIGIN="http://127.0.0.1:$ui_port" node build >"$logs/ui.log" 2>&1 &
pids+=($!); wait_for "http://127.0.0.1:$ui_port/" "${pids[-1]}" ui

config=e2e/playwright.config.ts
[ "$voice" = 1 ] && config=e2e/voice.config.ts
[ "$raw_level" = 1 ] && config=e2e/raw-level.config.ts
[ "$kit_rules" = 1 ] && config=e2e/kit-rules.config.ts
set +e
TESTUI_URL="http://127.0.0.1:$ui_port" TESTUI_API_KEY_CHECK="$api_key" TESTUI_GOHAKKA_RELAY="http://127.0.0.1:$relay_port" \
	TESTUI_LIVEKIT_URL="http://127.0.0.1:$livekit_port" TESTUI_LIVEKIT_API_KEY="${livekit_key:-}" TESTUI_LIVEKIT_API_SECRET="${livekit_secret:-}" \
	bunx playwright test --config "$config" "$@"
status=$?
set -e
# The live quota this run spent at gohakka-infra (recognition, Hakka speech).
[ "$voice" = 1 ] && echo "gohakka-infra requests: $(curl -fsS "http://127.0.0.1:$relay_port/__e2e/calls" || echo unknown)"
if [ "$raw_level" = 1 ]; then
	# A raw run is only a raw run if the worker took the page's microphone reports as raw.
	reports=$(grep -c '"voice_microphone_reported".*"raw_level": true' "$logs/worker.log" || true)
	echo "microphone reports taken as raw: $reports"
	if [ "${TESTUI_RAW_LEVEL_EXPECT:-}" = raw ] && [ "$reports" = 0 ]; then
		echo "TESTUI_RAW_LEVEL_EXPECT=raw, but the worker took no microphone report as raw" >&2; status=1
	fi
fi
if [ "$kit_rules" = 1 ]; then
	# The worker's own account of each rule (log fields only; the log never holds what was said).
	grep -E '"voice_utterance_dropped"|"voice_language_identified"|"voice_utterance_trace"|"voice_microphone_reported"' \
		"$logs/worker.log" >"$logs/worker-voice-lines.jsonl" || true
	echo "low_confidence drops: $(grep -c '"voice_utterance_dropped".*"low_confidence"' "$logs/worker.log" || true)"
	echo "identifications reusing the last language: $(grep -c '"voice_language_identified".*"reused_language": true' "$logs/worker.log" || true)"
fi
exit $status
