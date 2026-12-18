"""Every public endpoint and stream event is documented in OpenAPI, from the code."""
from hakka_gateway.app import create_gateway_app
from hakka_gateway.settings import GatewaySettings

TEXT_CONTRACT = {
    ("get", "/api/v2/assistant/sessions"),
    ("get", "/api/v2/assistant/sessions/{session_id}/messages"),
    ("delete", "/api/v2/assistant/sessions/{session_id}"),
    ("get", "/api/v2/assistant/sessions/{session_id}/pending"),
    ("get", "/api/v2/assistant/sessions/{session_id}/requests/{request_id}"),
    ("get", "/api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream"),
    ("post", "/api/v2/assistant/text/stream"),
    ("post", "/api/v2/assistant/text/promote"),
    ("post", "/api/v2/assistant/text/cancel"),
}
FRAMES = {"AcceptedFrame": "accepted", "EventFrame": "event", "FinalFrame": "final",
          "SyncRequiredFrame": "sync_required"}


def document():
    return create_gateway_app(GatewaySettings(database_url="postgresql+asyncpg://docs/none")).openapi()


def resolve(schema, components):
    while "$ref" in schema:
        schema = components[schema["$ref"].rsplit("/", 1)[1]]
    return schema


def test_each_text_contract_endpoint_has_a_summary_description_and_documented_errors():
    spec = document()
    operations = {(method, path): operation for path, item in spec["paths"].items()
                  for method, operation in item.items()}
    assert TEXT_CONTRACT <= set(operations)
    for key in TEXT_CONTRACT:
        operation = operations[key]
        assert operation.get("summary") and operation.get("description"), key
        for parameter in operation.get("parameters", []):
            assert parameter.get("description"), (key, parameter["name"])
        for status in ("401", "503"):
            assert operation["responses"][status]["content"]["application/json"]["schema"] == \
                {"$ref": "#/components/schemas/ErrorResponse"}, (key, status)
        # FastAPI's validation detail is never returned, so it is never documented.
        assert "HTTPValidationError" not in str(operation["responses"]), key


def test_each_json_body_and_response_has_field_descriptions_and_an_example():
    spec = document()
    components = spec["components"]["schemas"]
    for path, method in (("/api/v2/assistant/text/promote", "post"), ("/api/v2/assistant/text/cancel", "post")):
        operation = spec["paths"][path][method]
        request = resolve(operation["requestBody"]["content"]["application/json"]["schema"], components)
        response = resolve(operation["responses"]["200"]["content"]["application/json"]["schema"], components)
        for schema in (request, response):
            assert schema.get("examples"), (path, schema.get("title"))
        assert all(field.get("description") for field in request["properties"].values()), path
    # Every field of every public schema says what it is; FastAPI's own validation
    # schemas are never returned (errors are ErrorResponse) and are left aside.
    for name, schema in components.items():
        if name in ("HTTPValidationError", "ValidationError") or "properties" not in schema:
            continue
        undocumented = [field for field, value in schema["properties"].items() if not value.get("description")]
        assert not undocumented, (name, undocumented)
    for name in ("SessionSummary", "MessagePage", "PendingRequests", "TextAcceptance", "StreamEventFrame"):
        assert components[name].get("examples"), name


def test_stream_routes_document_every_event_type_as_a_schema_with_an_example():
    spec = document()
    components = spec["components"]["schemas"]
    frame = components["StreamFrame"]
    assert {ref["$ref"].rsplit("/", 1)[1] for ref in frame["oneOf"]} == set(FRAMES)
    assert frame["discriminator"]["propertyName"] == "event"
    for name, event in FRAMES.items():
        assert components[name]["properties"]["event"]["const"] == event
        assert [example["event"] for example in components[name]["examples"]] == [event]
    assert {example["event"] for example in frame["examples"]} == set(FRAMES.values())
    for path, method in (("/api/v2/assistant/text/stream", "post"),
                         ("/api/v2/assistant/sessions/{session_id}/requests/{request_id}/stream", "get")):
        stream = spec["paths"][path][method]["responses"]["200"]["content"]["text/event-stream"]
        assert stream["schema"] == {"$ref": "#/components/schemas/StreamFrame"}
        shown = "".join(example["value"] for example in stream["examples"].values())
        for event in FRAMES.values():
            assert f"event: {event}\ndata: {{" in shown, (path, event)
    assert "sync_required" in spec["paths"]["/api/v2/assistant/text/stream"]["post"]["description"]


