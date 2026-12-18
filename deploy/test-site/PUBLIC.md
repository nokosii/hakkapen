# Making the test site public (#19)

How `https://hakka-v2-test.ouob.net` reaches this host's test site, the same way `lat.ouob.net` and
`3c.ouob.net` (Morari) work today. **Do this only after the owner has approved going public** (a separate
approval from merging #19). The status below says which steps are done and by whom.

```
browser ──HTTPS 443──> s1: nginx proxy manager (Taiwan or home network only, real client address)
                          └──HTTPS──> this host 192.168.31.129:25400 (front nginx: Taiwan rule again, login)
browser ──UDP 2541 (voice media)──> router (forwards 2500-2799) ──> this host 192.168.31.129:2541 (LiveKit)
```

Order: this host first (so the site is ready before anything points at it), then s1, DNS, the router,
then check. Each step says why, so nothing needs looking up.

## Status (2026-11-19, done by an agent with the owner's approval, decision V2-PUBLIC)

| Step | State |
| --- | --- |
| 1. This host | Done: the seven env lines, `make v2-site-up`, daily GeoIP timer installed (next run printed by `systemctl --user list-timers hakkagpt-v2-geoip.timer`) |
| 2. s1 proxy host | Done through the NPM API: proxy host `hakka-v2-test.ouob.net` (id 63) with the fields and Advanced block below, plus `hakka-v2-test-location.conf`; nothing else on s1 changed. Before: NPM's nginx configuration and its host, certificate and access-list lists were copied aside |
| 3. DNS | Done through the Cloudflare API: `CNAME hakka-v2-test -> z.ouob.net`, DNS only. The token works only from the home IPv4 address, so calls must go out over IPv4 |
| 4. Router | Nothing to add: the router already forwards 2500-2799 (TCP and UDP) to this host, so voice media uses UDP `2541` |
| 5. Check | Done by the agent on 2026-11-19 (evidence on #19): from Taiwan outside the home network the login page and the login; from Singapore the API with a key, 401 without, 403 on every page, and UDP 2541 reaching LiveKit; in Chromium through the public address one text and one voice turn and the console. Still worth doing yourself: step 5.1 on a phone with mobile data |

How the agent did steps 2 and 3, for next time: NPM's API at `http://192.168.31.48:81/api` (`POST /tokens` with
the Bitwarden item `npm s1`, then `POST /nginx/proxy-hosts` with the table's values; certificate id 24 is the
`*.ouob.net` one); Cloudflare's API with the Bitwarden item `cloudflare apikey limit to 122.117.83.213` (custom
field `CLOUDFLARE_ZONE_API`, the whole value is the token). Both credentials only through `pd run`.

## 1. This host

Add to the env file `/home/swy/hakkaGPT/.env.v2-test` (one line each; the agent can do this step for you):

```bash
HAKKAGPT_V2_TEST_BIND=0.0.0.0                       # publish 25400/tcp and the UDP port beyond loopback
HAKKAGPT_V2_TEST_TRUSTED_PROXIES=192.168.31.48      # s1: its X-Forwarded-For names the visitor
HAKKAGPT_V2_TEST_LAN_CLIENTS=192.168.31.0/24        # the home network, allowed like Taiwan (as on s1)
HAKKAGPT_V2_TEST_ORIGIN=https://hakka-v2-test.ouob.net          # passkeys work on this address
HAKKAGPT_V2_TEST_LIVEKIT_PUBLIC_URL=wss://hakka-v2-test.ouob.net  # where browsers join voice rooms
HAKKAGPT_V2_TEST_LIVEKIT_NODE_IP=122.117.83.213     # the home's public IPv4: `dig +short z.ouob.net`
HAKKAGPT_V2_TEST_UDP_PORT=2541                      # voice media inside the router's forwarded 2500-2799
```

Then:

```bash
make v2-site-up                              # restarts with the new settings
deploy/test-site/site.sh geoip-update     # fresh Taiwan list
```

