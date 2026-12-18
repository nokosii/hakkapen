# V2 test site (local)

The whole V2 stack on this host as the compose project `hakkagpt-v2-test` (#17): Agent Service, gateway,
voice worker, LiveKit, Redis, the test front end, the read-only console, and a front nginx with one HTTPS
entry, behind the site's login (#19): Taiwan-only addresses, then password + TOTP or a passkey. Local until
the owner approves going public: everything is published on the host's loopback. The public subdomain, the
outer proxy and the router are in [PUBLIC.md](PUBLIC.md).

The production site `https://hakkagpt.ouob.net` is a second copy of the same stack (compose project
`hakkagpt-prod`, its own env file, ports, network, volumes and database), copied from the test site once
(#43): see [Production site](#production-site).

## Reaching it

| What | URL |
| --- | --- |
| Login, devices, logout | `https://localhost:25400/guard/login`, `/guard/settings` (also linked at the bottom of the test front end's side bar) |
| Test front end | `https://localhost:25400/` |
| Read-only console | `https://localhost:25400/console/` |
| API, its docs, health | `https://localhost:25400/api/v2/...`, `/docs`, `/health` |

From another machine, tunnel the one TCP port, keeping its number (the voice pass tells browsers to join
`wss://localhost:25400`):

```bash
ssh -N -L 25400:127.0.0.1:25400 <this host>
# then open https://localhost:25400/ on that machine
```

The certificate is self-signed for `localhost` and `127.0.0.1`: the browser warns once; accept it for
`localhost:25400`. Voice works through the tunnel: LiveKit's UDP port cannot pass an SSH tunnel, so the
browser falls back to ICE over TCP, which LiveKit announces on the same port 25400 (see below). The
microphone needs `https` or `localhost`; both hold.

Every page and data route of the test front end, the console and the API docs needs the login (see
[Login](#login)). Ports stay on `127.0.0.1` until the owner approves the public subdomain ([PUBLIC.md](PUBLIC.md)).

Plain `http://` on 25400 is not served: a connection that does not start with TLS is taken as LiveKit
media. Use `https://`.

## Ports and names

| Host (loopback only) | Container | Purpose |
| --- | --- | --- |
| `127.0.0.1:25400/tcp` | `nginx:25400` | The HTTPS entry. TLS connections go to nginx's HTTPS server (with the PROXY protocol, so it knows the real TCP peer), which refuses non-Taiwan addresses, routes `/guard/` to the login, `/rtc` to LiveKit signalling, `/api/v2/` and `/health` to the gateway, `/docs`, `/openapi.json` (after the login check) to the gateway, `/console` (after the login check) to the console server and the rest (after the login check) to the test front end. Non-TLS connections from an allowed address are LiveKit ICE/TCP media and go to `livekit:25400`; others are closed. |
| `127.0.0.1:25401/udp` | `livekit:25401` | LiveKit media (UDP), the one extra port. `HAKKAGPT_V2_TEST_UDP_PORT` in the env file moves it (the public site uses `2541`, inside the router's forwarded range; see `PUBLIC.md`). |

Not published: Agent Service `8030`, gateway `8040`, console server `8050`, the login (`hakka_guard`) `8060`, test front end `3000`, LiveKit
`7880` (its server API `/twirp` is not routed by nginx), voice worker health `8081`, Redis `6379`. The owned
range is 25400-25439; the rest is free for later use.

| Resource | Name |
| --- | --- |
| Compose project | `hakkagpt-v2-test` (V1 is `hakkagpt`, Morari `morari*`) |
| Containers | `hakkagpt-v2-test-<service>-1` |
| Network | `hakkagpt-v2-test_default`, fixed `10.219.40.0/24` (`HAKKAGPT_V2_TEST_NET`): the front nginx is `.10`, containers get `.128` and up, and `.1` (the docker gateway) is how this host's own connections arrive |
| Volumes | `hakkagpt-v2-test_workspaces` (native runtime directories), `hakkagpt-v2-test_voice-models` (language-ID base models, downloaded on the first start), `hakkagpt-v2-test_guard` (the login's SQLite file: account, devices, passkeys, failure counts; owner-only), `hakkagpt-v2-test_testui-ledger` (which simulated users each login exchanged tokens for, so a restart of the test front end still revokes them at logout) |
| Images | `hakkagpt-v2-test-service`, `hakkagpt-v2-test-voice`, `hakkagpt-v2-test-testui`, plus `nginx:1.28-alpine`, `redis:7-alpine`, LiveKit 1.13.11 by digest |
| Database | `hakkagpt_v2_test` on the host PostgreSQL `postgresql-db-1` (port 2503, TLS only), owned by the role `hakkagpt_v2_test`, which has no other rights |

Every service runs with `TZ=UTC`: AgentScope stores message times as local time without a zone, so UTC
keeps them on the same clock as the database's activity times. The voice worker reads gohakka-infra on
the host as `host.docker.internal` (from `GOHAKKA_ASR_URL`), and the language-ID classifiers from
`~/.local/share/hakkagpt-v2/language-id/classifiers` (mounted read-only).

## Files

| File | What it is |
| --- | --- |
| `compose.yml` | The stack. Values come from the env file through `--env-file`; each service gets only its own. |
| `service.Dockerfile` | Agent Service, gateway, console server, the login (`hakka_guard`) and migrations (one image, `service`'s lock), with the built console page |
| `voice.Dockerfile`, `testui.Dockerfile` | The voice worker; the SvelteKit test front end (adapter-node) |
| `<name>.Dockerfile.dockerignore` | Each image builds from the repository root; its own ignore file admits only what it copies (`console/` and `service/`, `voice/`, `testui/`) |
| `nginx.conf.template`, `nginx-start.sh` | The front nginx; the start script renders the port and the address lists from the environment, then runs nginx. LiveKit's configuration is `LIVEKIT_CONFIG` in `compose.yml` (UDP entry port + 1, ICE/TCP on the entry port, node IP 127.0.0.1 until public) |
| `geoip-update.sh`, `geoip-networks.py` | Refresh the Taiwan network list nginx allows (`site.sh geoip-update`) |
| `site.sh` | `create-db`, `init`, `build`, `up [--no-build]`, `down`, `status`, `logs`, `geoip-update`, the `guard-*` login commands |
| `cutover.sh` | The production site's one-time copy from the test site and its rollback ([Production site](#production-site)) |
| `acceptance.sh` | Playwright on the running site (`testui/e2e/site-acceptance.e2e.ts`), real services; logs in first (login read from the env file unless already set) |
| `public-sweep.py`, `guard-revocation-check.py` | The login's acceptance checks: every place a visitor without a login reaches; revoking a device ends its V2 access ([Login](#login)) |
| `PUBLIC.md` | Going public: DNS, s1's proxy, the router, this site's settings |

The env file is `/home/swy/hakkaGPT/.env.v2-test` (`HAKKAGPT_V2_TEST_ENV_FILE` to change it): mode 600,
ignored through `.git/info/exclude`, never printed. It holds the database URLs, the internal service
token, the LiveKit key and secret, the provider keys (copied from `.env.v2-e2e`), the test front end's
API key and the console's administrator key, the token the login uses to tell the test front end that a
login ended (`HAKKAGPT_GUARD_HOOK_TOKEN`), and the TLS, GeoIP and classifier directories. The TLS
certificate and key are in `~/.local/share/hakkagpt-v2/test-site/tls`, the Taiwan list in `.../geoip`.
Optional non-secret settings there: `HAKKAGPT_V2_TEST_PROJECT`, `_PORT` (entry; UDP is +1), `_NET`, `_BIND`,
`_ORIGIN` (passkeys' address), `_TRUSTED_PROXIES`, `_LAN_CLIENTS`, `_LIVEKIT_NODE_IP`,
`_LIVEKIT_PUBLIC_URL`, `_COMPOSE_EXTRA` (see [PUBLIC.md](PUBLIC.md) and [Disposable copy](#disposable-copy)),
`_DB_NAME` and `_DB_ROLE` (the database and role `create-db` makes and the URLs name; default
`hakkagpt_v2_test`, production `hakkagpt_prod`).

## First deployment

```bash
deploy/test-site/site.sh create-db   # database + role on 2503; refuses to touch existing ones
deploy/test-site/site.sh init        # env file, certificate, build, migrate, two API keys
deploy/test-site/site.sh geoip-update   # the Taiwan list (until then only this host gets in)
make v2-site-up                         # = site.sh up: start, wait until /health is ok
make v2-site-status                     # each component's state
```

Then set up the login ([Login](#login)).

`create-db` first checks that the env file is ignored by Git, writes the database URLs with a generated
password there, then creates the role and the database if they are missing, so a failed run can be
repeated. It refuses a role of that name that it did not create (no URL in the env file). The server
gets only a SCRAM verifier of the password (it logs every statement). `init` is safe to repeat: it fills
only what is missing, and stops without writing anything when a key cannot be issued.

All requests reach the backends from nginx. The stream hop passes each connection's real TCP peer to the
HTTPS server with the PROXY protocol; nginx decides the one client address there (that peer, or the last
`X-Forwarded-For` entry when the peer is a trusted outer proxy) and sends only that address on as
`X-Forwarded-For`. The login believes `X-Forwarded-For` only from nginx's fixed address.

## Start, stop, restart, health

| Do | Command |
| --- | --- |
| Start (also after a code change: rebuilds, migrates) | `make v2-site-up` |
| Build the images only / start without building | `site.sh build` / `site.sh up --no-build` (refuses when an image is missing) |
| Stop (containers removed; database, volumes, keys kept; needs no env file) | `make v2-site-down` |
| Restart one part | `docker compose -p hakkagpt-v2-test restart <service>` (e.g. `voice`) |
| Logs | `deploy/test-site/site.sh logs [service]` (JSON lines, `ts` in UTC) |
| Health | `make v2-site-status` |

`https://localhost:25400/health` is `ok` only when the database, the Agent Service, the revocation watch,
LiveKit and the voice worker all answer; otherwise `degraded`. Publicly it says nothing more; the gateway
logs `health_component_down` with the part (`agent_service`, `livekit`, `voice_worker`, `database`,
`revocation_watch`) and a `reason` (an exception type, `unhealthy` or `stopped`). `site.sh status` shows each container's health check and the Agent Service's own
`/health` (with `translation: failing`) from inside the network.

The voice worker's first start downloads the language-ID base models (1.36 GB) into its volume; its
health check allows 10 minutes for that.

## Login

The site's protection (#19, the `login-guard` skill), outside in:

1. **Taiwan only, in the front nginx, for every path except the public API and voice.** The client
   address is the TCP peer, or, when the peer is the outer proxy (`HAKKAGPT_V2_TEST_TRUSTED_PROXIES`, s1 once
   public), the last address of its `X-Forwarded-For`. Allowed: Taiwan addresses (GeoLite2 Country),
   `HAKKAGPT_V2_TEST_LAN_CLIENTS` (the home network once public), and this host's own connections (the
   docker gateway: local use and SSH tunnels). Others get a fixed 403 page. Without a Taiwan list only
   this host gets in. Open to any address (decision V2-APITW): `/api/v2/` (API keys and user tokens decide;
   an integrator's server may be anywhere; its administrator reads `/api/v2/admin/` stay Taiwan only) and LiveKit, `/rtc` and its ICE/TCP and UDP media (a voice pass
   decides). The test front end, the console, the API docs and `/health` stay Taiwan only.
   `nginx-check.sh` checks these rules on a throwaway nginx.
2. **Password, then TOTP or a passkey; or a passkey alone** (`hakka_guard`, `/guard/`). Before every page
   or data route of the test front end, the console and the API docs nginx asks the guard
   (`auth_request`); without a login, pages go to `/guard/login` and data routes get 401. The public API
   (its own keys and tokens), `/health` and `/rtc` (a voice pass) do not ask.
3. **Lockout:** 5 failures from one client address (wrong password, wrong code, failed passkey, wrong
   setup code; shared) lock it for 15 minutes (429). Only a whole successful login clears the count; it
   survives restarts.
4. **Devices:** a login lasts 30 days, or 7 days without use. `/guard/settings` lists the logged-in
   devices; revoke any of them or log out. A login that ends (logout, revoked, expired, a new TOTP key, a
   new password) is reported to the test front end, which revokes in V2 every simulated user that login
   exchanged tokens for: their tokens answer 401, open streams end within 5 s, voice rooms within 10 s, and
   unused voice passes are refused.
5. **Cookies and headers:** `hakka_guard` is `HttpOnly`, `SameSite=Strict`, `Secure`; every answer carries
   `frame-ancestors 'none'`, `X-Frame-Options`, `nosniff`, `Referrer-Policy: same-origin`, and HSTS on the
   public name (not on `localhost`, where it would force HTTPS on every local port of the browser).

### Setting it up

The password and the TOTP key are in Bitwarden, item `hakkaGPT V2 test site login` (fields `password` and
`totp_secret`), which stays the source of truth. A copy sits in the site's env file as `TESTUI_LOGIN_PASSWORD` and
`TESTUI_LOGIN_TOTP_SECRET`; `acceptance.sh` reads that copy (so update both when the login changes):

```bash
pd run --item 'hakkaGPT V2 test site login' --field password=HAKKAGPT_GUARD_NEW_PASSWORD \
  -- deploy/test-site/site.sh guard-set-password
pd run --item 'hakkaGPT V2 test site login' --field totp_secret=HAKKAGPT_GUARD_NEW_TOTP \
  -- deploy/test-site/site.sh guard-set-totp
```

Add the same key to an authenticator app if you want codes on your phone (Bitwarden shows the key), or
set up your own instead: with a password but no second step yet, `site.sh guard-enroll-code` prints a
one-time setup code (10 minutes); open `/guard/login`, enter the password and that code under 首次設定 and
add a TOTP app (QR code) or a passkey. Once any second step exists the setup form is gone; add passkeys
and change the TOTP key from `/guard/settings` while logged in.

Passkeys work on one address only, `HAKKAGPT_V2_TEST_ORIGIN` (default `https://localhost:25400`; the public
address once public). On any other address the login offers TOTP only.

### Host commands

| Do | Command |
| --- | --- |
| New password (every device logs in again) | `site.sh guard-set-password` (from `$HAKKAGPT_GUARD_NEW_PASSWORD` or stdin) |
| New TOTP key (every device logs in again) | `site.sh guard-set-totp` (from `$HAKKAGPT_GUARD_NEW_TOTP` or stdin) |
| Lost phone | `site.sh guard-revoke all`, `site.sh guard-clear-totp` or a new key, `site.sh guard-status` then `site.sh guard-delete-passkey <id>` for its passkey |
| What is set up, devices, passkeys (no secrets) | `site.sh guard-status` |
| End one device or all | `site.sh guard-revoke <device>` / `all` |
| Locked yourself out | `site.sh guard-unlock <client address>` / `all` |
| First second step | `site.sh guard-enroll-code` |
| Refresh the Taiwan list | `site.sh geoip-update` (daily is plenty; see [PUBLIC.md](PUBLIC.md) for the timer) |

### Logs

`site.sh logs guard`: one JSON line per login event (`login_password`, `login_totp`, `login_passkey`,
`login_passwordless`, `totp_enroll`, `passkey_enroll`, `passkey_delete`, `device_revoke`, `logout`,
`setup_check`, `webauthn_client_error`, and `login_locked` as a warning) with `result`, `reason` on failure,
`client_ip`, `device_id` and `user_agent`; never a password, code, cookie or WebAuthn content.
`login_end_delivered` / `login_end_undelivered` show the hand-over to the test front end (checked every 2
seconds), whose `login_revoked` line (`site.sh logs testui`) counts the V2 users revoked. `site.sh logs
nginx`: one JSON line per request with the decided `client`, the TCP `peer`, `allowed` and `device`.

### Checks

```bash
# every place a visitor without a login reaches; bodies and headers carry no host details
SITE_URL=https://localhost:25400 uv run --no-project --with httpx python -I deploy/test-site/public-sweep.py
# revoking a device ends its V2 access (stream <= 5 s, room <= 10 s, token 401, unused pass refused)
#   needs GUARD_PASSWORD, GUARD_TOTP_SECRET, LIVEKIT_DIRECT_URL, LIVEKIT_API_KEY/SECRET (see the file)
uv run --no-project --with httpx --with livekit --with livekit-api python -I deploy/test-site/guard-revocation-check.py
# the front nginx's Taiwan and login rules against a stub backend (no site needed)
deploy/test-site/nginx-check.sh
# the login screens in Chromium (resets the login: use a disposable copy)
cd testui && bunx playwright test --config e2e/guard.config.ts    # env: see e2e/guard.config.ts
```

## Disposable copy

A second copy of the site runs beside it with its own env file (any git-ignored path, mode 600) that sets
`HAKKAGPT_V2_TEST_PROJECT` (e.g. `v2_i19-site`), `HAKKAGPT_V2_TEST_PORT` (e.g. `25500`; UDP is +1 unless `HAKKAGPT_V2_TEST_UDP_PORT` is set),
`HAKKAGPT_V2_TEST_NET` (e.g. `10.219.41`), `HAKKAGPT_V2_TEST_ORIGIN`, `HAKKAGPT_V2_TEST_LIVEKIT_PUBLIC_URL`,
its own `HAKKAGPT_V2_TEST_GEOIP_DIR`, and `HAKKAGPT_V2_TEST_COMPOSE_EXTRA` naming a compose file with a
throwaway PostgreSQL (with `PGSSLMODE: disable` for `migrate`, `agent-service`, `gateway`). Run every
command through `site.sh` with `HAKKAGPT_V2_TEST_ENV_FILE` pointing at it; plain `docker compose` misses the
UDP port `site.sh` derives unless the file also sets `HAKKAGPT_V2_TEST_UDP_PORT`.

## Rollback and removal

The site shares nothing with V1 or Morari, so rolling back is stopping it: `make v2-site-down`. To go back
to an earlier version, check it out and `make v2-site-up` again. A migration that must be undone:
`docker compose -p hakkagpt-v2-test --env-file /home/swy/hakkaGPT/.env.v2-test -f deploy/test-site/compose.yml run --rm migrate alembic downgrade <revision>`.

Removing it completely (only when asked; the database holds the test conversations):

```bash
docker compose -p hakkagpt-v2-test -f deploy/test-site/compose.yml --env-file /home/swy/hakkaGPT/.env.v2-test down -v   # also the login's volume
docker exec postgresql-db-1 psql -U postgres -c 'DROP DATABASE hakkagpt_v2_test' -c 'DROP ROLE hakkagpt_v2_test'
shred -u /home/swy/hakkaGPT/.env.v2-test
```

## Production site

`https://hakkagpt.ouob.net`, the same stack as the test site run from the same directory with another env
file. Copied from the test site once, on 2026-12-08 (#43); since then the two keep separate data.

| | Test site | Production site |
| --- | --- | --- |
| Env file | `/home/swy/hakkaGPT/.env.v2-test` | `/home/swy/hakkaGPT/.env.prod` (mode 600, ignored through `.git/info/exclude`) |
| Compose project, containers | `hakkagpt-v2-test` | `hakkagpt-prod`, `hakkagpt-prod-<service>-1` |
| HTTPS entry / voice media | `25400/tcp` / `2541/udp` | `25440/tcp` / `2542/udp` (inside the router's 2500-2799); owned range 25440-25449 |
| Network | `10.219.40.0/24` | `10.219.44.0/24` (`HAKKAGPT_V2_TEST_NET=10.219.44`) |
| Volumes | `hakkagpt-v2-test_<name>` | `hakkagpt-prod_guard`, `_workspaces`, `_testui-ledger`, `_voice-models` |
| Images | `hakkagpt-v2-test-{service,voice,testui}` | `hakkagpt-prod-{service,voice,testui}` |
| Database / role | `hakkagpt_v2_test` | `hakkagpt_prod` (own password), same server `postgresql-db-1` |
| Taiwan list, timer | `~/.local/share/hakkagpt-v2/test-site/geoip`, `hakkagpt-v2-geoip.timer` | `~/.local/share/hakkagpt-v2/prod/geoip`, `hakkagpt-prod-geoip.timer` |
| Public address | `https://hakka-v2-test.ouob.net` (s1 host 63) | `https://hakkagpt.ouob.net` (s1, `hakkagpt-location.conf`) |

`.env.prod` holds the production names above (`HAKKAGPT_V2_TEST_PROJECT`, `_PORT`, `_UDP_PORT`, `_NET`,
`_BIND=0.0.0.0`, `_ORIGIN`, `_LIVEKIT_PUBLIC_URL`, `_GEOIP_DIR`, `_DB_NAME`, `_DB_ROLE`), its own three
database URLs, and otherwise the test site's values (internal token, LiveKit key, provider keys, the two API
keys, the login hook token, trusted proxy, home network, public IP, TLS and classifier directories, the
acceptance login). The variable names keep the `HAKKAGPT_V2_TEST_` prefix: renaming them is out of scope.
The login (password, TOTP key) and the API keys were copied with the data, so they are the test site's at
the moment of the copy; change them on one site and the other keeps its own.

Every production command is a `site.sh` command with the env file named:

```bash
export HAKKAGPT_V2_TEST_ENV_FILE=/home/swy/hakkaGPT/.env.prod
deploy/test-site/site.sh up            # start (builds hakkagpt-prod-* from this checkout); up --no-build to skip
deploy/test-site/site.sh down          # stop (database, volumes, keys kept)
deploy/test-site/site.sh status        # health; logs [service]; guard-status; guard-revoke ...
deploy/test-site/site.sh geoip-update  # its own Taiwan list (the timer does it daily)
```

`make v2-site-*` and `acceptance.sh` act on the test site unless `HAKKAGPT_V2_TEST_ENV_FILE` is exported.

### How it was made (the cutover)

`cutover.sh` holds each step; run from the main checkout. Counts, manifests and logs go to `EVIDENCE_DIR`
(default `~/.local/share/hakkagpt-v2/prod/cutover-evidence`, outside the checkout). `TEST_ENV` and
`PROD_ENV` name the source and destination env files; a destination file that already names its own
project, ports, network and database keeps them, and `DB_CONTAINER` names the PostgreSQL container holding
both databases, so the same steps can be rehearsed between two [disposable copies](#disposable-copy). Before
the outage:

```bash
deploy/test-site/cutover.sh env               # .env.prod: production names, shared values copied once
HAKKAGPT_V2_TEST_ENV_FILE=.env.prod deploy/test-site/site.sh create-db   # role + database hakkagpt_prod
deploy/test-site/cutover.sh check             # compose config: database/role hakkagpt_prod x3, console's gateway
deploy/test-site/cutover.sh tag-rollback      # the images the test site runs now -> :rollback-pre43
deploy/test-site/site.sh build                # both sites' images from the same commit
HAKKAGPT_V2_TEST_ENV_FILE=.env.prod deploy/test-site/site.sh build
HAKKAGPT_V2_TEST_ENV_FILE=.env.prod deploy/test-site/site.sh geoip-update   # its own Taiwan list
```

The outage (the test site is down from step 1 to step 4):

```bash
deploy/test-site/cutover.sh mint-probe        # 0. right before: a user token of a test login (15 minutes)
deploy/test-site/site.sh down                 # 1. test site stopped
deploy/test-site/cutover.sh copy-db           # 2. hakkagpt_v2_test -> hakkagpt_prod, row counts compared
deploy/test-site/cutover.sh copy-volumes      # 3. volumes copied, file lists + SHA-256 compared, integrity_check
deploy/test-site/site.sh up --no-build        # 4. test site on the new images: /health ok ends the outage
HAKKAGPT_V2_TEST_ENV_FILE=.env.prod deploy/test-site/site.sh up --no-build   # 5. production site
```

Then, before publishing: on production `site.sh guard-revoke all` and `guard-delete-passkey <id>` for
each copied passkey; `guard-status` shows no device and no passkey; `cutover.sh pending-ends 120` (the
logout notices reach production's test front end, which revokes the copied logins' V2 users there);
`cutover.sh probe` (the minted token is dead in production's database and refused there, alive in the
test site's database, and accepted by the test site while unexpired). Only then s1, DNS and the timer
([PUBLIC.md](PUBLIC.md), "Production site").

### Rollback

If any step of the cutover fails: `deploy/test-site/cutover.sh rollback`. It stops both sites, points the
test site's `:latest` images back at `:rollback-pre43` and starts the test site without building. The copy
only reads the test database and volumes, so the test site comes back on its own data (plus whatever its
users wrote after step 4). The old images start only while the test database has no migration newer than
theirs: none was added for #43 (`v2_0005_hakka_voice` both before and after); check
`hakkagpt_v2_alembic_version` before rolling back after a release that adds one. The production site stays
stopped and is not published; its database and volumes stay for a look (remove them as below).

Later, to take the production site back: on s1 disable the proxy host `hakkagpt.ouob.net`, delete the DNS
record, `systemctl --user disable --now hakkagpt-prod-geoip.timer`, then `site.sh down` with the production
env file. Removing it completely (only when asked; its database holds production conversations):

```bash
docker compose -p hakkagpt-prod -f deploy/test-site/compose.yml --env-file /home/swy/hakkaGPT/.env.prod down -v
docker exec postgresql-db-1 psql -U postgres -c 'DROP DATABASE hakkagpt_prod' -c 'DROP ROLE hakkagpt_prod'
shred -u /home/swy/hakkaGPT/.env.prod
```

## Acceptance

```bash
make v2-site-acceptance   # spends real quota; login from TESTUI_LOGIN_PASSWORD / TESTUI_LOGIN_TOTP_SECRET in the env file
# or inject them from Bitwarden instead (already-set variables win over the env file):
pd run --item 'hakkaGPT V2 test site login' --field password=TESTUI_LOGIN_PASSWORD \
  --field totp_secret=TESTUI_LOGIN_TOTP_SECRET -- make v2-site-acceptance
```

It logs in once with password + TOTP (`e2e/site-login.setup.ts`), then runs logged in.

Through the HTTPS entry in Chromium (fake microphone): a text turn in 華語 and one in 客語, a voice turn in
華語 and one in 客語, the stored message times checked against the session's activity time (UTC), no plain
`http`/`ws` request, no console error, then the console showing this conversation with its
`hakka_translate` call. Screenshots go to `testui/test-results/shots/site-acceptance/`.
