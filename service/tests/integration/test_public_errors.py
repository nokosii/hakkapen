"""Every public endpoint refuses callers without a credential, and every error is a fixed, safe body (#11).

The endpoint list is read from the gateway's own OpenAPI, so a route added later
is covered without editing this file.
"""
import base64
import getpass
import hashlib
import hmac
import json
import re
import socket
from uuid import uuid4

import httpx
import pytest

from hakka_gateway import tokens
from hakka_gateway.app import create_gateway_app
from hakka_gateway.settings import GatewaySettings

from .conftest import SERVICE_TOKEN

pytestmark = pytest.mark.integration

INVALID_KEY = {"error": "invalid_api_key", "message": "A valid API key is required."}
UNAVAILABLE = {"error": "agent_service_unavailable",
               "message": "The assistant is unavailable; keep the request ID and retry."}
PUBLIC_OUTSIDE_AUTH = {("GET", "/health")}


def assert_safe(body: str):
    """No host path, host account, internal address, host command or framework debug output."""
    leaks = ["/home", "/var/", "/usr/", "/tmp", "127.0.0.1", "localhost", "Traceback", "hakka_", ".py", "File \"",
             "uvicorn", "sqlalchemy", "asyncpg", "postgres", "redis", "docker", "systemctl", "sudo", "detail",
             '"loc"', getpass.getuser(), socket.gethostname()]
    for leak in leaks:
        assert leak not in body, leak


def assert_fixed_error(response, status: int, code: str | None = None):
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error", "message"}, body
    assert re.fullmatch(r"[a-z_]+", body["error"]) and body["message"].endswith(".")
    if code is not None:
        assert body["error"] == code
    assert_safe(response.text)


def public_operations(gateway) -> list[tuple[str, str]]:
    operations = []
    for path, methods in gateway.openapi()["paths"].items():
        concrete = re.sub(r"\{[^}]+\}", lambda _m: str(uuid4()), path)
        operations += [(method.upper(), concrete) for method in methods]
    return operations


def v1_jwt() -> str:
    """A V1-style permanent JWT (HS256, `sub` only, no `exp`; ADR-0005)."""
    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64(json.dumps({"sub": "terry-backend"}).encode())
    signature = hmac.new(b"v1-signing-key-of-at-least-32-bytes!!", f"{head}.{body}".encode(), hashlib.sha256)
    return f"{head}.{body}.{b64(signature.digest())}"


SAMPLE_BODY = {"request_id": "3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d",
               "session_id": "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11", "text": "hi"}


async def test_the_endpoint_list_covers_the_auth_and_text_routes(running):
    operations = {(method, re.sub(r"[0-9a-f-]{36}", "{id}", path)) for method, path in public_operations(
        running.gateway)}
    assert {("POST", "/api/v2/auth/tokens"), ("POST", "/api/v2/auth/users/revoke"),
            ("POST", "/api/v2/assistant/sessions"), ("POST", "/api/v2/assistant/text/stream"),
            ("GET", "/health")} <= operations


@pytest.mark.parametrize("credential", [
    None, "Bearer", "Bearer ", "Basic dXNlcjpwYXNz", "Bearer hkg_not-a-real-key", "Bearer hkt_not-a-real-token",
    "Bearer v1-jwt", "v1-jwt"])
async def test_every_public_endpoint_refuses_a_caller_without_a_valid_credential(running, credential):
    """Includes V1's permanent JWT, which V2 never accepts (ADR-0016)."""
    headers = {"X-User-ID": "user-sweep"}
    if credential is not None:
        headers["Authorization"] = credential.replace("v1-jwt", v1_jwt())
    async with running.client() as client:
        for method, path in public_operations(running.gateway):
            response = await client.request(method, path, headers=headers,
                                            json=SAMPLE_BODY if method in ("POST", "PUT", "PATCH") else None)
            if (method, path) in PUBLIC_OUTSIDE_AUTH:
                assert response.status_code == 200 and response.json() == {"status": "ok"}
                continue
            assert_fixed_error(response, 401)
            assert response.json() in (INVALID_KEY, {"error": "invalid_token",
                                                     "message": "The user token is invalid or expired."})
            if "hkt_" not in (credential or ""):
                assert response.json() == INVALID_KEY, (method, path)


async def test_a_v1_jwt_is_refused_even_with_a_user_id_on_every_endpoint(running):
    token = v1_jwt()
    async with running.client(token, "user-v1") as client:
        for method, path in public_operations(running.gateway):
            if (method, path) in PUBLIC_OUTSIDE_AUTH:
                continue
            response = await client.request(method, path, json=SAMPLE_BODY if method == "POST" else None)
            assert response.status_code == 401 and response.json() == INVALID_KEY, (method, path)


