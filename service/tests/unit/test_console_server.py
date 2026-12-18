"""The console's server: the built page plus three fixed reads, with the administrator key held server-side."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from hakka_console.app import content_security_policy, create_console_app
from hakka_console.settings import ConsoleSettings

KEY = "hkg_console-admin-key-for-tests"  # gitleaks:allow (fake test value)
SESSION = "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11"
PAGE = """<!doctype html><html><head><script>
	document.documentElement.classList.toggle('dark', true);
</script><script type="module" src="./assets/app.js"></script></head><body></body></html>"""


@pytest.fixture
def built(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text(PAGE)
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "agentscope.svg").write_text("<svg/>")
    (tmp_path.parent / "secret.txt").write_text("outside")
    return tmp_path


class Gateway:
    """Records what reaches the gateway and answers with a scripted response."""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.answer = httpx.Response(200, json={"items": [], "has_more": False})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.answer


@pytest.fixture
def gateway():
    return Gateway()


@pytest.fixture
def client(built, gateway):
    settings = ConsoleSettings(static_dir=built, admin_key=KEY, gateway_url="http://gateway.internal:8040")
    with TestClient(create_console_app(settings, gateway_transport=httpx.MockTransport(gateway))) as client:
        yield client


def test_each_read_goes_to_its_admin_route_with_the_held_key(client, gateway):
    assert client.get("/console/api/sessions").status_code == 200
    assert client.get("/console/api/sessions", params={"user_id": "user-1", "limit": 5}).status_code == 200
    assert client.get(f"/console/api/sessions/{SESSION}").status_code == 200
    assert client.get(f"/console/api/sessions/{SESSION}/messages",
                      params={"cursor": "as1.x", "limit": 100}).status_code == 200
    assert [(r.method, r.url.path, dict(r.url.params)) for r in gateway.requests] == [
        ("GET", "/api/v2/admin/sessions", {"limit": "200"}),
        ("GET", "/api/v2/admin/sessions", {"user_id": "user-1", "limit": "5"}),
        ("GET", f"/api/v2/admin/sessions/{SESSION}", {}),
        ("GET", f"/api/v2/admin/sessions/{SESSION}/messages", {"cursor": "as1.x", "limit": "100"}),
    ]
    assert all(r.headers["authorization"] == f"Bearer {KEY}" for r in gateway.requests)


def test_the_key_never_reaches_the_browser(client, gateway):
    gateway.answer = httpx.Response(403, json={"error": "admin_key_required",
                                               "message": "An administrator API key is required."})
    responses = [client.get("/console/"), client.get("/console/api/sessions"), client.get("/console/api/nope"),
                 client.get("/console/assets/app.js")]
    for response in responses:
        assert KEY not in response.text and KEY not in json.dumps(dict(response.headers))


def test_no_other_path_method_or_parameter_is_relayed(client, gateway):
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        assert client.request(method, "/console/api/sessions").status_code == 405
    assert client.get("/console/api/sessions/x/../../../admin").status_code == 404
    assert client.get("/console/api/users").status_code == 404
    assert client.get("/api/v2/admin/sessions").status_code == 404
    assert client.get("/console/api/sessions/not-a-uuid").status_code == 422
    assert client.get("/console/api/sessions", params={"limit": 0}).status_code == 422
    assert client.get("/console/api/sessions", params={"user_id": "bad id"}).status_code == 422
    assert client.get("/console/api/sessions", params={"evil": "1"}).status_code == 200
    assert gateway.requests[-1].url.params.get("evil") is None
    assert len(gateway.requests) == 1


@pytest.mark.parametrize("status, body, expected", [
    (401, {"error": "invalid_api_key", "message": "A valid API key is required."}, 401),
    (403, {"error": "admin_key_required", "message": "An administrator API key is required."}, 403),
    (404, {"error": "session_not_found", "message": "The session was not found."}, 404),
    (422, {"error": "invalid_history_cursor", "message": "The history cursor is invalid."}, 422),
    (500, {"error": "boom", "message": "/srv/app internal detail"}, 503),
    (404, {"error": "Not Found<script>", "message": "x"}, 503),
])
def test_gateway_refusals_pass_only_as_fixed_codes(client, gateway, status, body, expected):
    gateway.answer = httpx.Response(status, json=body)
    response = client.get("/console/api/sessions")
    assert response.status_code == expected
    if expected == 503:
        assert response.json() == {"error": "console_unavailable",
                                    "message": "The console cannot read data right now; retry later."}
    else:
        assert response.json() == body


def test_an_unreachable_gateway_is_a_fixed_503(built):
    def down(_request):
        raise httpx.ConnectError("refused")
    settings = ConsoleSettings(static_dir=built, admin_key=KEY)
    with TestClient(create_console_app(settings, gateway_transport=httpx.MockTransport(down))) as client:
        response = client.get("/console/api/sessions")
    assert response.status_code == 503 and response.json()["error"] == "console_unavailable"


def test_without_a_key_nothing_is_read(built, gateway):
    with TestClient(create_console_app(ConsoleSettings(static_dir=built),
                                       gateway_transport=httpx.MockTransport(gateway))) as client:
        assert client.get("/console/api/sessions").status_code == 503
    assert gateway.requests == []


def test_serves_the_built_page_with_a_strict_policy(client, built):
    page = client.get("/console/")
    assert page.status_code == 200 and page.text == PAGE
    policy = page.headers["content-security-policy"]
    assert policy == content_security_policy(PAGE)
    assert "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    assert "'sha256-" in policy and "frame-ancestors 'none'" in policy and "connect-src 'self'" in policy
    assert page.headers["x-frame-options"] == "DENY" and page.headers["referrer-policy"] == "no-referrer"
    assert client.get("/console/api/sessions").headers["cache-control"] == "no-store"
    assert client.get("/console/assets/app.js").text == "console.log(1)"
    assert client.get("/console/agentscope.svg").status_code == 200
    assert client.get("/console", follow_redirects=False).headers["location"] == "/console/"
    assert client.get("/", follow_redirects=False).headers["location"] == "/console/"
    for path in ("/console/..%2Fsecret.txt", "/console/.hidden", "/console/assets/../../secret.txt",
                 "/console/index.html"):
        assert client.get(path).status_code == 404, path


def test_policy_allows_exactly_the_inline_scripts_of_the_page():
    assert content_security_policy("<script>a()</script><script>b()</script>").count("'sha256-") == 2
    assert "'sha256-" not in content_security_policy("<script src='x.js'></script>")
