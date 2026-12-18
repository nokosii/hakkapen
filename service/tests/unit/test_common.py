"""Shared pieces: env files follow ADR-0006; log lines are one JSON object without secrets."""
import json
import logging

import pytest

from hakka_common.envfile import load_env_file
from hakka_common.logs import JsonFormatter


def test_a_named_env_file_that_is_missing_is_an_error(tmp_path):
    with pytest.raises(RuntimeError):
        load_env_file(str(tmp_path / "absent.env"), {})


def test_the_environment_wins_over_the_env_file(tmp_path):
    path = tmp_path / "service.env"
    path.write_text("A=from-file\nB=from-file\n")
    environ = {"A": "from-environment"}
    load_env_file(str(path), environ)
    assert environ == {"A": "from-environment", "B": "from-file"}


def test_no_env_file_reads_nothing():
    environ = {}
    load_env_file(None, environ)
    assert environ == {}


def test_a_log_line_is_one_json_object_with_utc_time_and_no_exception_message():
    record = logging.LogRecord("hakka.test", logging.ERROR, __file__, 1, "request_failed", (), None)
    record.status = 503
    try:
        raise ValueError("connection failed for user with password secret")
    except ValueError as error:
        record.exc_info = (type(error), error, error.__traceback__)
    line = JsonFormatter("gateway").format(record)
    data = json.loads(line)
    assert "\n" not in line
    assert data["message"] == "request_failed" and data["layer"] == "gateway" and data["status"] == 503
    assert data["ts"].endswith("+00:00")
    assert data["exc_type"] == "ValueError" and data["stack"]
    assert "secret" not in line


async def test_an_unexpected_error_is_logged_and_answered_inside_the_request_id(caplog):
    import httpx
    from fastapi import FastAPI

    from hakka_common.logs import RequestLogMiddleware, request_id

    app = FastAPI()
    app.add_middleware(RequestLogMiddleware, failure=(503, "unavailable", "Try again later."))
    seen = {}

    @app.get("/boom")
    async def boom():
        seen["request_id"] = request_id()
        raise RuntimeError("database password is hunter2")

    with caplog.at_level(logging.ERROR, logger="hakka.http"):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                                     base_url="http://test") as client:
            response = await client.get("/boom", headers={"X-Request-Id": "trace-9"})

    assert response.status_code == 503
    assert response.json() == {"error": "unavailable", "message": "Try again later."}
    assert response.headers["x-request-id"] == "trace-9" and seen["request_id"] == "trace-9"
    lines = [json.loads(JsonFormatter("test").format(record)) for record in caplog.records]
    failed = next(line for line in lines if line["message"] == "request_failed")
    assert failed["exc_type"] == "RuntimeError" and failed["path"] == "/boom"
    assert next(line for line in lines if line["message"] == "http_error")["status"] == 503
    assert "hunter2" not in json.dumps(lines)


async def test_tasks_started_for_a_request_do_not_carry_its_log_id():
    from hakka_common.logs import _context, detached_task, request_id

    token = _context.set({"request_id": "req-1"})
    try:
        task = detached_task(_read_request_id(request_id), name="detached")
    finally:
        _context.reset(token)
    assert await task is None


async def _read_request_id(read):
    return read()