async def test_routing_and_validation_errors_are_fixed_and_safe(running, api_key):
    token = None
    async with running.client(api_key[1], "user-errors") as client:
        token = (await client.post("/api/v2/auth/tokens")).json()["token"]
        not_found = await client.get("/api/v2/../../etc/passwd")
        missing = await client.get("/api/v2/nowhere")
        wrong_method = await client.delete("/api/v2/auth/tokens")
        bad_json = await client.post("/api/v2/assistant/text/stream", content=b"{not json",
                                     headers={"Content-Type": "application/json"})
        bad_field = await client.post("/api/v2/assistant/text/stream",
                                      json={**SAMPLE_BODY, "session_id": "/home/x/../secret", "extra": 1})
    async with running.client(token) as client:
        token_bad_body = await client.post("/api/v2/assistant/text/stream", json={"nonsense": "<script>"})

    assert_fixed_error(not_found, 404, "not_found")
    assert_fixed_error(missing, 404, "not_found")
    assert_fixed_error(wrong_method, 405, "method_not_allowed")
    for response in (bad_json, bad_field, token_bad_body):
        assert_fixed_error(response, 422, "invalid_request")
        assert "<script>" not in response.text and "secret" not in response.text


async def test_an_unreachable_agent_service_is_a_fixed_503(stack_urls, api_key):
    # A real gateway whose Agent Service address refuses connections (an unused owned port).
    gateway = create_gateway_app(GatewaySettings(database_url=stack_urls[0], agent_service_url="http://127.0.0.1:25179",
                                                 HAKKAGPT_INTERNAL_SERVICE_TOKEN=SERVICE_TOKEN, connect_timeout_seconds=2))
    async with gateway.router.lifespan_context(gateway), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=gateway), base_url="http://gateway.test",
            headers={"Authorization": f"Bearer {api_key[1]}", "X-User-ID": "user-503"}) as client:
        created = await client.post("/api/v2/assistant/sessions")
        streamed = await client.post("/api/v2/assistant/text/stream", json=SAMPLE_BODY)
        health = await client.get("/health")
    for response in (created, streamed):
        assert_fixed_error(response, 503, "agent_service_unavailable")
    assert health.json() == {"status": "degraded"}


async def test_an_unexpected_failure_is_a_fixed_503_without_its_message(running, api_key, monkeypatch):
    async def explode(*_args, **_kwargs):
        raise RuntimeError(f"/home/{getpass.getuser()}/secret.py at 127.0.0.1:5432 failed: sudo systemctl")
    monkeypatch.setattr(tokens, "issue", explode)
    async with running.client(api_key[1], "user-500") as client:
        response = await client.post("/api/v2/auth/tokens")
    assert_fixed_error(response, 503, "agent_service_unavailable")
    assert response.json() == UNAVAILABLE


async def test_health_shows_only_ok_or_degraded(running, stack):
    async with running.client() as client:
        healthy = await client.get("/health")
    assert healthy.status_code == 200 and healthy.json() == {"status": "ok"}
    # With the revocation watch stopped, the gateway cannot end revoked streams: degraded.
    await running.gateway.state.revocations.stop()
    async with running.client() as client:
        degraded = await client.get("/health")
    assert degraded.status_code == 200 and degraded.json() == {"status": "degraded"}
    assert_safe(degraded.text)


async def test_health_is_degraded_while_livekit_or_the_voice_worker_is_down(stack, caplog):
    up = {"livekit.test": True, "voice.test": True}
    seen = []

    def answer(request):
        seen.append(str(request.url))
        return httpx.Response(200 if up[request.url.host] else 503, text="OK")

    voice = dict(livekit_url="ws://livekit.test", livekit_api_key="integration-livekit-key",
                 livekit_api_secret="integration-livekit-secret-0123456789abcdef",  # gitleaks:allow (fake test value)
                 voice_worker_health_url="http://voice.test/")
    async with stack.running(probe_transport=httpx.MockTransport(answer), **voice) as running:
        async with running.client() as client:
            assert (await client.get("/health")).json() == {"status": "ok"}
            assert {"http://livekit.test", "http://voice.test/"} <= set(seen)
            for host, component in (("livekit.test", "livekit"), ("voice.test", "voice_worker")):
                up[host] = False
                caplog.clear()
                degraded = await client.get("/health")
                assert degraded.json() == {"status": "degraded"}
                assert_safe(degraded.text)
                down = [r.component for r in caplog.records if r.getMessage() == "health_component_down"]
                assert down == [component]
                up[host] = True
            assert (await client.get("/health")).json() == {"status": "ok"}


async def test_health_does_not_probe_voice_parts_that_are_not_configured(stack):
    probed = []
    async with stack.running(probe_transport=httpx.MockTransport(lambda r: probed.append(r) or httpx.Response(503))
                             ) as running, running.client() as client:
        assert (await client.get("/health")).json() == {"status": "ok"}
    assert probed == []
