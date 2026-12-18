"""Who may call: API keys at the gateway, the service token at the Agent Service."""
from uuid import uuid4

import pytest

from hakka_gateway.keys import KeyStore

from .conftest import SERVICE_TOKEN

pytestmark = pytest.mark.integration

INVALID_KEY = {"error": "invalid_api_key", "message": "A valid API key is required."}


def assert_safe(body: str):
    # Fixed code and one sentence: nothing about the host or the code behind it.
    for leak in ("/home", "/var/", "127.0.0.1", "localhost", "Traceback", "hakka_", ".py"):
        assert leak not in body


@pytest.mark.parametrize("authorization", [None, "Bearer hkg_not-a-real-key", "Bearer ", "Basic abc", "hkg_x"])
async def test_missing_or_wrong_keys_get_401_with_a_fixed_body(running, authorization):
    headers = {"X-User-ID": "user-401"} | ({"Authorization": authorization} if authorization else {})
    async with running.client() as client:
        for method, path, body in (("POST", "/api/v2/assistant/sessions", None),
                                   ("POST", "/api/v2/assistant/text/stream",
                                    {"request_id": str(uuid4()), "session_id": str(uuid4()), "text": "hi"})):
            response = await client.request(method, path, json=body, headers=headers)
            assert response.status_code == 401
            assert response.json() == INVALID_KEY
            assert_safe(response.text)


async def test_a_revoked_key_stops_working_on_the_next_request(running, stack_urls):
    store = KeyStore(stack_urls[0])
    try:
        key_id, key = store.issue("to-revoke")
        async with running.client(key, "user-revoke") as client:
            assert (await client.post("/api/v2/assistant/sessions")).status_code == 201
            assert store.revoke(key_id)
            response = await client.post("/api/v2/assistant/sessions")
    finally:
        store.close()

    assert response.status_code == 401 and response.json() == INVALID_KEY


@pytest.mark.parametrize("body", [{"json": {"nonsense": True}}, {"content": b"not json at all"}])
async def test_an_invalid_body_without_a_key_is_still_401(running, body):
    async with running.client() as client:
        response = await client.post("/api/v2/assistant/text/stream", **body,
                                     headers={"Content-Type": "application/json"})
    assert response.status_code == 401 and response.json() == INVALID_KEY


async def test_an_invalid_body_with_a_key_is_a_fixed_422(running, api_key):
    async with running.client(api_key[1], "user-422") as client:
        response = await client.post("/api/v2/assistant/text/stream", content=b"not json at all",
                                     headers={"Content-Type": "application/json"})
    assert response.status_code == 422
    assert response.json() == {"error": "invalid_request", "message": "The request is invalid."}
    assert_safe(response.text)


async def test_every_response_carries_a_request_log_id(running):
    async with running.client() as client:
        given = await client.get("/health", headers={"X-Request-Id": "trace-123"})
        fresh = await client.get("/health")
    assert given.headers["x-request-id"] == "trace-123"
    assert len(fresh.headers["x-request-id"]) == 36


@pytest.mark.parametrize("user_id", [None, "", "has space", "x" * 129, "a/b", "-dash-first"])
async def test_a_valid_key_still_needs_a_valid_user_id(running, api_key, user_id):
    headers = {"Authorization": f"Bearer {api_key[1]}"} | ({"X-User-ID": user_id} if user_id is not None else {})
    async with running.client() as client:
        response = await client.post("/api/v2/assistant/sessions", headers=headers)
    assert response.status_code == 400
    assert response.json() == {"error": "invalid_user_id", "message": "The X-User-ID header is missing or invalid."}


async def test_unknown_paths_and_methods_get_fixed_errors(running, api_key):
    async with running.client(api_key[1], "user-paths") as client:
        missing = await client.get("/api/v2/nowhere")
        method = await client.put("/api/v2/assistant/sessions")
        internal = await client.post("/internal/sessions", json={"user_id": "user-paths"})
    assert missing.status_code == 404 and missing.json() == {"error": "not_found", "message": "No such endpoint."}
    assert method.status_code == 405
    assert method.json() == {"error": "method_not_allowed", "message": "This method is not allowed here."}
    # The Agent Service's internal routes do not exist on the public gateway.
    assert internal.status_code == 404


async def test_gateway_health_shows_only_ok_or_degraded(running):
    async with running.client() as client:
        response = await client.get("/health")
    assert response.status_code == 200 and response.json() == {"status": "ok"}


@pytest.mark.parametrize("headers, status, code", [
    ({}, 401, "invalid_service_token"),
    ({"X-Service-Token": "wrong"}, 401, "invalid_service_token"),
    ({"X-Service-Token": SERVICE_TOKEN, "X-User-ID": "user-a"}, 403, "identity_header_rejected"),
    ({"X-Service-Token": SERVICE_TOKEN, "X-On-Behalf-Of": "user-a"}, 403, "identity_header_rejected"),
])
async def test_internal_routes_accept_only_the_service_token_and_no_identity_headers(running, headers, status, code):
    async with running.service_client(headers) as client:
        for path, body in (("/internal/sessions", {"user_id": "user-a"}),
                           ("/internal/text/stream", {"user_id": "user-a", "request_id": str(uuid4()),
                                                      "session_id": str(uuid4()), "text": "hi"})):
            response = await client.post(path, json=body)
            assert response.status_code == status
            assert response.json()["error"] == code


async def test_the_service_token_alone_reaches_internal_routes(running):
    async with running.service_client({"X-Service-Token": SERVICE_TOKEN}) as client:
        response = await client.post("/internal/sessions", json={"user_id": "user-a"})
        docs = await client.get("/docs")
    assert response.status_code == 200
    # The Agent Service publishes no API description of its own.
    assert docs.status_code == 404