- `192.168.31.48` is s1 as this host sees it (Morari's logs show it). If s1's address changes, change
  this line, or every visitor through s1 is refused (fail closed).
- The public IPv4 is what LiveKit tells browsers to send voice to. If the home's public address changes,
  update the line and `make v2-site-up` again; until then voice connects but carries no sound.
- Passkeys added on `https://localhost:25400` stop working (they belong to that address); log in with
  TOTP and add a passkey again on the public address. Through an SSH tunnel the login offers TOTP only.

Refresh the Taiwan list daily with a user timer (times in UTC):

```bash
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/hakkagpt-v2-geoip.service <<'EOF'
[Unit]
Description=Refresh the V2 test site's Taiwan network list
[Service]
Type=oneshot
Environment=PATH=/home/swy/.local/bin:/usr/local/bin:/usr/bin:/bin
Environment=HAKKAGPT_V2_TEST_ENV_FILE=/home/swy/hakkaGPT/.env.v2-test
ExecStart=/home/swy/hakkaGPT/deploy/test-site/site.sh geoip-update
EOF
cat > ~/.config/systemd/user/hakkagpt-v2-geoip.timer <<'EOF'
[Unit]
Description=Daily Taiwan network list for the V2 test site
[Timer]
OnCalendar=*-*-* 03:40:00 UTC
RandomizedDelaySec=30min
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload && systemctl --user enable --now hakkagpt-v2-geoip.timer
journalctl --user -u hakkagpt-v2-geoip -n 20     # "updated", "unchanged", or FAILED with the reason
```

A failed refresh keeps the list in use; it never empties it.

## 2. s1: nginx proxy manager

s1 already has the GeoIP2 module and a Taiwan-or-home-network rule (`$lat_allow`, defined in
`/data/nginx/custom/http_top.conf` for `lat.ouob.net`). The new host reuses it.

**a. One file on s1** (the host path `/home/swy/nginxproxymanager/data/nginx/custom/` is the container's
`/data/nginx/custom/`):

```bash
ssh s1
cat > /home/swy/nginxproxymanager/data/nginx/custom/hakka-v2-test-location.conf <<'EOF'
# Body of "location /" for hakka-v2-test.ouob.net (hakkaGPT #19), included from the host's Advanced field.
# X-Forwarded-For and X-Real-IP carry only the real TCP peer; whatever the visitor sent is dropped.
proxy_set_header Upgrade            $http_upgrade;
proxy_set_header Connection         $http_connection;
proxy_http_version 1.1;
proxy_set_header Host               $host;
proxy_set_header X-Forwarded-Scheme $scheme;
proxy_set_header X-Forwarded-Proto  $scheme;
proxy_set_header X-Forwarded-For    $realip_remote_addr;
proxy_set_header X-Real-IP          $realip_remote_addr;
# Text replies stream (SSE) and voice signalling is a WebSocket: no buffering, long reads.
proxy_buffering off;
proxy_read_timeout 1h;
proxy_send_timeout 1h;
client_max_body_size 2m;
proxy_pass $forward_scheme://$server:$port$request_uri;
EOF
exit
```

**b. A new proxy host** in the NPM web page (Hosts → Proxy Hosts → Add Proxy Host):

| Tab | Field | Value |
| --- | --- | --- |
| Details | Domain Names | `hakka-v2-test.ouob.net` |
| | Scheme | `https` (this host's entry speaks only HTTPS; its self-signed certificate is fine, NPM does not check it) |
| | Forward Hostname / IP | `192.168.31.129` (this host, `s5.ouob.tw`) |
| | Forward Port | `25400` |
| | Cache Assets | off |
| | Block Common Exploits | on |
| | Websockets Support | on |
| | Access List | Publicly Accessible (the rule below does the limiting) |
| SSL | SSL Certificate | the existing `*.ouob.net` certificate (the one `lat.ouob.net` uses) |
| | Force SSL, HTTP/2 Support, HSTS Enabled | on |
| Advanced | Custom Nginx Configuration | the block below |

```nginx
# hakkaGPT #19: trust no client X-Real-IP on this host (replaces the global LAN/Docker/CDN list here).
set_real_ip_from unix:;
# Taiwan or the home network only, for every location of this host (see http_top.conf), except the
# public API (not its administrator reads) and voice signalling, which any address may use (V2-APITW).
set $hakka_v2_allow $lat_allow;
if ($uri ~ "^/(api/v2/(?!admin(/|$))|rtc(/|$))") {
    set $hakka_v2_allow 1;
}
if ($hakka_v2_allow = 0) {
    return 403;
}
location / {
    include /data/nginx/custom/hakka-v2-test-location.conf;
}
```

Save, then check on s1 that NPM accepted it and kept the rule:

```bash
ssh s1 'docker exec nginxproxymanager-npm-1 nginx -t'
ssh s1 'docker exec nginxproxymanager-npm-1 sh -c "grep -l hakka-v2-test /data/nginx/proxy_host/*.conf | xargs grep -n hakka_v2_allow"'
```

Why: `set_real_ip_from unix:` stops NPM's global setting from believing an `X-Real-IP` sent from the home
network; the `if`s sit at server level so NPM's own extra locations cannot skip them (`$uri` is already
normalised, so `/api/v2/../docs` is `/docs` and stays limited); the include sends this host only the real
address, which is the one address this host believes from s1. This host applies the same rule again.

## 3. DNS (Cloudflare, zone `ouob.net`)

Add a record: type `CNAME`, name `hakka-v2-test`, target `z.ouob.net`, proxy status **DNS only** (grey
cloud), like `lat.ouob.net`.

Why DNS only: through Cloudflare's proxy s1 would see Cloudflare's addresses instead of the visitor's
(the country rule breaks), and voice media (UDP) cannot pass it.

## 4. The router (192.168.31.1)

Nothing to add: the router already forwards ports 2500-2799 (TCP and UDP) to this host, so the voice media
port is set inside that range (`HAKKAGPT_V2_TEST_UDP_PORT=2541`, free on this host; Morari uses 2520 and
2521). Nothing for 80/443 either: those already go to s1.

Voice over TCP (for networks that block UDP) is not reachable from outside: LiveKit offers it on the entry
port 25400, which is outside the forwarded range and reaches only s1. Moving it would mean moving the
entry port and s1's forward port with it; not done, because UDP works where it was tested.

## 5. Check

1. On the phone with mobile data (not home Wi-Fi): open `https://hakka-v2-test.ouob.net` → the login page.
   Log in (password + TOTP), add a passkey under 登入與裝置 if you like, then one text and one voice
   conversation.
2. The same from the computer.
3. On this host, `deploy/test-site/site.sh logs nginx`: your requests show `"client"` = the phone's
   public address, `"peer":"192.168.31.48"`, `"allowed":"1"`.
4. The agent can then run `public-sweep.py` against the public address and the revocation check, and
   attach the results to #19.

A visitor outside Taiwan gets 403 from s1 (and from this host if anything slips past s1) everywhere except
`/api/v2/` (but not `/api/v2/admin/`) and `/rtc`, which answer only to a valid API key, user token or voice
pass.

## Undo

NPM: disable or delete the proxy host. DNS: delete the record. This
host: remove the seven lines from the env file, then `make v2-site-up` (back to loopback only). The timer:
`systemctl --user disable --now hakkagpt-v2-geoip.timer`.

# Production site `https://hakkagpt.ouob.net` (#43)

The same path for the production copy ([README.md](README.md), "Production site"), with its own port,
UDP port, include file, record and timer. Nothing of the test site's set-up above changes.

```
browser ──HTTPS 443──> s1: nginx proxy manager (Taiwan or home network only, real client address)
                          └──HTTPS──> this host 192.168.31.129:25440 (front nginx: Taiwan rule again, login)
browser ──UDP 2542 (voice media)──> router (forwards 2500-2799) ──> this host 192.168.31.129:2542 (LiveKit)
```

## 1. This host

`.env.prod` (made by `cutover.sh env`) already carries the public settings: `HAKKAGPT_V2_TEST_BIND=0.0.0.0`,
`_ORIGIN=https://hakkagpt.ouob.net`, `_LIVEKIT_PUBLIC_URL=wss://hakkagpt.ouob.net`, `_UDP_PORT=2542`, and the
test site's `_TRUSTED_PROXIES` (s1), `_LAN_CLIENTS` and `_LIVEKIT_NODE_IP`. Fill its Taiwan list once
before s1 points at it (until then only this host gets in; the timer's first run may be up to a day away):

```bash
HAKKAGPT_V2_TEST_ENV_FILE=/home/swy/hakkaGPT/.env.prod deploy/test-site/site.sh geoip-update
```

Then refresh it daily (UTC):

```bash
cat > ~/.config/systemd/user/hakkagpt-prod-geoip.service <<'UNIT'
[Unit]
Description=Refresh the production site's Taiwan network list
[Service]
Type=oneshot
Environment=PATH=/home/swy/.local/bin:/usr/local/bin:/usr/bin:/bin
Environment=HAKKAGPT_V2_TEST_ENV_FILE=/home/swy/hakkaGPT/.env.prod
ExecStart=/home/swy/hakkaGPT/deploy/test-site/site.sh geoip-update
UNIT
cat > ~/.config/systemd/user/hakkagpt-prod-geoip.timer <<'UNIT'
[Unit]
Description=Daily Taiwan network list for the production site
[Timer]
OnCalendar=*-*-* 04:10:00 UTC
RandomizedDelaySec=30min
Persistent=true
[Install]
WantedBy=timers.target
UNIT
systemctl --user daemon-reload && systemctl --user enable --now hakkagpt-prod-geoip.timer
systemctl --user list-timers hakkagpt-prod-geoip.timer    # the next run
```

## 2. s1

Back up NPM's proxy host list first (`GET /nginx/proxy-hosts`). Then one file,
`/home/swy/nginxproxymanager/data/nginx/custom/hakkagpt-location.conf`, with the same body as
`hakka-v2-test-location.conf` above (first comment line naming `hakkagpt.ouob.net`), and one new proxy host
with the fields of the table above except:

| Field | Value |
| --- | --- |
| Domain Names | `hakkagpt.ouob.net` |
| Forward Hostname / IP, Port | `192.168.31.129`, `25440` |
| SSL Certificate | `*.ouob.net` (id 24) |
| Advanced | host 63's block, with `include /data/nginx/custom/hakkagpt-location.conf;` |

Through the API: `POST /api/tokens` (Bitwarden item `npm s1`, through `pd run`), `POST /api/nginx/proxy-hosts`.
Only add; no other host changes. Then on s1 `docker exec nginxproxymanager-npm-1 nginx -t` and the
`grep ... hakka_v2_allow` check above with `hakkagpt.ouob.net`.

## 3. DNS

Cloudflare zone `ouob.net`: `CNAME hakkagpt -> z.ouob.net`, DNS only (same reasons as above). The token
(Bitwarden item `cloudflare apikey limit to 122.117.83.213`, field `CLOUDFLARE_ZONE_API`) works only over
IPv4 from home. List the zone's records first, as a backup.

## 4. Router

Nothing to add: UDP 2542 is inside the forwarded 2500-2799 (2541 is the test site's, 2520-2521 Morari's).

## 5. Check

As in step 5 above, against `https://hakkagpt.ouob.net`; the sweep with the production names:

```bash
SITE_URL=https://hakkagpt.ouob.net UDP_HOST=122.117.83.213 UDP_PORT=2542 PROJECT=hakkagpt-prod \
  uv run --no-project --with httpx python -I deploy/test-site/public-sweep.py
```

## Undo

NPM: disable or delete the proxy host `hakkagpt.ouob.net` (and the include file). DNS: delete the
`hakkagpt` record. The timer: `systemctl --user disable --now hakkagpt-prod-geoip.timer`. The site itself:
README.md, "Production site", Rollback.
