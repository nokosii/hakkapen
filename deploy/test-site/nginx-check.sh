#!/usr/bin/env bash
# The front nginx's rules, without the rest of the site (#19, V2-APITW): this nginx.conf.template and
# nginx-start.sh in front of a stub that answers for every backend, on a throwaway network. This host
# plays the outer proxy, so the X-Forwarded-For each request sends is the visitor's address.
#
#   nginx-check.sh        exit 0 when every expectation holds; prints one line per request
#
# Env: NGINX_CHECK_PORT (default 25530), NGINX_CHECK_NET (default 10.219.42). Removes what it started.
set -euo pipefail
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
port=${NGINX_CHECK_PORT:-25530}
net=${NGINX_CHECK_NET:-10.219.42}
name=hakkagpt-nginx-check-$$
nginx_image=$(grep -o 'image: nginx:[^ ]*' "$here/compose.yml" | head -1 | cut -d' ' -f2)
work=$(mktemp -d)
cleanup() {
	docker rm -f "$name-nginx" "$name-stub" >/dev/null 2>&1 || true
	docker network rm "$name" >/dev/null 2>&1 || true
	rm -rf "$work"
}
trap cleanup EXIT

mkdir -p "$work/tls" "$work/geoip"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost -keyout "$work/tls/site.key" \
	-out "$work/tls/site.crt" 2>/dev/null
chmod 644 "$work/tls/site.key"
# A tiny Taiwan list: HiNet's 168.95.0.0/16 and one Taiwan IPv6 block.
printf '168.95.0.0/16 1;\n2001:b000::/20 1;\n' > "$work/geoip/tw-networks.conf"
cat > "$work/stub.py" <<'PY'
import http.server, threading
from urllib.parse import parse_qs, urlsplit

class Stub(http.server.BaseHTTPRequestHandler):
    def answer(self):
        port, url = self.server.server_port, urlsplit(self.path)
        if port == 8060 and url.path == "/guard/api/auth":
            return self.reply(401, "")
        if port == 8060 and url.path == "/guard/api/denied":
            if parse_qs(url.query).get("kind") == ["page"]:
                return self.reply(303, "", {"Location": "/guard/login"})
            return self.reply(401, '{"error":"login_required","message":"Log in first."}')
        return self.reply(200, f"stub {port} {url.path}")

    def reply(self, status, body, headers=None):
        data = body.encode()
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = do_HEAD = answer

    def log_message(self, *args):
        pass

for p in (8060, 8040, 8050, 3000, 7880):
    threading.Thread(target=http.server.ThreadingHTTPServer(("0.0.0.0", p), Stub).serve_forever, daemon=True).start()
threading.Event().wait()
PY

docker network create --subnet "$net.0/24" --gateway "$net.1" "$name" >/dev/null
docker run -d --name "$name-stub" --network "$name" --network-alias guard --network-alias gateway \
	--network-alias console --network-alias testui --network-alias livekit \
	-v "$work/stub.py:/stub.py:ro" python:3.13-slim python /stub.py >/dev/null
# This host's connections arrive from the network's gateway: make it the trusted outer proxy, no local
# exemption, so only X-Forwarded-For decides.
docker run -d --name "$name-nginx" --network "$name" -p "127.0.0.1:$port:$port" -e TZ=UTC -e ENTRY_PORT="$port" \
	-e TRUSTED_PROXIES="$net.1" -e LOCAL_PEERS="" -e LAN_CLIENTS="192.168.31.0/24" \
	-v "$here/nginx.conf.template:/etc/nginx/nginx.conf.template:ro" -v "$here/nginx-start.sh:/nginx-start.sh:ro" \
	-v "$work/tls:/etc/nginx/tls:ro" -v "$work/geoip:/etc/nginx/geoip:ro" "$nginx_image" /nginx-start.sh >/dev/null
for _ in $(seq 1 40); do
	curl -sk -o /dev/null -H 'X-Forwarded-For: 168.95.1.1' "https://127.0.0.1:$port/guard/login" && break
	sleep 0.5
done

failed=0
expect() { # client address, method, path, expected status, [expected body start]
	local got body
	body=$(curl -sk --path-as-is -X "$2" -o - -w '\n%{http_code}' -H "X-Forwarded-For: $1" "https://127.0.0.1:$port$3")
	got=${body##*$'\n'}
	body=${body%$'\n'*}
	if [ "$got" = "$4" ] && [[ "$body" == "${5:-}"* ]]; then
		printf 'ok    %-14s %-5s %-28s %s\n' "$1" "$2" "$3" "$got"
	else
		printf 'FAIL  %-14s %-5s %-28s %s (expected %s %s) %s\n' "$1" "$2" "$3" "$got" "$4" "${5:-}" "${body:0:60}"
		failed=1
	fi
}

abroad=8.8.8.8
# The public API and LiveKit signalling: open to any address; their own keys, tokens and passes decide.
expect "$abroad" GET  /api/v2/assistant/sessions 200 "stub 8040"
expect "$abroad" POST /api/v2/auth/tokens        200 "stub 8040"
expect "2001:4860::1" GET /api/v2/assistant/sessions 200 "stub 8040"
expect "$abroad" GET  /rtc                       200 "stub 7880"
expect "$abroad" GET  /rtc/validate              200 "stub 7880"
# Paths nginx passes on as sent: they reach only the gateway, which has no such route.
expect "$abroad" GET  '/api/v2/..;/docs'          200 "stub 8040"
expect "$abroad" GET  /_errors/../api/v2/x       200 "stub 8040"
# Everything else: Taiwan only, the fixed 403 page.
for path in / /guard/login /guard/static/guard.js /docs /openapi.json /console/ /console/api/sessions \
	/testui/token /health /api/x.js /api/v2/../docs /rtcx /api/v2x /api/v2/admin/sessions /api/v2/admin \
	'/api/v2/admin/../admin/sessions' /rtc/../console '/api/v2/..%2fdocs'; do
	expect "$abroad" GET "$path" 403 "<!doctype html>"
done
expect junk GET /api/v2/assistant/sessions 200 "stub 8040"
expect junk GET / 403 "<!doctype html>"
# Taiwan and the home network: the login decides.
for client in 168.95.1.1 2001:b011::1 192.168.31.20; do
	expect "$client" GET  /                    303
	expect "$client" GET  /docs                303
	expect "$client" GET  /openapi.json        303
	expect "$client" GET  /console/            303
	expect "$client" GET  /console/api/sessions 401 '{"error":"login_required"'
	expect "$client" POST /testui/token        401 '{"error":"login_required"'
	expect "$client" GET  /guard/login         200 "stub 8060"
	expect "$client" GET  /health              200 "stub 8040"
	expect "$client" GET  /api/v2/assistant/sessions 200 "stub 8040"
	expect "$client" GET  /api/v2/admin/sessions 200 "stub 8040"
done
expect 192.168.32.20 GET / 403 "<!doctype html>"
# The hook between the login and the test front end is never reachable from outside.
expect 168.95.1.1 POST /testui/guard/ended 404 '{"error":"not_found"'
exit "$failed"
