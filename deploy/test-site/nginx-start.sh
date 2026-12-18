#!/bin/sh
# Render the front nginx's configuration from the environment and run nginx (the container's command).
#   ENTRY_PORT       the HTTPS entry's port (container and host use the same number)
#   TRUSTED_PROXIES  outer proxies whose X-Forwarded-For is believed (e.g. the s1 proxy), comma-separated
#   LOCAL_PEERS      TCP peers exempt from the Taiwan rule: this host's own connections (docker gateway)
#   LAN_CLIENTS      client addresses allowed like Taiwan (the home network), direct or via the outer proxy
set -eu
: "${ENTRY_PORT:?}"
mkdir -p /etc/nginx/guard
geo_lines() { echo "$1" | tr ', ' '\n\n' | sed '/^$/d; s/$/ 1;/'; }
geo_lines "${TRUSTED_PROXIES:-}" > /etc/nginx/guard/trusted-proxies.conf
geo_lines "${LOCAL_PEERS:-}" > /etc/nginx/guard/local-peers.conf
geo_lines "${LAN_CLIENTS:-}" > /etc/nginx/guard/lan-clients.conf
cat > /etc/nginx/guard/headers.conf <<'CONF'
add_header Content-Security-Policy "frame-ancestors 'none'; object-src 'none'; base-uri 'self'" always;
add_header X-Frame-Options "DENY" always;
add_header X-Content-Type-Options "nosniff" always;
add_header Referrer-Policy "same-origin" always;
add_header Strict-Transport-Security $guard_hsts always;
CONF
cat > /etc/nginx/guard/error-pages.conf <<'CONF'
error_page 403 /_errors/403.html;
error_page 404 /_errors/404.json;
error_page 400 405 408 413 414 431 494 /_errors/400.json;
error_page 500 502 503 504 /_errors/503.json;
CONF
mkdir -p /etc/nginx/guard/errors
cd /etc/nginx/guard/errors
printf '%s' '<!doctype html><html lang="zh-Hant-TW"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>403</title><p style="font:16px/1.7 system-ui,sans-serif;margin:24px">403 · 本站只開放台灣的網路連線。This site is open to connections from Taiwan only.</p></html>' > 403.html
printf '%s' '{"error":"not_found","message":"No such page."}' > 404.json
printf '%s' '{"error":"invalid_request","message":"The request is invalid."}' > 400.json
printf '%s' '{"error":"unavailable","message":"The service is unavailable; retry later."}' > 503.json
cd /
envsubst '${ENTRY_PORT}' < /etc/nginx/nginx.conf.template > /etc/nginx/nginx.conf
nginx -t -q
exec nginx -g 'daemon off;'
