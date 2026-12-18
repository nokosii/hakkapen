"""Every place a visitor without a login can reach (Spec #7 R1-2 table), one request each (#19 acceptance).

Checks each answer's status against the table and that no body or header carries a host path, a host
account name, an internal address or a host command. Also LiveKit's UDP port: a stray datagram and a STUN
binding request without valid ICE credentials get no answer.

    uv run --no-project --with httpx python -I public-sweep.py

Env: SITE_URL (https://localhost:25400), PROJECT (the compose project, searched for as a leak),
UDP_HOST/UDP_PORT (127.0.0.1 / entry port + 1), FORWARDED_FOR
(optional Taiwan address to claim when the site trusts this host as its outer proxy). Exit 1 on any failure.
"""
import getpass
import json
import os
import re
import secrets
import socket
import struct
import sys
from urllib.parse import urlsplit

import httpx

SITE = os.environ.get("SITE_URL", "https://localhost:25400").rstrip("/")
UDP_HOST = os.environ.get("UDP_HOST", "127.0.0.1")
UDP_PORT = int(os.environ.get("UDP_PORT", str((urlsplit(SITE).port or 443) + 1)))
SESSION = "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11"
LEAKS = re.compile(
    rf"/home/|/root/|/app/|/var/lib|/etc/|/usr/|\b{re.escape(getpass.getuser())}\b|{re.escape(os.environ.get('PROJECT', 'hakkagpt-v2-test'))}|"
    r"10\.219\.|172\.(1[6-9]|2\d|3[01])\.|"
    r"192\.168\.|127\.0\.0\.1|localhost:\d{4}\b(?!/)|agent-service|gateway:8040|console:8050|testui:3000|guard:8060|"
    r"livekit:7880|redis://|postgres|Traceback|File \"|uvicorn|starlette|site\.sh|docker |uv run|python -m",
    re.IGNORECASE)
results = []


def check(name: str, response: httpx.Response, statuses: set[int], *, body_has: str | None = None,
          location: str | None = None) -> None:
    body = response.text
    headers = "\n".join(f"{k}: {v}" for k, v in response.headers.items() if k.lower() not in ("date", "etag"))
    leak = LEAKS.search(body) or LEAKS.search(headers.replace(SITE, ""))
    ok = response.status_code in statuses and not leak
    if body_has is not None and body_has not in body:
        ok = False
    if location is not None and not response.headers.get("location", "").startswith(location):
        ok = False
    if re.search(r"nginx/\d|server: (uvicorn|python|node)", headers, re.IGNORECASE):
        ok, leak = False, leak or "server version header"
    results.append(ok)
    print(json.dumps({"ok": ok, "where": name, "status": response.status_code,
                      "location": response.headers.get("location"), "body": body[:110],
                      "leak": leak.group(0) if hasattr(leak, "group") else leak}, ensure_ascii=False))


