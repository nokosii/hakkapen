#!/usr/bin/env bash
# Run the voice worker's integration tests (voice/tests/integration) against a
# disposable PostgreSQL, Redis and LiveKit server, then remove them.
# Parallel worktrees set V2_INTEGRATION_PROJECT (compose project) and may set
# V2_VOICE_LIVEKIT_PORT (LiveKit signalling port; RTC uses the next two ports).
# Never point these tests at a shared or production LiveKit or database.
set -euo pipefail
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
project=${V2_INTEGRATION_PROJECT:-hakkagpt_v2_integration}_voice
case "$project" in hakkagpt*_voice|v2_*_voice) ;; *) echo "unexpected project name $project" >&2; exit 2;; esac
compose=(docker compose -f "$root/compose.integration.yml" -p "$project")
livekit="$project-livekit"
# livekit-server 1.13.11, pinned by digest. LiveKit runs beside the compose stack with host
# networking because WebRTC needs its advertised RTC ports to be the real ones; a compose
# port mapping would publish them under other numbers.
livekit_image=livekit/livekit-server@sha256:25cd902de7cacbd5f1f779f6a6ac1eae20ba8f56b0935934ce6b0ab80d1e3d20

if [ -z "${V2_VOICE_LIVEKIT_PORT:-}" ]; then
  # A free signalling port whose next two ports (RTC TCP and UDP) are free too.
  V2_VOICE_LIVEKIT_PORT=$(uv run --no-project python - <<'PY'
import random, socket
for _ in range(200):
    base = random.randrange(30000, 39000)
    try:
        with socket.socket() as a, socket.socket() as b, socket.socket(type=socket.SOCK_DGRAM) as c:
            a.bind(("127.0.0.1", base)); b.bind(("127.0.0.1", base + 1)); c.bind(("127.0.0.1", base + 2))
    except OSError:
        continue
    print(base)
    break
PY
)
fi
port=$V2_VOICE_LIVEKIT_PORT
key="voice-it-$(uv run --no-project python -c 'import secrets; print(secrets.token_hex(4))')"
secret=$(uv run --no-project python -c 'import secrets; print(secrets.token_hex(24))')

cleanup() {
  if [ -n "${VOICE_IT_LOG_DIR:-}" ]; then docker logs "$livekit" >"$VOICE_IT_LOG_DIR/livekit.log" 2>&1 || true; fi
  docker rm -f "$livekit" >/dev/null 2>&1 || true
  "${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT
"${compose[@]}" up -d --wait
docker run -d --name "$livekit" --network host -e LIVEKIT_CONFIG="port: $port
bind_addresses: [127.0.0.1]
rtc:
  tcp_port: $((port + 1))
  udp_port: $((port + 2))
  use_external_ip: false
  node_ip: 127.0.0.1
keys:
  $key: $secret" "${LIVEKIT_IMAGE:-$livekit_image}" >/dev/null
for _ in $(seq 60); do curl -fs -o /dev/null "http://127.0.0.1:$port" && break; sleep 1; done
curl -fs -o /dev/null "http://127.0.0.1:$port" || { echo "LiveKit did not start" >&2; exit 1; }

postgres=$("${compose[@]}" port postgres 5432)
redis=$("${compose[@]}" port redis 6379)
export HAKKAGPT_V2_TEST_DATABASE_URL="postgresql://hakkagpt_v2_test:hakkagpt_v2_test@${postgres}/hakkagpt_v2_test"  # gitleaks:allow (fake test credential)
export HAKKAGPT_V2_TEST_REDIS_URL="redis://${redis}/0"
export TEST_LIVEKIT_URL="ws://127.0.0.1:$port" TEST_LIVEKIT_API_KEY="$key" TEST_LIVEKIT_API_SECRET="$secret"
(cd "$root/service" && uv sync --locked --quiet \
  && HAKKAGPT_V2_DATABASE_URL="$HAKKAGPT_V2_TEST_DATABASE_URL" uv run --locked alembic upgrade head)
cd "$root/voice"
uv run --locked pytest tests/integration -m integration -q "$@"
