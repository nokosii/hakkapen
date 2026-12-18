#!/usr/bin/env bash
# Refresh the Taiwan network list the front nginx allows (login-guard layer 1/3; #19).
#
#   geoip-update.sh            (site.sh geoip-update runs it with the site's settings)
#
# Download GeoLite2 Country -> check it (168.95.1.1 = TW, 8.8.8.8 = US, enough networks) -> write the
# list next to the old one -> nginx -t and reload. Any failure keeps the list in use, prints FAILED on
# stderr and exits 1. Without any list, nginx lets only this host's own connections in (fail closed).
# Env: GEOIP_DIR (required), GEOIP_URL, COMPOSE_PROJECT (to reload its nginx; skipped when not running).
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
url=${GEOIP_URL:-https://github.com/P3TERX/GeoLite.mmdb/releases/latest/download/GeoLite2-Country.mmdb}
dir=${GEOIP_DIR:?set GEOIP_DIR}
list=$dir/tw-networks.conf
fail() { echo "geoip-update: FAILED: $*" >&2; exit 1; }

mkdir -p "$dir"
work=$(mktemp -d "$dir/.update.XXXXXX")
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 3 --max-time 300 -o "$work/country.mmdb" "$url" || fail "download"
uv run --no-project --with maxminddb==2.8.2 python -I "$here/geoip-networks.py" "$work/country.mmdb" "$work/tw-networks.conf" \
	|| fail "the downloaded database is not usable"
if [ -f "$list" ] && cmp -s "$work/tw-networks.conf" "$list"; then echo "geoip-update: unchanged"; exit 0; fi
[ -f "$list" ] && cp -p "$list" "$work/previous.conf"
mv -f "$work/tw-networks.conf" "$list"

nginx=""
[ -n "${COMPOSE_PROJECT:-}" ] && nginx=$(docker compose -p "$COMPOSE_PROJECT" ps -q nginx 2>/dev/null || true)
if [ -n "$nginx" ]; then
	if ! docker exec "$nginx" nginx -t -q || ! docker exec "$nginx" nginx -s reload; then
		if [ -f "$work/previous.conf" ]; then mv -f "$work/previous.conf" "$list"; else rm -f "$list"; fi
		docker exec "$nginx" nginx -s reload || true
		fail "nginx refused the new list; the previous one is back"
	fi
fi
echo "geoip-update: updated ($(grep -c ' 1;$' "$list") networks)"
