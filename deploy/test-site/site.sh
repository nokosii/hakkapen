#!/usr/bin/env bash
# Start, stop and inspect the V2 test site (compose project hakkagpt-v2-test). See README.md here.
#
#   site.sh create-db   once: the site's database and its own role on the host PostgreSQL (2503), named by
#                       HAKKAGPT_V2_TEST_DB_NAME / _DB_ROLE (default hakkagpt_v2_test); writes the URLs
#   site.sh init        once (repeatable): fill the env file (provider keys from .env.v2-e2e, service
#                       token, LiveKit key, TLS certificate), build, migrate, issue the two API keys
#   site.sh build       build the site's three images (tagged <project>-service|voice|testui:latest)
#   site.sh up [--no-build]  build if needed (--no-build: only the images already built), migrate, start
#                       everything, wait until healthy
#   site.sh down        stop and remove the containers (volumes and database kept)
#   site.sh status      each component's state, from inside the compose network
#   site.sh logs [svc]  follow the logs
#   site.sh geoip-update        refresh the Taiwan network list the front nginx allows (login, #19)
#   site.sh guard-set-password  the login password, from $HAKKAGPT_GUARD_NEW_PASSWORD or stdin
#   site.sh guard-set-totp      the login's TOTP key (base32), from $HAKKAGPT_GUARD_NEW_TOTP or stdin
#   site.sh guard-enroll-code   a one-time setup code for the first TOTP or passkey in the browser
#   site.sh guard-clear-totp | guard-status | guard-revoke DEVICE|all | guard-delete-passkey ID
#   site.sh guard-unlock IP|all  clear failed-login counts and locks
#
# Env: HAKKAGPT_V2_TEST_ENV_FILE (default <main checkout>/.env.v2-test, mode 600, git-ignored through
# .git/info/exclude). The env file may also set HAKKAGPT_V2_TEST_PROJECT, _PORT (entry), _UDP_PORT (voice
# media, default entry + 1), _NET, _BIND, _ORIGIN, _TRUSTED_PROXIES, _LIVEKIT_NODE_IP, _COMPOSE_EXTRA (a disposable copy uses its own),
# _DB_NAME and _DB_ROLE (the production site, hakkagpt_prod; see README.md "Production site").
# Nothing in this script prints a secret (guard-enroll-code prints only the one-time code).
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
main_checkout=$(dirname -- "$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)")
env_file=${HAKKAGPT_V2_TEST_ENV_FILE:-$main_checkout/.env.v2-test}
e2e_env_file=${HAKKAGPT_V2_E2E_ENV_FILE:-$main_checkout/.env.v2-e2e}
state_dir=${HAKKAGPT_V2_TEST_STATE_DIR:-$HOME/.local/share/hakkagpt-v2/test-site}
# Read without sourcing the file (it holds secrets): only these non-secret names.
setting() { [ -f "$env_file" ] && grep -E "^$1=" "$env_file" | tail -1 | cut -d= -f2- || true; }
project=$(setting HAKKAGPT_V2_TEST_PROJECT); project=${project:-hakkagpt-v2-test}
port=$(setting HAKKAGPT_V2_TEST_PORT); port=${port:-25400}
udp_port=$(setting HAKKAGPT_V2_TEST_UDP_PORT); udp_port=${udp_port:-$((port + 1))}
export HAKKAGPT_V2_TEST_PROJECT=$project HAKKAGPT_V2_TEST_PORT=$port HAKKAGPT_V2_TEST_UDP_PORT=$udp_port
compose=(docker compose -f "$here/compose.yml" -p "$project" --env-file "$env_file")
# A disposable copy may add its own compose file (e.g. a throwaway database): HAKKAGPT_V2_TEST_COMPOSE_EXTRA.
extra=$(setting HAKKAGPT_V2_TEST_COMPOSE_EXTRA)
[ -n "$extra" ] && compose+=(-f "$extra")
db_container=postgresql-db-1

die() { echo "site.sh: $*" >&2; exit 1; }

db_name=$(setting HAKKAGPT_V2_TEST_DB_NAME); db_name=${db_name:-hakkagpt_v2_test}
db_role=$(setting HAKKAGPT_V2_TEST_DB_ROLE); db_role=${db_role:-hakkagpt_v2_test}
check_db_names() { # they go into SQL statements and URLs: a plain lower-case PostgreSQL name only
	local name
	for name in "$db_name" "$db_role"; do
		[[ "$name" =~ ^[a-z_][a-z0-9_]{0,62}$ ]] || die "database and role names must match [a-z_][a-z0-9_]*: $name"
	done
}