def test_admin_reads_are_documented_get_only_routes():
    spec = document()
    admin = {path: item for path, item in spec["paths"].items() if path.startswith("/api/v2/admin")}
    assert set(admin) == {"/api/v2/admin/sessions", "/api/v2/admin/sessions/{session_id}",
                          "/api/v2/admin/sessions/{session_id}/messages"}
    for path, item in admin.items():
        assert set(item) == {"get"}, path
        operation = item["get"]
        assert operation.get("summary") and operation.get("description"), path
        for status in ("401", "403", "503"):
            assert operation["responses"][status]["content"]["application/json"]["schema"] == \
                {"$ref": "#/components/schemas/ErrorResponse"}, (path, status)


# --- completeness of the whole public document (#18) ---------------------------------------------

# FastAPI's defaults, which say nothing about the route.
GENERIC_DESCRIPTIONS = {"Successful Response", "Validation Error", "Bad Request", "Unauthorized", "Forbidden",
                        "Not Found", "Conflict", "Unprocessable Content", "Unprocessable Entity",
                        "Too Many Requests", "Service Unavailable", "Created", "No Content", ""}


def operations(spec):
    return {(method, path): operation for path, item in spec["paths"].items() for method, operation in item.items()}


def has_example(media, components):
    if media.get("example") is not None or media.get("examples"):
        return True
    schema = media.get("schema", {})
    if schema.get("type") == "array":
        schema = schema.get("items", {})
    return bool(resolve(schema, components).get("examples")) if schema else False


def test_every_public_operation_documents_every_parameter_body_and_response_with_an_example():
    spec = document()
    components = spec["components"]["schemas"]
    missing = []
    for key, operation in operations(spec).items():
        if not (operation.get("summary") and operation.get("description")):
            missing.append((key, "summary/description"))
        for parameter in operation.get("parameters", []):
            if not parameter.get("description"):
                missing.append((key, parameter["name"], "description"))
            if not (parameter.get("example") or parameter.get("examples") or parameter["schema"].get("examples")):
                missing.append((key, parameter["name"], "example"))
        for content_type, media in operation.get("requestBody", {}).get("content", {}).items():
            if not has_example(media, components):
                missing.append((key, "body", content_type))
        for status, response in operation["responses"].items():
            if response.get("description", "") in GENERIC_DESCRIPTIONS:
                missing.append((key, status, "description"))
            if status != "204" and not response.get("content"):
                missing.append((key, status, "content"))
            for content_type, media in response.get("content", {}).items():
                if not has_example(media, components):
                    missing.append((key, status, content_type, "example"))
    assert not missing, missing
    assert "HTTPValidationError" not in str(spec), "FastAPI's validation body is never returned"


def test_each_error_status_lists_its_codes_with_their_exact_bodies():
    from hakka_gateway.error_catalog import ERRORS

    spec = document()
    for key, operation in operations(spec).items():
        for status, response in operation["responses"].items():
            if int(status) < 400:
                continue
            media = response["content"]["application/json"]
            assert media["schema"] == {"$ref": "#/components/schemas/ErrorResponse"}, (key, status)
            assert media["examples"], (key, status)
            for code, example in media["examples"].items():
                assert ERRORS[code][0] == int(status), (key, status, code)
                assert example["value"] == {"error": code, "message": ERRORS[code][1]}, (key, code)
                assert f"`{code}`" in response["description"], (key, code)
        if "x-user-id" in {parameter["name"] for parameter in operation.get("parameters", [])}:
            for status, code in (("401", "invalid_api_key"), ("400", "invalid_user_id"),
                                 ("503", "agent_service_unavailable")):
                assert code in operation["responses"][status]["content"]["application/json"]["examples"], (key, code)


