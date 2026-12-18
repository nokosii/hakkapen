#!/usr/bin/env bash
# The acceptance run on the deployed test site (#17): Playwright through the HTTPS entry, the real model and
# speech services (spends quota: about 4 model turns, 2 recognitions, 1-2 xAI replies, a few gohakka Pro
# translations and Hakka speech units). The site must be up (site.sh up). Also one Mandarin voice turn with
# media over TCP only, as through an SSH tunnel (e2e/site-tcp.e2e.ts), checked in LiveKit's log.
#
#   acceptance.sh [playwright args]     screenshots go to TESTUI_SHOTS_DIR (default testui/test-results/shots)
#
# The site is behind its login (#19): the run logs in with password + TOTP from the Bitwarden item
# "hakkaGPT V2 test site login" (Bitwarden stays the source of truth). When TESTUI_LOGIN_PASSWORD and
# TESTUI_LOGIN_TOTP_SECRET are not already set they are read from the test site's env file
# (HAKKAGPT_V2_TEST_ENV_FILE, default <main checkout>/.env.v2-test); they are never printed. Or inject them:
#   pd run --item 'hakkaGPT V2 test site login' --field password=TESTUI_LOGIN_PASSWORD \
#     --field totp_secret=TESTUI_LOGIN_TOTP_SECRET -- make v2-site-acceptance
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
main_checkout=$(dirname -- "$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)")
env_file=${HAKKAGPT_V2_TEST_ENV_FILE:-$main_checkout/.env.v2-test}
# Read two names without sourcing the file (it holds other secrets).
for name in TESTUI_LOGIN_PASSWORD TESTUI_LOGIN_TOTP_SECRET; do
	if [ -z "${!name:-}" ] && [ -f "$env_file" ]; then
		value=$(grep -E "^$name=" "$env_file" | tail -1 | cut -d= -f2- || true)
		[ -n "$value" ] && export "$name=$value"
	fi
done
[ -n "${TESTUI_LOGIN_PASSWORD:-}" ] && [ -n "${TESTUI_LOGIN_TOTP_SECRET:-}" ] \
	|| { echo "TESTUI_LOGIN_PASSWORD and TESTUI_LOGIN_TOTP_SECRET are needed (see the top of this file)" >&2; exit 2; }
url=${HAKKAGPT_V2_TEST_URL:-https://localhost:25400}
[ "$(curl -sk --max-time 10 "$url/health")" = '{"status":"ok"}' ] || { echo "the test site at $url is not healthy" >&2; exit 1; }
cd "$here/../../testui"
out=$(mktemp)
trap 'rm -f "$out"' EXIT
set +e
TESTUI_URL="$url" bunx playwright test --config e2e/site.config.ts "$@" 2>&1 | tee "$out"
status=${PIPESTATUS[0]}
set -e
# The TCP-only voice run (e2e/site-tcp.e2e.ts): LiveKit must have selected its ICE/TCP candidate on the entry
# port for that participant, which is the path an SSH tunnel leaves.
tcp_user=$(grep -o '"tcp_user":"[^"]*"' "$out" | tail -1 | cut -d'"' -f4 || true)
if [ -n "$tcp_user" ]; then
	selected=$(docker logs hakkagpt-v2-test-livekit-1 2>&1 | grep 'participant active' | grep "\"participant\": \"$tcp_user\"" \
		| grep -o '\[local\]\[selected:1\][^"]*' | head -1 || true)
	echo "LiveKit selected for $tcp_user: ${selected:-nothing}"
	case "$selected" in *"tcp4 host 127.0.0.1:25400"*) ;; *) echo "the TCP-only voice run did not use ICE/TCP on 25400" >&2; status=1;; esac
fi
exit "$status"
