# Permanent JWTs for internal callers, revoked only by rotating the key

hakkaGPT is called only by trusted internal services. Global middleware (`add_auth_middleware`, `hakkagpt/auth.py`) protects every route except `/health`, so new endpoints are protected by default.

- Tokens are HS256 JWTs with a required non-empty `sub` and **no `exp`**. They are issued by the CLI (`hakkagpt/cli.py`).
- The key (`FASTAPI_AUTH_KEY`) must be at least 32 bytes.
- Every auth failure returns the same `401 {"detail":"unauthorized"}`.
- We chose this over expiring tokens or OAuth because the callers are a few backend services, and token refresh would add moving parts with no security gain on a trusted network.

## Consequences

- The only way to revoke a token is to rotate the key, which revokes every token at once.
- `sub` identifies the calling service and is unrelated to the request's `user_id`, which is the memory owner. Any token holder can act for, and read the history of, any `user_id`. There are no scopes or roles.
