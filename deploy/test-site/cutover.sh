#!/usr/bin/env bash
# The production site (compose project hakkagpt-prod) as a copy of the test site taken at one moment (#43,
# spec #40 section 4). See README.md "Production site" for the order and the rollback.
#
#   cutover.sh env            fill the production env file from the test site's: the shared values copied once,
#                             the production names (project, ports, network, address, GeoIP directory,
#                             database and role) set; database URLs come from site.sh create-db
#   cutover.sh check          docker compose config of the production site: database, role, host and port of
#                             migrate, agent-service and gateway, the console's gateway, ports (no secrets)
#   cutover.sh tag-rollback   tag the images the test site runs now <image>:rollback-pre43
#   cutover.sh mint-probe     (test site up, right before site.sh down) a user token for one simulated user
#                             of a test login, kept in the evidence directory (mode 600, 15 minutes)
#   cutover.sh copy-db        (test site stopped) the test database into the production one, owned by its
#                             role; every table's row count compared
#   cutover.sh copy-volumes   (both sites stopped) guard, workspaces, testui-ledger, voice-models into the
#                             production volumes; file lists and SHA-256 compared; guard SQLite integrity_check
#   cutover.sh pending-ends [SECONDS]  the production login's undelivered logout notices (read-only); waits
#                             up to SECONDS (default 0) for 0; the counts also go to pending-ends.log
#   cutover.sh probe          the minted token is dead on production (its user was revoked after it was
#                             issued) and alive on the test site: in both databases, and over HTTP while it
#                             has not expired; then the token file is shredded
#   cutover.sh rollback       production stopped; the test site back on the rollback images and its own data
#
# Env: TEST_ENV (default <main checkout>/.env.v2-test), PROD_ENV (default <main checkout>/.env.prod),
# DB_CONTAINER (the PostgreSQL container holding both databases, default postgresql-db-1),
# EVIDENCE_DIR (counts, manifests, the probe token; default outside the checkout,
# ~/.local/share/hakkagpt-v2/prod/cutover-evidence). Nothing here prints a secret.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
main_checkout=$(dirname -- "$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)")
test_env=${TEST_ENV:-$main_checkout/.env.v2-test}
prod_env=${PROD_ENV:-$main_checkout/.env.prod}
evidence=${EVIDENCE_DIR:-$HOME/.local/share/hakkagpt-v2/prod/cutover-evidence}
db_container=${DB_CONTAINER:-postgresql-db-1}
rollback_tag=rollback-pre43
images=(service voice testui)
# The service that runs each image (the service image runs five; the gateway stands for them).
declare -A image_service=([service]=gateway [voice]=voice [testui]=testui)
volumes=(guard workspaces testui-ledger voice-models)

die() { echo "cutover.sh: $*" >&2; exit 1; }
now() { date -u +%Y-%m-%dT%H:%M:%SZ; }
setting() { # file, name: a non-secret setting, without sourcing the file
	[ -f "$1" ] && grep -E "^$2=" "$1" | tail -1 | cut -d= -f2- || true
}
site() { # env file, site.sh arguments
	local file=$1; shift
	HAKKAGPT_V2_TEST_ENV_FILE=$file "$here/site.sh" "$@"
}

test_project=$(setting "$test_env" HAKKAGPT_V2_TEST_PROJECT); test_project=${test_project:-hakkagpt-v2-test}
test_port=$(setting "$test_env" HAKKAGPT_V2_TEST_PORT); test_port=${test_port:-25400}
test_db=$(setting "$test_env" HAKKAGPT_V2_TEST_DB_NAME); test_db=${test_db:-hakkagpt_v2_test}

# The production names (spec #40 section 4.2); everything else is the test site's. A name the destination's
# env file already sets wins, so a rehearsal between two disposable copies never reaches production.
declare -A prod_values=(
	[HAKKAGPT_V2_TEST_PROJECT]=hakkagpt-prod
	[HAKKAGPT_V2_TEST_PORT]=25440
	[HAKKAGPT_V2_TEST_UDP_PORT]=2542
	[HAKKAGPT_V2_TEST_NET]=10.219.44
	[HAKKAGPT_V2_TEST_BIND]=0.0.0.0
	[HAKKAGPT_V2_TEST_ORIGIN]=https://hakkagpt.ouob.net
	[HAKKAGPT_V2_TEST_LIVEKIT_PUBLIC_URL]=wss://hakkagpt.ouob.net
	[HAKKAGPT_V2_TEST_GEOIP_DIR]=$HOME/.local/share/hakkagpt-v2/prod/geoip
	[HAKKAGPT_V2_TEST_DB_NAME]=hakkagpt_prod
	[HAKKAGPT_V2_TEST_DB_ROLE]=hakkagpt_prod
)
for name in "${!prod_values[@]}"; do
	value=$(setting "$prod_env" "$name")
	[ -n "$value" ] && prod_values[$name]=$value