# Set NAME=VALUE in the env file (mode 600) without printing it; keeps every other line.
put() { # name, value (value via stdin to keep it off the process list)
	printf '%s' "$2" | uv run --no-project python -c '
import os, re, sys
path, name, value = sys.argv[1], sys.argv[2], sys.stdin.read()
if "\n" in value or "'"'"'" in value: sys.exit(f"refusing a multi-line or quoted value for {name}")
lines = open(path).read().splitlines() if os.path.exists(path) else []
line = f"{name}={value}"
lines = [line if re.match(rf"{re.escape(name)}=", old) else old for old in lines]
if line not in lines: lines.append(line)
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as out: out.write("\n".join(lines) + "\n")
os.chmod(path, 0o600)
' "$env_file" "$1"
}
has() { [ -f "$env_file" ] && grep -q "^$1=." "$env_file"; }
random_hex() { head -c "$1" /dev/urandom | od -An -tx1 | tr -d ' \n'; }

check_env_file() {
	[ -f "$env_file" ] || die "missing $env_file (run create-db and init first)"
	[ "$(stat -c %a "$env_file")" = 600 ] || die "$env_file must be mode 600"
	must_be_ignored
}

must_be_ignored() {
	git -C "$main_checkout" check-ignore -q "$env_file" || die "$env_file is not ignored by Git (add it to .git/info/exclude)"
}

exists() { # kind (database|role), name
	local table=pg_database column=datname
	[ "$1" = role ] && table=pg_roles column=rolname
	[ "$(docker exec "$db_container" psql -U postgres -Atc "select count(*) from $table where $column='$2'")" = 1 ]
}

