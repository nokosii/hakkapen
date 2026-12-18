"""Revoking a test-site login ends that device's V2 access (#19 acceptance; Spec #7 R1-1).

Device A logs in, exchanges a V2 token for a fresh simulated user, opens a text stream, joins a voice room
and keeps a second, unused voice pass. Device B then revokes A from the device list. Checked: the stream ends
within 5 s, the room is gone within 10 s, the token answers 401, the unused pass is refused when used, and
A's next page request goes to the login page. Spends one model turn (cut short) and one voice join.

    uv run --no-project --with httpx --with livekit --with livekit-api python -I guard-revocation-check.py

Env: SITE_URL (https://localhost:25400), GUARD_PASSWORD, GUARD_TOTP_SECRET, FORWARDED_FOR (optional: the
Taiwan address to claim when the site trusts this host as its outer proxy), LIVEKIT_DIRECT_URL (ws://<the
LiveKit container>:7880: this script joins without the entry's self-signed TLS), LIVEKIT_API_KEY,
LIVEKIT_API_SECRET, RESTART_BEFORE_REVOKE (optional shell command, e.g. restarting the test front end's
container, run after the token is minted). Prints one JSON line per check; exit 1 when any fails.
"""
import asyncio
import base64
import hmac
import json
import os
import secrets
import struct
import sys
import time
import uuid

import httpx
from livekit import api, rtc

SITE = os.environ.get("SITE_URL", "https://localhost:25400")
ORIGIN = SITE.rstrip("/")
PROMPT = "請用華語寫一篇大約一千五百字的文章，分十段介紹客家擂茶的歷史、材料、做法與文化意義。"
results: list[dict] = []


def report(check: str, ok: bool, **facts) -> None:
    line = {"check": check, "ok": ok, **facts}
    results.append(line)
    print(json.dumps(line, ensure_ascii=False), flush=True)