done
prod_project=${prod_values[HAKKAGPT_V2_TEST_PROJECT]}
prod_port=${prod_values[HAKKAGPT_V2_TEST_PORT]}
prod_db=${prod_values[HAKKAGPT_V2_TEST_DB_NAME]}
prod_role=${prod_values[HAKKAGPT_V2_TEST_DB_ROLE]}
[ "$prod_project" != "$test_project" ] || die "source and destination are the same compose project ($prod_project)"

psql_admin() { docker exec -i "$db_container" psql -U postgres -v ON_ERROR_STOP=1 -At "$@"; }
running() { # any container of the project, running or not; a docker failure stops the script
	local ids
	ids=$(docker compose -p "$1" ps -aq) || die "docker compose ps failed for $1"
	[ -n "$ids" ]
}
need_stopped() { for project in "$@"; do running "$project" && die "$project still has containers (site.sh down first)"; done; return 0; }

make_env() {
	[ -f "$test_env" ] || die "missing $test_env"
	[ "$test_env" != "$prod_env" ] || die "TEST_ENV and PROD_ENV are the same file"
	git -C "$main_checkout" check-ignore -q "$prod_env" || die "$prod_env is not ignored by Git (add it to .git/info/exclude)"
	[ ! -e "$prod_env" ] || [ "$(stat -c %a "$prod_env")" = 600 ] || die "$prod_env must be mode 600"
	local fixed name
	fixed=$(for name in "${!prod_values[@]}"; do printf '%s=%s\n' "$name" "${prod_values[$name]}"; done)
	printf '%s' "$fixed" | uv run --no-project python -I -c '
import os, re, sys
source, target = sys.argv[1], sys.argv[2]
fixed = dict(line.split("=", 1) for line in sys.stdin.read().splitlines())
# Per site, never copied: the production values above, and the database URLs (site.sh create-db).
skip = set(fixed) | {"HAKKAGPT_V2_DATABASE_URL", "HAKKAGPT_SERVICE_DATABASE_URL", "HAKKAGPT_GATEWAY_DATABASE_URL",
                     "HAKKAGPT_V2_TEST_COMPOSE_EXTRA"}
pair = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
def pairs(path):
    out = {}
    for line in open(path).read().splitlines():
        match = pair.match(line)
        if match: out[match[1]] = match[2]
    return out
lines = open(target).read().splitlines() if os.path.exists(target) else []
have = pairs(target) if os.path.exists(target) else {}
copied = set_names = 0
for name, value in fixed.items():
    line = f"{name}={value}"
    if have.get(name) != value:
        lines = [old for old in lines if not old.startswith(f"{name}=")] + [line]
        set_names += 1
for name, value in pairs(source).items():
    if name in skip or name in have: continue
    lines.append(f"{name}={value}")
    copied += 1
fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as out: out.write("\n".join(lines) + "\n")
os.chmod(target, 0o600)
print(f"{target}: {set_names} production settings written, {copied} shared values copied from {source}")
' "$test_env" "$prod_env"
	echo "next: HAKKAGPT_V2_TEST_ENV_FILE=$prod_env $here/site.sh create-db"
}