# Resumable: the URL (with the generated password) is written first, then the role and the database are
# created if missing. A role that exists without a URL here is someone else's: refuse.
create_db() {
	check_db_names
	must_be_ignored
	if ! has HAKKAGPT_V2_DATABASE_URL; then
		exists role "$db_role" && die "role $db_role exists but $env_file has no URL; not touching it"
		local password; password=$(random_hex 24)
		local hostpart="$db_role:$password@host.docker.internal:2503/$db_name"
		put HAKKAGPT_V2_DATABASE_URL "postgresql+psycopg://$hostpart"
		put HAKKAGPT_SERVICE_DATABASE_URL "postgresql+asyncpg://$hostpart"
		put HAKKAGPT_GATEWAY_DATABASE_URL "postgresql+asyncpg://$hostpart"
	fi
	if ! exists role "$db_role"; then
		local verifier
		# The server logs every statement, so it gets only a SCRAM-SHA-256 verifier, never the password.
		verifier=$(grep '^HAKKAGPT_V2_DATABASE_URL=' "$env_file" | sed -E 's#^[^:]+://[^:]+:([^@]+)@.*#\1#' | tr -d '\n' | uv run --no-project python -c '
import base64, hashlib, hmac, os, sys
password, salt, rounds = sys.stdin.read().encode(), os.urandom(16), 4096
salted = hashlib.pbkdf2_hmac("sha256", password, salt, rounds)
client = hmac.new(salted, b"Client Key", "sha256").digest()
server = hmac.new(salted, b"Server Key", "sha256").digest()
b64 = lambda raw: base64.b64encode(raw).decode()
print(f"SCRAM-SHA-256${rounds}:{b64(salt)}${b64(hashlib.sha256(client).digest())}:{b64(server)}")')
		docker exec -i "$db_container" psql -U postgres -v ON_ERROR_STOP=1 -q <<SQL
CREATE ROLE $db_role LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT PASSWORD '$verifier';
SQL
		echo "created role $db_role"
	fi
	if ! exists database "$db_name"; then
		# The role owns only its database; nothing on any other database is granted.
		docker exec -i "$db_container" psql -U postgres -v ON_ERROR_STOP=1 -q <<SQL
CREATE DATABASE $db_name OWNER $db_role ENCODING 'UTF8' TEMPLATE template0;
REVOKE ALL ON DATABASE $db_name FROM PUBLIC;
GRANT CONNECT, TEMPORARY ON DATABASE $db_name TO $db_role;
SQL
		docker exec "$db_container" psql -U postgres -d "$db_name" -v ON_ERROR_STOP=1 -qc \
			"REVOKE ALL ON SCHEMA public FROM PUBLIC; ALTER SCHEMA public OWNER TO $db_role;"
		echo "created database $db_name owned by $db_role"
	fi
	echo "database ready; URLs in $env_file"
}

issue_key() { # env name, key name, [--admin]; the key goes straight into the env file
	has "$1" && return
	local key
	key=$("${compose[@]}" run --rm --no-deps -T gateway python -m hakka_gateway.cli issue --name "$2" "${@:3}") \
		|| die "issuing the $2 key failed"
	[[ "$key" =~ ^[A-Za-z0-9_-]{20,}$ ]] || die "the $2 key came back malformed; nothing written"
	put "$1" "$key"
}

init() {
	[ -f "$env_file" ] || die "missing $env_file (run create-db first)"
	[ -f "$e2e_env_file" ] || die "missing $e2e_env_file (provider keys)"
	# Provider keys: copied from the e2e env file, never printed.
	local name value
	for name in HAKKAGPT_SERVICE_OPENROUTER_API_KEY GOHAKKA_PRO_API_KEY SERPAPI_API_KEY SERPENT_API_KEY \
		TAVILY_API_KEY SEARCH_API_KEY SEARCH_API_URL RAGFLOW_API_KEY RAGFLOW_MCP_URL XAI_API_KEY XAI_VOICE \
		GOHAKKA_ASR_URL GOHAKKA_ASR_TOKEN; do
		has "$name" && continue
		value=$(uv run --no-project --with python-dotenv python -c 'import sys; from dotenv import dotenv_values; print(dotenv_values(sys.argv[1]).get(sys.argv[2]) or "", end="")' "$e2e_env_file" "$name")
		[ -n "$value" ] && put "$name" "$value"
	done
	has HAKKAGPT_INTERNAL_SERVICE_TOKEN || put HAKKAGPT_INTERNAL_SERVICE_TOKEN "$(random_hex 32)"
	has LIVEKIT_API_KEY || put LIVEKIT_API_KEY "hakkagpt-v2-test-$(random_hex 4)"
	has LIVEKIT_API_SECRET || put LIVEKIT_API_SECRET "$(random_hex 32)"
	has HAKKAGPT_V2_TEST_CLASSIFIER_DIR || put HAKKAGPT_V2_TEST_CLASSIFIER_DIR "$HOME/.local/share/hakkagpt-v2/language-id/classifiers"
	has HAKKAGPT_V2_TEST_TLS_DIR || put HAKKAGPT_V2_TEST_TLS_DIR "$state_dir/tls"
	has HAKKAGPT_V2_TEST_GEOIP_DIR || put HAKKAGPT_V2_TEST_GEOIP_DIR "$state_dir/geoip"
	has HAKKAGPT_GUARD_HOOK_TOKEN || put HAKKAGPT_GUARD_HOOK_TOKEN "$(random_hex 32)"
	check_env_file
	local tls; tls=$(grep '^HAKKAGPT_V2_TEST_TLS_DIR=' "$env_file" | cut -d= -f2-)
	if [ ! -f "$tls/site.crt" ]; then
		mkdir -p "$tls" && chmod 700 "$tls"
		# Self-signed, for localhost and 127.0.0.1 (the SSH tunnel's end). Browsers warn once.
		openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=hakkagpt-v2-test localhost" \
			-addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
			-keyout "$tls/site.key" -out "$tls/site.crt" 2>/dev/null
		# nginx in its container reads the key as root; nobody else on the host does.
		chmod 600 "$tls/site.key"
		echo "made a self-signed certificate in $tls"
	fi
	"${compose[@]}" build
	"${compose[@]}" run --rm migrate
	issue_key HAKKA_TESTUI_API_KEY testui-site
	issue_key HAKKAGPT_CONSOLE_ADMIN_KEY console-site --admin
	echo "env file ready: $env_file"
}

status() {
	local name container state
	printf '%-14s %s\n' COMPONENT STATE
	for name in nginx guard testui gateway agent-service voice livekit redis console; do
		container=$("${compose[@]}" ps -q "$name" 2>/dev/null || true)
		if [ -z "$container" ]; then state=absent
		else state=$(docker inspect -f '{{.State.Status}}{{if .State.Health}} ({{.State.Health.Status}}){{end}}' "$container"); fi
		printf '%-14s %s\n' "$name" "$state"
	done
	# The details only the internal network sees: the Agent Service's own health (translation state).
	printf '%-14s %s\n' "agent /health" "$("${compose[@]}" exec -T agent-service python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8030/health', timeout=3).read().decode())" 2>/dev/null || echo unreachable)"
	printf '%-14s %s\n' "entry /health" "$(curl -sk --max-time 10 "https://127.0.0.1:$port/health" || echo unreachable)"
	local networks; networks=$(grep -c ' 1;$' "$(geoip_dir)/tw-networks.conf" 2>/dev/null || true)
	printf '%-14s %s\n' "taiwan list" "${networks:-0} networks"
}

