# Admin viewer is read-only, has no login, and is for trusted networks only

The SvelteKit admin viewer (`admin/`) lists users, sessions and messages for support and debugging. It reads Postgres directly through `DATABASE_URL` (`admin/src/lib/server/db.ts`, `db-core.ts`) and does not go through the Python API, so it needs no API token and keeps working when the agent service is down.

- It has no login. It binds to `0.0.0.0:7090` (`admin/vite.config.ts`) and relies on network isolation.
- The code issues only `SELECT` queries. Pointing it at a read-only database role is recommended as a second safeguard.

## Consequences

- Exposing port 7090 outside a trusted network exposes every conversation. Adding authentication is a prerequisite for any wider deployment.