check() {
	[ -f "$prod_env" ] || die "missing $prod_env"
	[ "$(setting "$prod_env" HAKKAGPT_V2_TEST_PROJECT)" = "$prod_project" ] \
		|| die "$prod_env does not set HAKKAGPT_V2_TEST_PROJECT=$prod_project (cutover.sh env)"
	# The rendered configuration holds every secret: it goes only into this parser, which prints names.
	docker compose -f "$here/compose.yml" -p "$prod_project" --env-file "$prod_env" config --format json \
		| uv run --no-project python -I -c '
import json, sys
from urllib.parse import urlsplit
config, project, db, role = json.load(sys.stdin), sys.argv[1], sys.argv[2], sys.argv[3]
problems, name = [], config["name"]
print(f"project: {name}")
if name != project: problems.append("project")
for service, name in (("migrate", "HAKKAGPT_V2_DATABASE_URL"), ("agent-service", "HAKKAGPT_SERVICE_DATABASE_URL"),
                      ("gateway", "HAKKAGPT_GATEWAY_DATABASE_URL")):
    url = urlsplit(config["services"][service]["environment"][name])
    database = url.path.lstrip("/")
    print(f"{service}: database={database} role={url.username} host={url.hostname} port={url.port}")
    if (database, url.username) != (db, role): problems.append(service)
console = config["services"]["console"]["environment"]["HAKKAGPT_CONSOLE_GATEWAY_URL"]
networks = sorted(config["services"]["console"].get("networks", {"default": None}))
print("console: gateway=" + console + " networks=" + ",".join(project + "_" + n for n in networks))
if urlsplit(console).hostname != "gateway": problems.append("console")
for service in ("nginx", "livekit"):
    for port in config["services"][service].get("ports", []):
        print(service + ": publishes %s:%s->%s/%s" % (port.get("host_ip"), port["published"], port["target"], port["protocol"]))
network = config["networks"]["default"]
print("network: %s %s" % (network.get("name", project + "_default"), network["ipam"]["config"][0]["subnet"]))
images = sorted({s.get("image", "") for s in config["services"].values() if s.get("image", "").startswith(project + "-")})
print(f"images: {images}")
if problems: sys.exit(f"cutover.sh: not production settings: {problems}")
print("check: ok")
' "$prod_project" "$prod_db" "$prod_role"
}

tag_rollback() {
	local image container id
	for image in "${images[@]}"; do
		# What runs now, not :latest (a build may have moved that already).
		container=$(docker compose -p "$test_project" ps -q "${image_service[$image]}")
		[ -n "$container" ] || die "the test site's ${image_service[$image]} is not running; nothing to tag"
		id=$(docker inspect -f '{{.Image}}' "$container")
		if docker image inspect "$test_project-$image:$rollback_tag" >/dev/null 2>&1; then
			[ "$(docker image inspect -f '{{.Id}}' "$test_project-$image:$rollback_tag")" = "$id" ] \
				|| die "$test_project-$image:$rollback_tag exists and is another image; not moving it"
		fi
		docker tag "$id" "$test_project-$image:$rollback_tag"
		echo "$test_project-$image:$rollback_tag = $id"
	done
}

copy_db() {
	need_stopped "$test_project" "$prod_project"
	[ "$test_db" != "$prod_db" ] || die "source and target database are the same"
	local busy tables
	busy=$(psql_admin -c "select count(*) from pg_stat_activity where datname in ('$test_db', '$prod_db') and pid <> pg_backend_pid()")
	[ "$busy" = 0 ] || die "$busy connections to $test_db or $prod_db are open"
	tables=$(psql_admin -d "$prod_db" -c "select count(*) from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public'")
	[ "$tables" = 0 ] || die "$prod_db is not empty ($tables relations); not restoring over it"
	echo "$(now) copying $test_db -> $prod_db (owner $prod_role)"
	# Plain objects only (no owners, no grants), created as the production role, all or nothing.
	docker exec "$db_container" pg_dump -U postgres -d "$test_db" -Fc --no-owner --no-privileges \
		| docker exec -i "$db_container" pg_restore -U postgres -d "$prod_db" --no-owner --no-privileges \
			--role="$prod_role" --exit-on-error --single-transaction
	echo "$(now) restored"
	mkdir -p "$evidence"
	local query="select format('select %L, count(*) from public.%I;', tablename, tablename) from pg_tables where schemaname = 'public' order by tablename"
	psql_admin -d "$test_db" -c "$query" | psql_admin -d "$test_db" -F $'\t' > "$evidence/rows-$test_db.tsv"
	psql_admin -d "$test_db" -c "$query" | psql_admin -d "$prod_db" -F $'\t' > "$evidence/rows-$prod_db.tsv"
	local owners
	owners=$(psql_admin -d "$prod_db" -c "select string_agg(distinct pg_get_userbyid(c.relowner), ',') from pg_class c join pg_namespace n on n.oid = c.relnamespace where n.nspname = 'public'")
	paste "$evidence/rows-$test_db.tsv" "$evidence/rows-$prod_db.tsv" | awk -F'\t' '{printf "%-34s %8s %8s\n", $1, $2, $4}'
	echo "owners in $prod_db: $owners"
	[ "$owners" = "$prod_role" ] || die "objects in $prod_db are owned by $owners, not $prod_role"
	cmp -s "$evidence/rows-$test_db.tsv" "$evidence/rows-$prod_db.tsv" || die "row counts differ (see $evidence)"
	echo "row counts: identical ($(wc -l < "$evidence/rows-$prod_db.tsv") tables)"
}

compose_version() { docker compose version --short; }