geoip_dir() { local dir; dir=$(setting HAKKAGPT_V2_TEST_GEOIP_DIR); echo "${dir:-$state_dir/geoip}"; }

# The front nginx refuses to start without the list file; an empty one lets only this host in.
ensure_geoip_list() {
	local dir; dir=$(geoip_dir)
	mkdir -p "$dir"
	[ -f "$dir/tw-networks.conf" ] && return
	echo "# No Taiwan networks yet: only this host's own connections get in. Run site.sh geoip-update." > "$dir/tw-networks.conf"
	echo "site.sh: no Taiwan network list yet; run site.sh geoip-update (until then only this host gets in)" >&2
}

guard() { # hakka_guard CLI inside the running guard container; secrets only through stdin or its env
	"${compose[@]}" exec -T guard python -m hakka_guard "$@"
}

secret_to_guard() { # env name, command: the value from that env or stdin, never on a command line
	local name=$1; shift
	if [ -n "${!name:-}" ]; then printf '%s\n' "${!name}" | guard "$@"; else guard "$@"; fi
}

up() { # [--no-build]
	local build=--build
	case "${1:-}" in
		"") ;;
		--no-build) build=--no-build ;;
		*) die "up takes only --no-build" ;;
	esac
	check_env_file
	has HAKKA_TESTUI_API_KEY && has HAKKAGPT_CONSOLE_ADMIN_KEY || die "API keys missing (run init first)"
	has HAKKAGPT_GUARD_HOOK_TOKEN && has HAKKAGPT_V2_TEST_GEOIP_DIR || die "login settings missing (run init again)"
	if [ "$build" = --no-build ]; then
		# compose would try to pull a missing image; refuse instead: these are only ever built here.
		local image
		for image in service voice testui; do
			docker image inspect "$project-$image:latest" >/dev/null 2>&1 \
				|| die "image $project-$image:latest is missing (run site.sh build first)"
		done
	fi
	ensure_geoip_list
	"${compose[@]}" up -d "$build" --remove-orphans
	# nginx renders its configuration from the mounted template only when it starts, and compose does not
	# recreate it when only that file changed: restart it so a changed template is always in force.
	"${compose[@]}" restart nginx
	echo "waiting for every component to be healthy (the voice worker's first start downloads its models)..."
	for _ in $(seq 1 120); do
		if [ "$(curl -sk --max-time 10 "https://127.0.0.1:$port/health")" = '{"status":"ok"}' ]; then
			status; echo "up: https://localhost:$port/ (console: https://localhost:$port/console/)"; return
		fi
		sleep 5
	done
	status; die "not healthy after 10 minutes"
}

case "${1:-}" in
	create-db) create_db ;;
	init) init ;;
	build) check_env_file; "${compose[@]}" build ;;
	up) shift; up "$@" ;;
	# Stopping needs no env file: the project's containers are found by name.
	down) docker compose -p "$project" down --remove-orphans ;;
	status) check_env_file; status ;;
	logs) shift; docker compose -p "$project" logs -f --tail 100 "$@" ;;
	geoip-update) GEOIP_DIR=$(geoip_dir) COMPOSE_PROJECT=$project "$here/geoip-update.sh" ;;
	guard-set-password) check_env_file; secret_to_guard HAKKAGPT_GUARD_NEW_PASSWORD set-password ;;
	guard-set-totp) check_env_file; secret_to_guard HAKKAGPT_GUARD_NEW_TOTP set-totp ;;
	guard-enroll-code) check_env_file; guard enroll-code ;;
	guard-clear-totp) check_env_file; guard clear-totp ;;
	guard-status) check_env_file; guard status ;;
	guard-revoke) check_env_file; guard revoke "${2:?device ID or all}" ;;
	guard-delete-passkey) check_env_file; guard delete-passkey "${2:?passkey ID}" ;;
	guard-unlock) check_env_file; guard unlock "${2:?client address or all}" ;;
	*) sed -n '2,25p' "$0" >&2; exit 2 ;;
esac