def main() -> int:
    headers = {"X-Forwarded-For": os.environ["FORWARDED_FOR"]} if os.environ.get("FORWARDED_FOR") else {}
    c = httpx.Client(base_url=SITE, verify=False, headers=headers, follow_redirects=False, timeout=20)
    login = "/guard/login?next="
    page = {303}

    # The test front end: pages and files go to the login page, its data routes 401.
    for path in ("/", "/?user=tester-a&session=" + SESSION, "/_app/version.json", "/_app/immutable/entry/start.js",
                 "/favicon.png", "/robots.txt", "/no-such-page"):
        check(f"testui GET {path}", c.get(path), page, location=login)
    check("testui POST /testui/token", c.post("/testui/token", json={"user_id": "tester-a"}), {401},
          body_has="login_required")
    check("testui GET /testui/token", c.get("/testui/token"), {401}, body_has="login_required")
    check("testui hook from outside", c.post("/testui/guard/ended", json={"device": "0" * 16}), {404})
    check("testui POST / (form)", c.post("/", data={"x": "1"}), {401}, body_has="login_required")

    # The login itself: public, only what logging in needs.
    for path in ("/guard/login", "/guard/static/guard.js", "/guard/static/guard.css", "/guard/api/state"):
        check(f"guard GET {path}", c.get(path), {200})
    check("guard GET /guard/settings", c.get("/guard/settings"), page, location=login)
    check("guard GET /guard/api/me", c.get("/guard/api/me"), {401})
    check("guard GET /guard/static/../app.py", c.get("/guard/static/..%2fapp.py"), {404})
    check("guard GET /guard/api/auth", c.get("/guard/api/auth"), {401})
    check("guard login wrong password", c.post("/guard/api/login", json={"password": "x" * 12},
                                                 headers={"Origin": SITE}), {401, 409, 429})
    check("guard login malformed JSON", c.post("/guard/api/login", content=b"{",
                                                 headers={"Origin": SITE, "Content-Type": "application/json"}),
          {401, 409, 429})
    check("guard login cross-site", c.post("/guard/api/login", json={}, headers={"Origin": "https://evil.example"}),
          {403})

    # The console: page to the login page, its reads 401.
    for path in ("/console", "/console/", "/console/assets/index.js", f"/console/sessions/{SESSION}"):
        check(f"console GET {path}", c.get(path), page, location=login)
    for path in ("/console/api/sessions", f"/console/api/sessions/{SESSION}",
                 f"/console/api/sessions/{SESSION}/messages"):
        check(f"console GET {path}", c.get(path), {401}, body_has="login_required")

    # API docs.
    for path in ("/docs", "/openapi.json", "/docs/oauth2-redirect", "/redoc"):
        check(f"docs GET {path}", c.get(path), page, location=login)

    # The public API without a key or token, and with a wrong one.
    api_calls = [("POST", "/api/v2/auth/tokens"), ("POST", "/api/v2/auth/users/revoke"),
                 ("POST", "/api/v2/assistant/sessions"), ("GET", "/api/v2/assistant/sessions"),
                 ("GET", f"/api/v2/assistant/sessions/{SESSION}/messages"),
                 ("POST", "/api/v2/assistant/text/stream"), ("GET", f"/api/v2/assistant/sessions/{SESSION}/pending"),
                 ("GET", f"/api/v2/assistant/sessions/{SESSION}/requests/{SESSION}/stream"),
                 ("POST", "/api/v2/assistant/text/promote"), ("POST", "/api/v2/assistant/text/cancel"),
                 ("POST", "/api/v2/assistant/voice/pass"), ("POST", "/api/v2/assistant/voice/abandon"),
                 ("GET", "/api/v2/admin/sessions")]
    for method, path in api_calls:
        check(f"api {method} {path}", c.request(method, path, json={}), {401}, body_has='"error"')
        check(f"api {method} {path} (bad key)", c.request(method, path, json={},
                                                            headers={"Authorization": "Bearer hk_not-a-key"}), {401})

    # Health: ok/degraded only.
    health = c.get("/health")
    check("health", health, {200, 503})
    results.append(set(health.json()) == {"status"} and health.json()["status"] in ("ok", "degraded"))

    # LiveKit signalling without a valid pass.
    ws = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
          "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ=="}  # gitleaks:allow (RFC 6455 sample nonce)
    check("rtc without token", c.get("/rtc", headers=ws), {400, 401, 403, 404})
    check("rtc with a junk token", c.get("/rtc?access_token=junk", headers=ws), {400, 401, 403, 404})
    check("rtc validate junk", c.get("/rtc/validate?access_token=junk"), {400, 401, 403, 404})
    check("livekit server API not routed", c.post("/twirp/livekit.RoomService/ListRooms", json={}), {401},
          body_has="login_required")

    # Errors: 404, 405, 422 and an oversized request carry fixed short bodies.
    check("api 404", c.get("/api/v2/no-such"), {401, 404})
    check("api 405", c.get("/api/v2/auth/tokens"), {401, 405})
    check("api 422", c.post("/api/v2/assistant/sessions", content=b"{not json",
                            headers={"Content-Type": "application/json"}), {401, 422})
    check("oversized body", c.post("/api/v2/assistant/text/stream", content=b"x" * (3 * 1024 * 1024)), {413})
    check("oversized header", c.get("/health", headers={"X-Big": "x" * 70000}), {400, 413, 431, 494})

    # LiveKit media (UDP): nothing comes back to a datagram without valid ICE credentials.
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(3)
    stun = struct.pack(">HHI12s", 0x0001, 0, 0x2112A442, secrets.token_bytes(12))  # binding request, no USERNAME
    answers = []
    for probe in (b"hello", secrets.token_bytes(64), stun):
        sock.sendto(probe, (UDP_HOST, UDP_PORT))
        try:
            answers.append(sock.recvfrom(2048)[0][:40].hex())
        except TimeoutError:
            answers.append(None)
    silent = answers == [None, None, None]
    results.append(silent)
    print(json.dumps({"ok": silent, "where": f"livekit udp {UDP_HOST}:{UDP_PORT}", "answers": answers}))

    failed = results.count(False)
    print(json.dumps({"checked": len(results), "failed": failed}))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