copy_volumes() {
	need_stopped "$test_project" "$prod_project"
	local tool=$prod_project-service:latest
	docker image inspect "$tool" >/dev/null 2>&1 || die "missing $tool (site.sh build first)"
	mkdir -p "$evidence"
	local volume source target
	for volume in "${volumes[@]}"; do
		source=${test_project}_$volume target=${prod_project}_$volume
		docker volume inspect "$source" >/dev/null 2>&1 || die "missing $source"
		if docker volume inspect "$target" >/dev/null 2>&1; then
			[ -z "$(docker run --rm --network none --user 0 -v "$target:/to:ro" --entrypoint find "$tool" /to -mindepth 1 -print -quit)" ] \
				|| die "$target exists and is not empty; not copying over it"
		else
			# Labelled as compose labels its own, so compose takes it as this project's volume.
			docker volume create --label "com.docker.compose.project=$prod_project" \
				--label "com.docker.compose.volume=$volume" --label "com.docker.compose.version=$(compose_version)" \
				"$target" >/dev/null
		fi
		echo "$(now) copying $source -> $target"
		# As root so owners, modes and times stay as they are; the source is mounted read-only.
		docker run --rm --network none --user 0 -v "$source:/from:ro" -v "$target:/to" --entrypoint cp "$tool" -a /from/. /to/
		local side
		for side in from to; do
			local mount=$source; [ "$side" = to ] && mount=$target
			docker run --rm --network none --user 0 -v "$mount:/v:ro" -w /v --entrypoint sh "$tool" -c '
				export LC_ALL=C
				find . -mindepth 1 \( -type d -printf "d %m %U:%G %p\n" \) -o \( -type l -printf "l %p -> %l\n" \) \
					-o \( -type f -printf "f %m %U:%G %s %p\n" \) | sort
				find . -type f -print0 | sort -z | xargs -0 -r sha256sum' > "$evidence/$volume.$side.manifest"
		done
		if ! cmp -s "$evidence/$volume.from.manifest" "$evidence/$volume.to.manifest"; then
			die "$volume: the copy differs from the source (see $evidence/$volume.*.manifest)"
		fi
		echo "$volume: identical, $(grep -c '^f ' "$evidence/$volume.to.manifest") files, manifest sha256 $(sha256sum < "$evidence/$volume.to.manifest" | cut -c1-64)"
	done
	# As the guard's own user, so the check leaves no file the guard cannot open.
	local integrity
	integrity=$(docker run --rm --network none --user 10001 -v "${prod_project}_guard:/g" --entrypoint python "$tool" -c \
		"import sqlite3; print(sqlite3.connect('file:/g/guard.db?mode=rw', uri=True).execute('pragma integrity_check').fetchone()[0])")
	echo "guard integrity_check: $integrity"
	[ "$integrity" = ok ] || die "the copied guard database fails integrity_check"
}

