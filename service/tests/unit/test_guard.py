"""The test site's login guard (#19), through its HTTP interface, with a fake clock and a software passkey."""
import json
import logging

import httpx
import pytest
from fastapi.testclient import TestClient

from hakka_guard.app import create_guard_app
from hakka_guard.client_ip import client_ip, ip_list, via_https
from hakka_guard.crypto import code_at, hash_password, matching_step, token_hash
from hakka_guard.settings import GuardSettings
from hakka_guard.store import Store
from tests.guard_authenticator import SoftAuthenticator

ORIGIN = "https://guard.test"
PROXY = "10.0.0.10"
PASSWORD = "correct horse battery staple"  # gitleaks:allow (fake test value)
SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"  # gitleaks:allow (fake test value)
HOOK_TOKEN = "hook-token-for-tests"  # gitleaks:allow (fake test value)
DAY = 24 * 3600


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


class Hook:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.headers.get("authorization", ""), json.loads(request.content)))
        return httpx.Response(self.status, json={"revoked": 2})


class Site:
    """One guard on a temporary database, reached as the front nginx would reach it."""

    def __init__(self, tmp_path, clock=None, hook=None, peer=PROXY, ip="203.0.113.7", **overrides):
        self.settings = GuardSettings(database=tmp_path / "guard.db", origin=ORIGIN, allowed_peers=f"{PROXY}, 127.0.0.1",
                                      trusted_proxies=PROXY, testui_hook_url="http://testui/hook",
                                      testui_hook_token=HOOK_TOKEN, **overrides)
        self.clock = clock or Clock()
        self.hook = hook or Hook()
        self.app = create_guard_app(self.settings, now=self.clock, hook_transport=httpx.MockTransport(self.hook))
        self.client = TestClient(self.app, base_url=ORIGIN, client=(peer, 40000))
        self.ip = ip

    def __enter__(self):
        self.client.__enter__()
        return self

    def __exit__(self, *exc):
        self.client.__exit__(*exc)

    @property
    def store(self) -> Store:
        return self.app.state.store

    def headers(self, ip=None, **extra):
        return {"X-Forwarded-For": ip or self.ip, "X-Forwarded-Proto": "https", "Origin": ORIGIN, **extra}

    def post(self, path, body=None, ip=None, **headers):
        return self.client.post(path, json=body or {}, headers=self.headers(ip, **headers))

    def get(self, path, ip=None, **headers):
        return self.client.get(path, headers=self.headers(ip, **headers), follow_redirects=False)

    def code(self, offset=0):
        return code_at(SECRET, int(self.clock() // 30) + offset)

    def seed(self, totp=True):
        self.store.set_password_hash(hash_password(PASSWORD))
        if totp:
            self.store.set_totp(SECRET)

    def login(self, ip=None):
        assert self.post("/guard/api/login", {"password": PASSWORD}, ip=ip).status_code == 200
        response = self.post("/guard/api/login/totp", {"code": self.code()}, ip=ip)
        assert response.status_code == 200, response.text
        self.clock.t += 31  # the next login needs a new code
        return response


@pytest.fixture
def site(tmp_path):
    with Site(tmp_path) as s:
        s.seed()
        yield s


def cookie_header(response, name):
    return next(v for k, v in response.headers.multi_items() if k == "set-cookie" and v.startswith(name + "="))


# --- layer 2: peers, real address, HTTPS -------------------------------------------------------------
def test_client_ip_rules():
    trusted = ip_list("10.0.0.10, 192.168.31.48")
    assert client_ip("10.0.0.10", "1.2.3.4, 5.6.7.8", trusted) == "5.6.7.8"
    assert client_ip("10.0.0.10", "1.2.3.4, 192.168.31.48", trusted) == "1.2.3.4"
    assert client_ip("10.0.0.10", "1.2.3.4, junk", trusted) == "10.0.0.10"
    assert client_ip("9.9.9.9", "1.2.3.4", trusted) == "9.9.9.9"
    assert via_https("10.0.0.10", "https", trusted) and not via_https("9.9.9.9", "https", trusted)
    assert ip_list("127.0.0.1")("::ffff:127.0.0.1")
    with pytest.raises(ValueError):
        ip_list("10.0.0.0/33")


def test_an_unlisted_peer_gets_403_on_every_path(tmp_path):
    with Site(tmp_path, peer="10.9.9.9") as s:
        for path in ("/guard/login", "/guard/static/guard.js", "/nope", "/guard/api/auth"):
            response = s.get(path)
            assert response.status_code == 403 and response.json() == {"error": "forbidden", "message": "Not allowed."}
            assert response.headers["x-frame-options"] == "DENY"


def test_malformed_peer_list_stops_the_start(tmp_path):
    with pytest.raises(ValueError):
        GuardSettings(database=tmp_path / "g.db", allowed_peers="10.0.0.300")


def test_forwarded_for_from_an_untrusted_peer_is_ignored(tmp_path, caplog):
    with Site(tmp_path, peer="127.0.0.1") as s:
        s.seed()
        caplog.set_level(logging.INFO, logger="hakka_guard")
        s.post("/guard/api/login", {"password": "wrong"}, ip="8.8.8.8", Origin="http://guard.test")  # gitleaks:allow
        line = next(r for r in caplog.records if r.getMessage() == "login_password")
        assert line.client_ip == "127.0.0.1"


# --- two steps ---------------------------------------------------------------------------------------
def test_password_alone_gives_no_login_cookie_the_second_step_does(site):
    first = site.post("/guard/api/login", {"password": PASSWORD})
    assert first.status_code == 200 and first.json()["secondStep"] == ["totp"]
    step = cookie_header(first, "hakka_guard_step")
    assert "Path=/guard/api/login" in step and "HttpOnly" in step and "Secure" in step and "SameSite=strict" in step
    assert "hakka_guard=" not in first.headers.get("set-cookie", "").replace("hakka_guard_step=", "")
    assert site.get("/guard/api/auth").status_code == 401
    second = site.post("/guard/api/login/totp", {"code": site.code()})
    assert second.status_code == 200
    login = cookie_header(second, "hakka_guard")
    for part in ("HttpOnly", "SameSite=strict", "Secure", "Path=/", f"Max-Age={30 * DAY}"):
        assert part in login
    auth = site.get("/guard/api/auth")
    assert auth.status_code == 204 and len(auth.headers["x-guard-device"]) == 16


def test_without_any_second_step_login_is_refused_without_judging_the_password(tmp_path):
    with Site(tmp_path) as s:
        s.seed(totp=False)
        right = s.post("/guard/api/login", {"password": PASSWORD})
        wrong = s.post("/guard/api/login", {"password": "nope"})
        assert right.status_code == wrong.status_code == 409
        assert right.json() == wrong.json() == {"error": "no_second_step", "message": "Login is not set up yet."}


def test_second_step_expires_after_five_minutes_without_counting(site):
    site.post("/guard/api/login", {"password": PASSWORD})
    site.clock.t += 301
    for _ in range(6):
        response = site.post("/guard/api/login/totp", {"code": site.code()})
        assert response.json()["error"] == "second_step_expired"
    assert site.post("/guard/api/login", {"password": PASSWORD}).status_code == 200  # never locked


def test_totp_rfc6238_vector_and_window():
    rfc = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # "12345678901234567890"
    assert code_at(rfc, 59 // 30) == "287082"
    assert code_at(rfc, 1111111109 // 30) == "081804"
    now = 1111111109
    assert matching_step(rfc, code_at(rfc, now // 30 - 1), now) == now // 30 - 1
    assert matching_step(rfc, code_at(rfc, now // 30 + 1), now) == now // 30 + 1
    assert matching_step(rfc, code_at(rfc, now // 30 + 2), now) is None
    assert matching_step(rfc, "28708", now) is None


def test_a_code_logs_in_only_once(site):
    code = site.code()
    site.post("/guard/api/login", {"password": PASSWORD})
    assert site.post("/guard/api/login/totp", {"code": code}).status_code == 200
    site.post("/guard/api/login", {"password": PASSWORD})
    again = site.post("/guard/api/login/totp", {"code": code})
    assert again.status_code == 401 and again.json()["error"] == "wrong_code"
    older = code_at(SECRET, int(site.clock() // 30) - 1)
    assert site.post("/guard/api/login/totp", {"code": older}).json()["error"] == "wrong_code"


def test_wrong_totp_is_refused(site):
    site.post("/guard/api/login", {"password": PASSWORD})
    wrong = "000000" if site.code() != "000000" else "111111"
    response = site.post("/guard/api/login/totp", {"code": wrong})
    assert response.status_code == 401 and response.json() == {"error": "wrong_code",
                                                                "message": "The code is wrong or was already used."}
    assert "hakka_guard=" not in response.headers.get("set-cookie", "")


# --- lockout -----------------------------------------------------------------------------------------
def test_five_wrong_passwords_lock_with_retry_after(site):
    for _ in range(4):
        assert site.post("/guard/api/login", {"password": "nope"}).status_code == 401
    fifth = site.post("/guard/api/login", {"password": "nope"})
    assert fifth.status_code == 429 and int(fifth.headers["retry-after"]) == 900
    assert site.post("/guard/api/login", {"password": PASSWORD}).status_code == 429
    site.clock.t += 901
    assert site.post("/guard/api/login", {"password": PASSWORD}).status_code == 200


def test_right_password_then_wrong_code_still_locks(site):
    statuses = []
    for _ in range(5):
        assert site.post("/guard/api/login", {"password": PASSWORD}).status_code == 200
        statuses.append(site.post("/guard/api/login/totp", {"code": "000000"}).status_code)
    assert statuses[-1] == 429 and site.post("/guard/api/login", {"password": PASSWORD}).status_code == 429


def test_only_a_whole_login_clears_the_count(site):
    for _ in range(4):
        site.post("/guard/api/login", {"password": "nope"})
    site.login()
    for _ in range(4):
        assert site.post("/guard/api/login", {"password": "nope"}).status_code == 401


def test_lock_survives_a_restart_and_counts_per_real_address(tmp_path):
    clock = Clock()
    with Site(tmp_path, clock=clock) as s:
        s.seed()
        for _ in range(5):
            s.post("/guard/api/login", {"password": "nope"}, ip="198.51.100.1")
    with Site(tmp_path, clock=clock) as again:
        assert again.post("/guard/api/login", {"password": PASSWORD}, ip="198.51.100.1").status_code == 429
        assert again.post("/guard/api/login", {"password": PASSWORD}, ip="198.51.100.2").status_code == 200


def test_attempts_in_flight_count(site):
    limit_ip = "198.51.100.9"
    from hakka_guard.limit import LoginLimit
    limit = LoginLimit(site.store, 5, 900, now=site.clock)
    admitted = [limit.admit(limit_ip) for _ in range(8)]
    assert admitted[:5] == [0] * 5 and all(wait > 0 for wait in admitted[5:])


# --- sessions ----------------------------------------------------------------------------------------
def test_absolute_and_idle_lifetimes(tmp_path):
    with Site(tmp_path) as s:
        s.seed()
        s.login()
        for _ in range(4):
            s.clock.t += 6 * DAY
            assert s.get("/guard/api/auth").status_code == 204
        s.clock.t += 6 * DAY - 60  # 30 days after login, less a minute
        assert s.get("/guard/api/auth").status_code == 204
        s.clock.t += 61
        assert s.get("/guard/api/auth").status_code == 401
    with Site(tmp_path / "idle") as s:
        s.seed()
        s.login()
        s.clock.t += 7 * DAY + 1
        assert s.get("/guard/api/auth").status_code == 401


def test_revoked_device_gets_401_next_and_its_users_are_revoked(tmp_path):
    with Site(tmp_path) as phone:
        phone.seed()
        phone.login()
        device = phone.get("/guard/api/auth").headers["x-guard-device"]
        laptop = TestClient(phone.app, base_url=ORIGIN, client=(PROXY, 40001))
        laptop.post("/guard/api/login", json={"password": PASSWORD}, headers=phone.headers())
        assert laptop.post("/guard/api/login/totp", json={"code": phone.code()}, headers=phone.headers()).status_code == 200
        revoked = laptop.post(f"/guard/api/devices/{device}/revoke", json={}, headers=phone.headers())
        assert revoked.status_code == 200
        assert phone.get("/guard/api/auth").status_code == 401
        assert laptop.get("/guard/api/auth", headers=phone.headers()).status_code == 204
        assert phone.hook.calls == [(f"Bearer {HOOK_TOKEN}", {"device": device})]
        assert phone.store.pending_ends() == []


def test_logout_clears_the_cookie_with_the_same_attributes(site):
    site.login()
    device = site.get("/guard/api/auth").headers["x-guard-device"]
    out = site.post("/guard/api/logout")
    assert out.status_code == 200
    cleared = cookie_header(out, "hakka_guard")
    assert "Max-Age=0" in cleared and "Secure" in cleared and "HttpOnly" in cleared and "Path=/" in cleared
    assert site.get("/guard/api/auth").status_code == 401
    assert site.get("/guard/settings").status_code == 303
    assert site.hook.calls[-1][1] == {"device": device}


def test_an_undelivered_end_is_kept_until_the_front_end_answers(tmp_path):
    hook = Hook()
    hook.status = 503
    with Site(tmp_path, hook=hook) as s:
        s.seed()
        s.login()
        device = s.get("/guard/api/auth").headers["x-guard-device"]
        s.post("/guard/api/logout")
        assert s.store.pending_ends() == [device]
        assert s.app.state.memory.retries[device][1] == 2.0  # retried after 2 s, then 4, 8 ... 60
        hook.status = 200
        s.app.state.memory.retries.clear()  # its wait is over
        s.login()
        s.post("/guard/api/logout")
        assert s.store.pending_ends() == []
        assert [body["device"] for _, body in hook.calls].count(device) == 2


def test_changing_the_totp_key_ends_the_other_devices_and_kills_old_codes(tmp_path):
    with Site(tmp_path) as s:
        s.seed()
        s.login()
        other = TestClient(s.app, base_url=ORIGIN, client=(PROXY, 40001))
        other.post("/guard/api/login", json={"password": PASSWORD}, headers=s.headers())
        other.post("/guard/api/login/totp", json={"code": s.code()}, headers=s.headers())
        assert other.get("/guard/api/auth", headers=s.headers()).status_code == 204
        s.clock.t += 31
        started = s.post("/guard/api/totp/start", {"password": PASSWORD, "code": s.code()})
        assert started.status_code == 200 and started.json()["qr"].startswith("data:image/svg+xml")
        new = started.json()["secret"]
        confirm_code = code_at(new, int(s.clock() // 30))
        done = s.post("/guard/api/totp/confirm", {"code": confirm_code})
        assert done.status_code == 200 and done.json()["otherDevicesEnded"] == 1
        assert other.get("/guard/api/auth", headers=s.headers()).status_code == 401
        assert s.get("/guard/api/auth").status_code == 204
        s.post("/guard/api/login", {"password": PASSWORD})
        assert s.post("/guard/api/login/totp", {"code": confirm_code}).json()["error"] == "wrong_code"
        s.clock.t += 31
        assert s.post("/guard/api/login/totp", {"code": code_at(SECRET, int(s.clock() // 30))}).status_code == 401


# --- cross-site, headers, public responses ------------------------------------------------------------
def test_cross_site_writes_are_refused(site):
    evil = site.post("/guard/api/login", {"password": PASSWORD}, Origin="https://evil.example")
    assert evil.status_code == 403 and evil.json()["error"] == "cross_site"
    form = site.client.post("/guard/api/login", data={"password": PASSWORD}, headers=site.headers())
    assert form.status_code == 403
    headers = {k: v for k, v in site.headers().items() if k != "Origin"}
    no_origin = site.client.post("/guard/api/login", json={"password": PASSWORD},
                                 headers={**headers, "Sec-Fetch-Site": "cross-site"})
    assert no_origin.status_code == 403


@pytest.mark.parametrize("path", ["/guard/login", "/guard/static/guard.css", "/guard/nope", "/guard/settings",
                                  "/guard/api/state"])
def test_every_response_has_the_security_headers(site, path):
    response = site.get(path)
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "same-origin"
    assert response.headers["strict-transport-security"] == "max-age=31536000"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]


def test_public_responses_carry_no_host_details(site):
    for path in ("/guard/login", "/guard/static/guard.js", "/guard/static/guard.css", "/guard/api/state",
                 "/guard/nope", "/guard/static/../app.py"):
        body = site.get(path).text
        for leak in ("/home/", "/app/", "/var/lib", "swy", "127.0.0.1", "10.0.0.10", "Traceback", "docker"):
            assert leak not in body, (path, leak)
    assert site.post("/guard/api/login", {"password": 1}).json()["error"] == "wrong_password"
    bad = site.client.post("/guard/api/login", content=b"{", headers={**site.headers(), "Content-Type": "application/json"})
    assert bad.status_code == 401 and set(bad.json()) == {"error", "message"}


# --- passkeys ----------------------------------------------------------------------------------------
def enrol_with_host_code(s, authenticator):
    code = "abc123-def456-789abc"
    s.store.set_enroll_code(token_hash(code), s.clock() + 600)
    body = {"password": PASSWORD, "setupCode": code}
    options = s.post("/guard/api/setup/passkey/options", body)
    assert options.status_code == 200, options.text
    done = s.post("/guard/api/setup/passkey", {**body, "credential": authenticator.register(options.json())})
    assert done.status_code == 200, done.text
    return code


def test_first_setup_with_host_code_then_passkey_alone_and_as_second_step(tmp_path):
    with Site(tmp_path) as s:
        s.seed(totp=False)
        assert s.get("/guard/api/state").json()["setupOpen"] is True
        key = SoftAuthenticator(ORIGIN, "guard.test")
        code = enrol_with_host_code(s, key)
        assert s.get("/guard/api/state").json()["setupOpen"] is False
        # used once: the code no longer opens anything
        assert s.post("/guard/api/setup/check", {"password": PASSWORD, "setupCode": code}).status_code == 409
        assert "hakka_guard=" not in s.client.cookies.keys()
        options = s.post("/guard/api/passwordless/options").json()
        assert options["userVerification"] == "required"
        assert s.post("/guard/api/passwordless", {"credential": key.sign(options)}).status_code == 200
        assert s.get("/guard/api/auth").status_code == 204
        s.post("/guard/api/logout")
        s.post("/guard/api/login", {"password": PASSWORD})
        second = s.post("/guard/api/login/passkey/options").json()
        assert second["userVerification"] == "preferred"
        assert s.post("/guard/api/login/passkey", {"credential": key.sign(second)}).status_code == 200


def test_passkey_answers_that_must_fail(tmp_path):
    with Site(tmp_path) as s:
        s.seed()
        key = SoftAuthenticator(ORIGIN, "guard.test")
        s.login()
        options = s.post("/guard/api/passkeys/options").json()
        assert s.post("/guard/api/passkeys", {"enrollToken": options["enrollToken"],
                                              "credential": key.register(options["options"])}).status_code == 200
        s.post("/guard/api/logout")

        def ask():
            return s.post("/guard/api/passwordless/options").json()

        # replay of a used answer
        first = ask()
        answer = key.sign(first)
        assert s.post("/guard/api/passwordless", {"credential": answer}).status_code == 200
        s.post("/guard/api/logout")
        assert s.post("/guard/api/passwordless", {"credential": answer}).json()["error"] == "passkey_failed"
        # an answer to a challenge never issued
        ask()
        assert s.post("/guard/api/passwordless", {"credential": key.sign({}, challenge="AAAA")}).status_code == 401
        # an expired challenge
        stale = ask()
        s.clock.t += 301
        assert s.post("/guard/api/passwordless", {"credential": key.sign(stale)}).status_code == 401
        # the wrong origin
        assert s.post("/guard/api/passwordless",
                      {"credential": key.sign(ask(), origin="https://evil.example")}).status_code == 401
        # a whole login clears the four failures above
        assert s.post("/guard/api/passwordless", {"credential": key.sign(ask())}).status_code == 200
        s.post("/guard/api/logout")
        # an unknown passkey
        stranger = SoftAuthenticator(ORIGIN, "guard.test")
        assert s.post("/guard/api/passwordless", {"credential": stranger.sign(ask())}).status_code == 401
        # no user verification: refused alone, accepted as the second step
        key.uv = False
        assert s.post("/guard/api/passwordless", {"credential": key.sign(ask())}).status_code == 401
        s.post("/guard/api/login", {"password": PASSWORD})
        second = s.post("/guard/api/login/passkey/options").json()
        assert s.post("/guard/api/login/passkey", {"credential": key.sign(second)}).status_code == 200


def test_enrol_token_belongs_to_its_session_and_deleting_a_passkey_stops_it(tmp_path):
    with Site(tmp_path) as s:
        s.seed()
        s.login()
        options = s.post("/guard/api/passkeys/options").json()
        other = TestClient(s.app, base_url=ORIGIN, client=(PROXY, 40001))
        other.post("/guard/api/login", json={"password": PASSWORD}, headers=s.headers())
        other.post("/guard/api/login/totp", json={"code": s.code()}, headers=s.headers())
        key = SoftAuthenticator(ORIGIN, "guard.test")
        stolen = other.post("/guard/api/passkeys", json={"enrollToken": options["enrollToken"],
                                                         "credential": key.register(options["options"])},
                            headers=s.headers())
        assert stolen.status_code == 410
        options = s.post("/guard/api/passkeys/options").json()
        assert s.post("/guard/api/passkeys", {"enrollToken": options["enrollToken"],
                                              "credential": key.register(options["options"])}).status_code == 200
        listed = s.get("/guard/api/me").json()["passkeys"]
        assert len(listed) == 1 and set(listed[0]) == {"id", "userAgent", "createdAt", "lastUsedAt"}
        assert s.post(f"/guard/api/passkeys/{listed[0]['id']}/delete").status_code == 200
        s.post("/guard/api/logout")
        options = s.post("/guard/api/passwordless/options").json()
        assert s.post("/guard/api/passwordless", {"credential": key.sign(options)}).status_code == 401


def test_passkeys_are_unavailable_on_any_other_address(tmp_path):
    with Site(tmp_path) as s:
        s.seed()
        other = TestClient(s.app, base_url="https://localhost:25400", client=(PROXY, 40000))
        headers = {**s.headers(), "Origin": "https://localhost:25400"}
        assert other.get("/guard/api/state", headers=headers).json()["passkeyAvailable"] is False
        for path in ("/guard/api/passwordless/options", "/guard/api/passwordless"):
            response = other.post(path, json={}, headers=headers)
            assert response.status_code == 409 and response.json()["error"] == "passkey_unavailable"
        other.post("/guard/api/login", json={"password": PASSWORD}, headers=headers)  # TOTP still works there
        assert other.post("/guard/api/login/totp", json={"code": s.code()}, headers=headers).status_code == 200


def test_the_last_way_to_log_in_cannot_be_deleted(tmp_path):
    with Site(tmp_path) as s:
        s.seed(totp=False)
        key = SoftAuthenticator(ORIGIN, "guard.test")
        enrol_with_host_code(s, key)
        options = s.post("/guard/api/passwordless/options").json()
        s.post("/guard/api/passwordless", {"credential": key.sign(options)})
        only = s.get("/guard/api/me").json()["passkeys"][0]["id"]
        assert s.post(f"/guard/api/passkeys/{only}/delete").json()["error"] == "last_second_step"


def test_wrong_setup_code_counts_and_expired_code_is_refused(tmp_path):
    with Site(tmp_path) as s:
        s.seed(totp=False)
        s.store.set_enroll_code(token_hash("right-code"), s.clock() + 600)
        assert s.post("/guard/api/setup/check", {"password": PASSWORD, "setupCode": "wrong"}).status_code == 401
        s.clock.t += 601
        assert s.post("/guard/api/setup/check", {"password": PASSWORD, "setupCode": "right-code"}).status_code == 401
        s.store.set_enroll_code(token_hash("right-code"), s.clock() + 600)
        started = s.post("/guard/api/setup/totp/start", {"password": PASSWORD, "setupCode": "right-code"}).json()
        code = code_at(started["secret"], int(s.clock() // 30))
        assert s.post("/guard/api/setup/totp/confirm",
                      {"password": PASSWORD, "setupCode": "right-code", "code": code}).status_code == 200
        # the confirming code cannot log in
        s.post("/guard/api/login", {"password": PASSWORD})
        assert s.post("/guard/api/login/totp", {"code": code}).json()["error"] == "wrong_code"


# --- the event log -----------------------------------------------------------------------------------
def test_one_event_line_per_request_and_no_secret_in_any(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="hakka_guard")
    with Site(tmp_path) as s:
        s.seed()
        s.post("/guard/api/login", {"password": "nope"}, **{"User-Agent": "TestBrowser/1"})
        response = s.login()
        token = s.client.cookies.get("hakka_guard")
        s.post("/guard/api/webauthn-error", {"flow": "login", "name": "NotAllowedError"})
        s.post("/guard/api/webauthn-error", {"flow": "x" * 2000})
        s.post("/guard/api/logout")
        for _ in range(5):
            s.post("/guard/api/login", {"password": "nope"})
    lines = [r for r in caplog.records if r.name == "hakka_guard" and hasattr(r, "result")]
    events = [(r.getMessage(), r.result, getattr(r, "reason", None)) for r in lines]
    assert ("login_password", "failure", "wrong_password") in events
    assert ("login_password", "success", None) in events
    assert ("login_totp", "success", None) in events
    assert ("webauthn_client_error", "failure", "NotAllowedError") in events
    assert ("logout", "success", None) in events
    assert ("login_locked", "failure", "locked") in events
    locked = next(r for r in lines if r.getMessage() == "login_locked")
    assert locked.levelno == logging.WARNING and locked.during == "login_password" and locked.lock_seconds == 900
    first = next(r for r in lines if r.getMessage() == "login_password")
    assert first.client_ip == "203.0.113.7" and first.user_agent == "TestBrowser/1"
    totp = next(r for r in lines if r.getMessage() == "login_totp")
    assert len(totp.device_id) == 16
    dump = json.dumps([r.__dict__ for r in lines], default=str)
    for secret in (PASSWORD, SECRET, token, response.request.content.decode()):
        assert secret not in dump


def test_cli_status_prints_no_secret(tmp_path, monkeypatch, capsys):
    from hakka_guard.__main__ import main
    monkeypatch.setenv("HAKKAGPT_GUARD_DATABASE", str(tmp_path / "cli.db"))
    monkeypatch.setenv("HAKKAGPT_GUARD_NEW_PASSWORD", PASSWORD)
    monkeypatch.setenv("HAKKAGPT_GUARD_NEW_TOTP", SECRET)
    assert main(["enroll-code"]) == 2  # no password yet
    assert main(["set-password"]) == 0
    assert main(["enroll-code"]) == 0
    code = capsys.readouterr().out.strip().splitlines()[-1]
    assert len(code) == 20
    assert main(["set-totp"]) == 0
    assert main(["enroll-code"]) == 2  # a second step exists now
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    store = Store(tmp_path / "cli.db")
    store.save_failures("198.51.100.1", 0, 9e12)
    store.close()
    assert main(["unlock", "all"]) == 0 and "1 address(es) unlocked" in capsys.readouterr().out
    assert PASSWORD not in out and SECRET not in out and "totp: set" in out
    assert (tmp_path / "cli.db").stat().st_mode & 0o777 == 0o600


def test_password_must_be_long_enough(tmp_path, monkeypatch):
    from hakka_guard.__main__ import main
    monkeypatch.setenv("HAKKAGPT_GUARD_DATABASE", str(tmp_path / "cli.db"))
    monkeypatch.setenv("HAKKAGPT_GUARD_NEW_PASSWORD", "short")
    assert main(["set-password"]) == 2


def test_store_files_are_owner_only(tmp_path):
    Store(tmp_path / "d" / "g.db").close()
    assert (tmp_path / "d").stat().st_mode & 0o777 == 0o700
    assert (tmp_path / "d" / "g.db").stat().st_mode & 0o777 == 0o600


def test_scrypt_hash_roundtrip():
    from hakka_guard.crypto import check_password
    stored = hash_password(PASSWORD)
    assert stored.startswith("scrypt$32768$8$1$") and check_password(PASSWORD, stored)
    assert not check_password("nope", stored) and not check_password(PASSWORD, "garbage")


def test_refused_requests_get_the_login_page_or_401(site):
    page = site.get("/guard/api/denied?kind=page", **{"X-Original-Method": "GET", "X-Original-URI": "/console/?a=1&b=2"})
    assert page.status_code == 303 and page.headers["location"] == "/guard/login?next=/console/%3Fa%3D1%26b%3D2"
    assert page.content == b""
    post = site.get("/guard/api/denied?kind=page", **{"X-Original-Method": "POST", "X-Original-URI": "/"})
    assert post.status_code == 401 and post.json()["error"] == "login_required"
    data = site.get("/guard/api/denied?kind=data", **{"X-Original-Method": "GET"})
    assert data.status_code == 401
    odd = site.get("/guard/api/denied?kind=page", **{"X-Original-URI": "//evil.example/x"})
    assert odd.headers["location"] == "/guard/login?next=/"
    bounce = site.get("/guard/api/denied?kind=page", **{"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "cross-site"})
    assert bounce.status_code == 200 and 'http-equiv="refresh"' in bounce.text
    assert bounce.headers["cache-control"] == "no-store"


def test_the_lock_line_names_the_address_that_was_locked(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger="hakka_guard")
    with Site(tmp_path) as s:
        s.seed()
        for _ in range(5):
            s.post("/guard/api/login", {"password": "nope"}, ip="198.51.100.20", **{"User-Agent": "Locked/1"})
    line = next(r for r in caplog.records if r.getMessage() == "login_locked")
    assert (line.client_ip, line.user_agent, line.during) == ("198.51.100.20", "Locked/1", "login_password")


def test_every_answer_has_a_request_id_and_errors_keep_the_v2_shape(site):
    response = site.post("/guard/api/login", {"password": "nope"})
    assert response.headers["x-request-id"]
    assert set(response.json()) == {"error", "message"}
    for _ in range(4):
        response = site.post("/guard/api/login", {"password": "nope"})
    assert response.status_code == 429 and set(response.json()) == {"error", "message"}
    assert int(response.headers["retry-after"]) > 0


def test_a_refused_end_does_not_hold_up_the_others(tmp_path):
    hook = Hook()
    refused = set()

    def answer(request):
        body = json.loads(request.content)
        hook.calls.append(("", body))
        return httpx.Response(503 if body["device"] in refused else 200, text="ok")  # not JSON either

    with Site(tmp_path, hook=hook) as s:
        s.app.state.hook._transport = httpx.MockTransport(answer)
        s.seed()
        s.login()
        stuck = s.get("/guard/api/auth").headers["x-guard-device"]
        refused.add(stuck)
        assert s.post("/guard/api/logout").status_code == 200
        s.login()
        other = s.get("/guard/api/auth").headers["x-guard-device"]
        assert s.post("/guard/api/logout").status_code == 200  # a non-JSON 2xx is still delivered
        assert s.store.pending_ends() == [stuck]
        assert [b["device"] for _, b in hook.calls].count(other) == 1


def test_a_database_from_before_the_devices_table_ends_those_logins(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, token_hash TEXT, second_step TEXT, created_at REAL, "
               "last_used_at REAL, user_agent TEXT, client_ip TEXT)")
    db.execute("INSERT INTO sessions VALUES ('0123456789abcdef', 'x', 'totp', 1, 1, 'ua', '1.2.3.4')")
    db.commit()
    db.close()
    store = Store(tmp_path / "old.db")
    assert store.pending_ends() == ["0123456789abcdef"] and store.devices() == []
    store.close()
