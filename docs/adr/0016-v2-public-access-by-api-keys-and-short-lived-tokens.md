# V2 is reached with long-lived API keys plus a per-request user ID, and short-lived user tokens

V2 has no login of its own: Terry's product signs users in. Terry's server calls the V2 gateway with a long-lived **API key** and names the user on each request. For browsers, the gateway exchanges an API key for a **short-lived token** bound to one user and to the key that issued it, so the browser can call V2 directly without ever holding the key (V2-AUTH).

- API keys are issued and revoked with a command-line tool. Several keys can be live at once and each is revoked on its own. The database stores only the SHA-256 hash of each key; the key itself is shown once, when issued.
- A request with no key, an unknown key or a revoked key gets 401 with a fixed error code and one sentence, never a path, an internal address or a stack trace. The key is checked before the body: a caller without a valid key gets 401 even for a malformed body.
- Every V2 error, including validation (422), unknown paths (404), wrong methods (405) and failures (5xx), has the same shape `{"error": <fixed code>, "message": <one sentence>}`. FastAPI's default validation detail, which echoes input and field locations, is never returned.
- The user ID a key holder names is trusted: any valid key can act for any user ID. Keys are server-side secrets.
- Short-lived tokens (default 15 minutes, renewable) reach only their user's own sessions and voice passes. "Revoke user" ends that user's tokens, open streams and voice rooms; revoking an API key also ends every token it issued. Token and key state is checked on every request and cached for at most 5 seconds (Spec #7, R1-1).
- The gateway is the only public service. The Agent Service accepts only the internal service token and rejects any request carrying a user-identity header, so a user ID reaches it only through the gateway.
- V1's permanent JWT (ADR-0005) is not carried into V2.

We chose keys plus tokens over keys alone because browsers need direct streaming and voice connections, and proxying every stream through Terry's server would add latency and a second place for streams to break.

## Consequences

- A leaked API key exposes every user until it is revoked; revocation takes effect on the next request.
- A token is random text stored only as its SHA-256, like a key; every validity rule (expiry, issuing key live, issued after the user's latest revocation) is one database query per request, on the database clock. Nothing is cached, which is within the 5-second limit.
- Renewing a token means exchanging the API key again. A token cannot mint another token, so a leaked token still dies at its expiry.
- A token is bound to its user: sending it with a different `X-User-ID` makes it invalid (401).
- Each gateway process re-checks its open streams about every second and ends revoked ones without `final`; it fails closed, ending a stream it could not re-check for 4 seconds. Revocations are also announced to in-process subscribers (`hakka_gateway/revocation.py`), which the voice ticket uses to remove voice rooms; the voice pass check against revocations is built there.