pending_ends() { # [seconds to wait for 0]
	local wait=${1:-0} deadline count
	[[ "$wait" =~ ^[0-9]+$ ]] || die "pending-ends takes a number of seconds"
	mkdir -p "$evidence"
	deadline=$(( $(date +%s) + wait ))
	while :; do
		count=$(docker compose -p "$prod_project" exec -T guard python -c '
import os, sqlite3
db = sqlite3.connect("file:" + os.environ["HAKKAGPT_GUARD_DATABASE"] + "?mode=ro", uri=True)
print(db.execute("select count(*) from ended").fetchone()[0])')
		echo "$(now) pending logout notices: $count" | tee -a "$evidence/pending-ends.log"
		[ "$count" = 0 ] && return 0
		[ "$(date +%s)" -ge "$deadline" ] && die "still $count pending logout notices"
		sleep 5
	done
}

entry() { echo "https://127.0.0.1:$1"; }

mint_probe() {
	running "$test_project" || die "the test site is not running"
	local device user
	# A test login that is active and has exchanged a token: its first simulated user.
	read -r device user < <(
		{ site "$test_env" guard-status; echo ---; docker compose -p "$test_project" exec -T testui cat /var/lib/hakkagpt-v2/testui/minted-users.json; } \
			| uv run --no-project python -I -c '
import json, sys
status, ledger = sys.stdin.read().split("---\n", 1)
devices = [line.split()[1] for line in status.splitlines() if line.startswith("device ")]
ledger = json.loads(ledger)
for device in devices:
    if ledger.get(device):
        print(device, ledger[device][0]); break
else:
    sys.exit("cutover.sh: no active test login has exchanged a token")')
	[ -n "${user:-}" ] || die "no probe login found"
	mkdir -p "$evidence"
	local token_file=$evidence/probe-token
	(umask 077; uv run --no-project python -I -c '
import json, ssl, sys, urllib.request
env, url, user, out = sys.argv[1:5]
key = next(line.split("=", 1)[1] for line in open(env).read().splitlines() if line.startswith("HAKKA_TESTUI_API_KEY="))
request = urllib.request.Request(url + "/api/v2/auth/tokens", method="POST",
                                 headers={"Authorization": f"Bearer {key}", "X-User-ID": user})
with urllib.request.urlopen(request, context=ssl._create_unverified_context(), timeout=15) as answer:
    issued = json.load(answer)
open(out, "w").write(issued["token"])
print("minted a token for that user, expires " + issued["expires_at"])
' "$test_env" "$(entry "$test_port")" "$user" "$token_file")
	echo "$device $user" > "$evidence/probe-login"
	echo "probe login: device $device, simulated user $user"
	echo "test site accepts it: HTTP $(probe_status "$test_port")"
}

probe_status() { # entry port: the HTTP status of listing sessions with the probe token
	uv run --no-project python -I -c '
import ssl, sys, urllib.error, urllib.request
token = open(sys.argv[2]).read().strip()
request = urllib.request.Request(sys.argv[1] + "/api/v2/assistant/sessions", headers={"Authorization": f"Bearer {token}"})
try:
    with urllib.request.urlopen(request, context=ssl._create_unverified_context(), timeout=15) as answer:
        print(answer.status)
except urllib.error.HTTPError as failure:
    print(failure.code)
' "$(entry "$1")" "$evidence/probe-token"
}

probe_db() { # database, token file: "issued_at|latest revocation of its user|alive" by the gateway's rule
	# hakka_gateway/tokens.py: a token is dead when its user's latest revocation is at or after its issue.
	local digest
	digest=$(uv run --no-project python -I -c '
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1]).read().strip().encode()).hexdigest())' "$2")
	[[ "$digest" =~ ^[0-9a-f]{64}$ ]] || die "could not hash the probe token"
	psql_admin -d "$1" -c "select t.issued_at, coalesce(r.revoked_at::text, 'none'),
		r.revoked_at is null or t.issued_at > r.revoked_at
		from gateway_user_tokens t left join gateway_user_revocations r on r.user_id = t.user_id
		where t.token_hash = '$digest'"
}

probe() {
	local token=$evidence/probe-token
	[ -f "$token" ] || die "no probe token (mint-probe before the cutover)"
	local prod_row test_row prod_http test_http
	prod_row=$(probe_db "$prod_db" "$token") test_row=$(probe_db "$test_db" "$token")
	prod_http=$(probe_status "$prod_port") test_http=$(probe_status "$test_port")
	shred -u "$token"
	{
		echo "$(now) probe login $(cat "$evidence/probe-login")"
		echo "production $prod_db: issued|revoked|alive = ${prod_row:-no such token}; HTTP $prod_http"
		echo "test site $test_db: issued|revoked|alive = ${test_row:-no such token}; HTTP $test_http"
	} | tee -a "$evidence/probe.log"
	[ "${prod_row##*|}" = f ] && [ "${test_row##*|}" = t ] || die "expected dead on production, alive on the test site"
	[ "$prod_http" = 401 ] || die "production did not refuse the token over HTTP"
	if [ "$test_http" != 200 ]; then
		# Past its 15 minutes the test site refuses it too; the databases above still decide.
		echo "probe: the token has expired, so the test site's HTTP answer ($test_http) proves nothing"
	fi
	echo "probe: ok"
}

rollback() {
	local image
	for image in "${images[@]}"; do
		docker image inspect "$test_project-$image:$rollback_tag" >/dev/null 2>&1 || die "missing $test_project-$image:$rollback_tag"
	done
	echo "$(now) rollback: stopping $prod_project and $test_project"
	site "$prod_env" down
	site "$test_env" down
	for image in "${images[@]}"; do
		docker tag "$test_project-$image:$rollback_tag" "$test_project-$image:latest"
	done
	site "$test_env" up --no-build
	echo "$(now) rollback: the test site runs the rollback images; $prod_project stays stopped and unpublished"
}

case "${1:-}" in
	env) make_env ;;
	check) check ;;
	tag-rollback) tag_rollback ;;
	mint-probe) mint_probe ;;
	copy-db) copy_db ;;
	copy-volumes) copy_volumes ;;
	pending-ends) pending_ends "${2:-0}" ;;
	probe) probe ;;
	rollback) rollback ;;
	*) awk 'NR > 1 && /^#/ { print; next } NR > 1 { exit }' "$0" >&2; exit 2 ;;
esac
