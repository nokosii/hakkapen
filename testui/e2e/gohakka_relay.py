"""A relay in front of gohakka-infra for the voice run of the test front end.

The voice worker's GOHAKKA_ASR_URL points here; every request is passed to the real gohakka-infra unchanged
(Authorization included, never logged). The Playwright test can make the next recognition or Hakka synthesis
requests fail, to show `stt_unavailable` and `tts_hakka_unavailable` on screen without breaking the real
service, and reads how many requests reached gohakka-infra (the run's live quota):

    POST /__e2e/fail {"kind": "asr"|"tts", "count": n}   the next n requests of that kind get a 503
    POST /__e2e/confidence {"count": n, "scores": {...}}  the next n recognition answers get these scores in every
                                                          segment (a controlled response, #47); real recognition runs
    GET  /__e2e/calls                                     {"asr": n, "tts": n, "failed": {...}, "recognitions": [...]}

`recognitions` lists every recognition answer in order: the model asked for, the status, and each segment's
scores as gohakka sent them (`segments`, null when the answer had none) and whether they were replaced. Never
the text.

`--asr-upstream URL --asr-token-file F` sends recognition (/v1/asr/sync) to another gohakka-infra (an isolated
test stack, #47) with that stack's token instead of the caller's; everything else still goes to `--upstream`.

Run from service: `uv run --locked python ../testui/e2e/gohakka_relay.py --port P --upstream URL`.
"""
import argparse
import json
from contextlib import asynccontextmanager

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

KINDS = {"/v1/asr/sync": "asr", "/v1/tts/sync": "tts"}
PASSED_HEADERS = ("authorization", "content-type", "x-request-id", "accept")
SCORES = ("no_speech_prob", "avg_logprob", "compression_ratio")


def form_field(body: bytes, name: str) -> str | None:
    """One plain field of a multipart body (the recognition request's model_id)."""
    marker = f'name="{name}"\r\n\r\n'.encode()
    if marker not in body:
        return None
    return body.split(marker, 1)[1].split(b"\r\n", 1)[0].decode("utf-8", "replace")


def create_app(upstream: str, asr_upstream: str | None = None, asr_token: str | None = None) -> Starlette:
    client = httpx.AsyncClient(base_url=upstream, timeout=60)
    asr_client = httpx.AsyncClient(base_url=asr_upstream, timeout=180) if asr_upstream else client
    failing = {"asr": 0, "tts": 0}
    calls = {"asr": 0, "tts": 0, "other": 0}
    failed = {"asr": 0, "tts": 0}
    controlled = {"count": 0, "scores": {}}
    recognitions = []

    async def fail(request: Request):
        body = await request.json()
        failing[body["kind"]] = int(body["count"])
        return JSONResponse(failing)

    async def confidence(request: Request):
        body = await request.json()
        controlled.update(count=int(body["count"]), scores={k: v for k, v in body["scores"].items() if k in SCORES})
        return JSONResponse(controlled)

    async def counts(_request: Request):
        return JSONResponse({**calls, "failed": failed, "recognitions": recognitions})

    def recognized(model: str | None, response: httpx.Response) -> bytes:
        """Record the answer's scores (never its text); replace them while a controlled response is asked for."""
        record = {"model_id": model, "status": response.status_code, "segments": None, "controlled": False}
        recognitions.append(record)
        if response.status_code != 200:
            return response.content
        payload = response.json()
        segments = payload.get("segments")
        if isinstance(segments, list):
            record["segments"] = [{name: segment.get(name) for name in SCORES} for segment in segments]
            if controlled["count"] > 0 and segments:
                controlled["count"] -= 1
                record["controlled"] = True
                for segment in segments:
                    segment.update(controlled["scores"])
                return json.dumps(payload, ensure_ascii=False).encode()
        return response.content

    async def relay(request: Request):
        kind = KINDS.get(request.url.path)
        if kind and failing[kind] > 0:
            failing[kind] -= 1
            failed[kind] += 1
            return JSONResponse({"detail": "e2e: failed on purpose"}, status_code=503)
        calls[kind or "other"] += 1
        headers = {name: value for name, value in request.headers.items() if name in PASSED_HEADERS}
        body = await request.body()
        target = client
        if kind == "asr" and asr_upstream:
            target = asr_client
            if asr_token:
                headers["authorization"] = f"Bearer {asr_token}"
        upstream_response = await target.request(request.method, request.url.path, params=request.query_params,
                                                 content=body, headers=headers)
        content = upstream_response.content
        if kind == "asr":
            content = recognized(form_field(body, "model_id"), upstream_response)
        return Response(content, status_code=upstream_response.status_code,
                        media_type=upstream_response.headers.get("content-type"))

    @asynccontextmanager
    async def lifespan(_app):
        yield
        await client.aclose()
        if asr_client is not client:
            await asr_client.aclose()

    return Starlette(routes=[
        Route("/__e2e/fail", fail, methods=["POST"]),
        Route("/__e2e/confidence", confidence, methods=["POST"]),
        Route("/__e2e/calls", counts, methods=["GET"]),
        Route("/{path:path}", relay, methods=["GET", "POST"]),
    ], lifespan=lifespan)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--upstream", required=True)
    parser.add_argument("--asr-upstream", help="recognition goes here instead (an isolated gohakka-infra)")
    parser.add_argument("--asr-token-file", help="the --asr-upstream token, read from this file (never printed)")
    args = parser.parse_args()
    asr_token = None
    if args.asr_token_file:
        with open(args.asr_token_file) as file:
            asr_token = file.read().strip()
    uvicorn.run(create_app(args.upstream, args.asr_upstream, asr_token), host="127.0.0.1", port=args.port,
                log_level="warning")


if __name__ == "__main__":
    main()