def totp(secret: str, at: float) -> str:
    key = base64.b32decode(secret.upper() + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", int(at // 30)), "sha1").digest()
    offset = mac[-1] & 15
    return str((struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % 1_000_000).zfill(6)


def device(name: str) -> httpx.AsyncClient:
    headers = {"Origin": ORIGIN, "User-Agent": f"revocation-check/{name}"}
    if os.environ.get("FORWARDED_FOR"):
        headers["X-Forwarded-For"] = os.environ["FORWARDED_FOR"]
    return httpx.AsyncClient(base_url=SITE, verify=False, headers=headers, timeout=30)


async def log_in(client: httpx.AsyncClient) -> str:
    """Password then TOTP, on a fresh 30-second step (a code logs in only once)."""
    await asyncio.sleep(30 - time.time() % 30 + 1)
    first = await client.post("/guard/api/login", json={"password": os.environ["GUARD_PASSWORD"]})
    first.raise_for_status()
    second = await client.post("/guard/api/login/totp", json={"code": totp(os.environ["GUARD_TOTP_SECRET"], time.time())})
    second.raise_for_status()
    return (await client.get("/guard/api/me")).json()["device"]


async def main() -> int:
    a, b = device("A"), device("B")
    lk = api.LiveKitAPI(os.environ["LIVEKIT_DIRECT_URL"].replace("ws://", "http://"),
                        os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
    device_a = await log_in(a)
    await log_in(b)
    user = f"rv-{secrets.token_hex(4)}"
    minted = await a.post("/testui/token", json={"user_id": user})
    minted.raise_for_status()
    bearer = {"Authorization": f"Bearer {minted.json()['token']}"}
    session = (await a.post("/api/v2/assistant/sessions", headers=bearer, json={})).json()["session_id"]

    # Voice: join one room with the first pass; keep the second unused.
    passes = []
    for _ in range(2):
        issued = await a.post("/api/v2/assistant/voice/pass", headers=bearer, json={"session_id": session})
        issued.raise_for_status()
        passes.append(issued.json())
    room = rtc.Room()
    room_left = asyncio.get_running_loop().create_future()
    room.on("disconnected", lambda reason: room_left.done() or room_left.set_result((time.monotonic(), str(reason))))
    await room.connect(os.environ["LIVEKIT_DIRECT_URL"], passes[0]["token"])
    for _ in range(60):  # the voice worker admits the participant and joins
        if room.remote_participants:
            break
        await asyncio.sleep(0.5)
    report("voice_room_joined", bool(room.remote_participants), room=passes[0]["room"],
           others=len(room.remote_participants))

    # Text: a long answer, so the stream is still open when the login is revoked.
    first_event = asyncio.Event()
    stream_end: dict = {}

    async def follow():
        body = {"request_id": str(uuid.uuid4()), "session_id": session, "text": PROMPT}
        try:
            async with a.stream("POST", "/api/v2/assistant/text/stream", headers=bearer, json=body, timeout=None) as reply:
                async for line in reply.aiter_lines():
                    if line.startswith("event: event"):
                        first_event.set()
                    if line.startswith("event: final"):
                        stream_end["final"] = True
        except httpx.HTTPError as failure:
            stream_end["error"] = type(failure).__name__
        stream_end["at"] = time.monotonic()
        first_event.set()

    streaming = asyncio.create_task(follow())
    await asyncio.wait_for(first_event.wait(), 60)
    report("stream_open", "at" not in stream_end)

    if os.environ.get("RESTART_BEFORE_REVOKE"):
        # The test front end restarts between minting and revoking: its ledger must survive.
        restart = await asyncio.create_subprocess_shell(os.environ["RESTART_BEFORE_REVOKE"])
        report("front_end_restarted", await restart.wait() == 0)
        for _ in range(60):
            if (await b.get("/guard/api/me")).status_code == 200 and (await b.get("/", follow_redirects=False)).status_code == 200:
                break
            await asyncio.sleep(1)

    # B revokes A.
    revoked_at = time.monotonic()
    answer = await b.post(f"/guard/api/devices/{device_a}/revoke", json={})
    report("device_revoked", answer.status_code == 200, status=answer.status_code,
           seconds=round(time.monotonic() - revoked_at, 2))

    await asyncio.wait_for(streaming, 30)
    took = stream_end["at"] - revoked_at
    report("stream_closed_within_5s", took <= 5 and not stream_end.get("final"), seconds=round(took, 2),
           ended_by_final=bool(stream_end.get("final")))

    gone = None
    while time.monotonic() - revoked_at < 20:
        rooms = await lk.room.list_rooms(api.ListRoomsRequest(names=[passes[0]["room"]]))
        if not rooms.rooms:
            gone = time.monotonic() - revoked_at
            break
        await asyncio.sleep(0.25)
    report("room_removed_within_10s", gone is not None and gone <= 10, seconds=gone and round(gone, 2))
    if room_left.done():
        report("participant_disconnected", True, seconds=round(room_left.result()[0] - revoked_at, 2),
               reason=room_left.result()[1])

    after = await a.get("/api/v2/assistant/sessions", headers=bearer)
    report("token_401", after.status_code == 401, status=after.status_code, body=after.json())

    page = await a.get("/", follow_redirects=False)
    data = await a.post("/testui/token", json={"user_id": user})
    report("login_required_next", page.status_code == 303 and data.status_code == 401,
           page=page.status_code, location=page.headers.get("location"), token_route=data.status_code)

    unused = rtc.Room()
    unused_left = asyncio.get_running_loop().create_future()
    unused.on("disconnected", lambda reason: unused_left.done() or unused_left.set_result((time.monotonic(), str(reason))))
    joined_at = time.monotonic()
    try:
        await unused.connect(os.environ["LIVEKIT_DIRECT_URL"], passes[1]["token"])
        connected = True
    except Exception as failure:  # refused at connect also counts as refused
        connected, unused_left = False, None
        report("unused_pass_refused", True, at="connect", error=type(failure).__name__)
    if connected:
        try:
            ended, reason = await asyncio.wait_for(unused_left, 30)
            report("unused_pass_refused", True, at="removed", seconds=round(ended - joined_at, 2), reason=reason)
        except TimeoutError:
            report("unused_pass_refused", False, at="still in the room after 30 s")
            await unused.disconnect()

    await room.disconnect()
    await lk.aclose()
    await a.aclose()
    await b.aclose()
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