def test_the_gateway_relays_only_catalogued_codes():
    from hakka_gateway import app as gateway
    from hakka_gateway.error_catalog import ERRORS

    assert set(gateway.RELAYED_ERRORS) <= set(ERRORS)
    assert gateway.UNAVAILABLE == (503, "agent_service_unavailable", ERRORS["agent_service_unavailable"][1])


def test_voice_abandon_is_documented_with_examples_and_its_refusals():
    spec = document()
    components = spec["components"]["schemas"]
    operation = spec["paths"]["/api/v2/assistant/voice/abandon"]["post"]
    assert "start_of_speech" in str(components["VoiceAbandon"]) and operation["description"]
    body = operation["requestBody"]["content"]["application/json"]
    assert resolve(body["schema"], components)["examples"] == [
        {"session_id": "8f14e45f-ceea-4e7a-9a3b-2f6c1d5b0a11", "request_id": "3c2b7d4e-5f60-4a1b-8c9d-0e1f2a3b4c5d"}]
    answer = resolve(operation["responses"]["200"]["content"]["application/json"]["schema"], components)
    assert answer["examples"][0]["failure"] == "abandoned"
    refusals = operation["responses"]["409"]["content"]["application/json"]["examples"]
    assert set(refusals) == {"voice_conflict", "voice_recovery_pending"}
    assert set(operation["responses"]["404"]["content"]["application/json"]["examples"]) == {
        "session_not_found", "request_not_found"}


def test_the_integration_guide_lists_every_error_code():
    from pathlib import Path

    from hakka_gateway.error_catalog import ERRORS

    guide = (Path(__file__).parents[3] / "docs" / "integration-guide.md").read_text(encoding="utf-8")
    table = guide[guide.index("## 8."):guide.index("## 9.")]
    missing = [code for code, (status, _, _) in ERRORS.items() if f"| {status} | `{code}` |" not in table]
    assert not missing, missing


def test_every_field_of_every_schema_has_an_example():
    """Its own `examples`, or a value in one of its schema's examples (#18: every field has an example)."""
    spec = document()
    missing = []
    for name, schema in spec["components"]["schemas"].items():
        shown = [example for example in schema.get("examples", []) if isinstance(example, dict)]
        for field, value in schema.get("properties", {}).items():
            if not (value.get("examples") or "example" in value or any(field in example for example in shown)):
                missing.append((name, field))
    assert not missing, missing


def test_each_native_event_type_in_an_event_frame_is_a_schema_with_an_example():
    spec = document()
    components = spec["components"]["schemas"]
    variants = {ref["$ref"].rsplit("/", 1)[1]
                for ref in components["StreamEventFrame"]["properties"]["event"]["anyOf"]}
    types = {}
    for name in variants - {"OtherNativeEvent"}:
        schema = components[name]
        assert schema.get("description") and schema["examples"], name
        types[schema["properties"]["type"]["const"]] = name
        assert schema["examples"][0]["type"] == schema["properties"]["type"]["const"], name
    # Every type AgentScope can emit, plus hakkaGPT's own REPLY_NOTICE, has its own schema.
    from agentscope.event import EventType

    assert set(types) == {kind.value for kind in EventType} | {"REPLY_NOTICE"}
    assert "OtherNativeEvent" in variants
    assert {example["event"]["type"] for example in components["StreamEventFrame"]["examples"]} >= set(types)
    unit = resolve(components["TextBlockDeltaEvent"]["properties"]["unit"]["anyOf"][0], components)
    assert unit["properties"]["label"]["examples"] == ["此段為華語"]
