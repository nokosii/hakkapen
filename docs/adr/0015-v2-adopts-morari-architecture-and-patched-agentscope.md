# V2 adopts the Morari Agent architecture on the patched AgentScope 2.0.8+morari.1

V2 replaces V1's single `POST /process` process (AgentScope 1.x, ADR-0001) with the architecture Morari already runs: an internal **Agent Service** that owns AgentScope and a **Coordinator**, a public **gateway** that authenticates callers and relays to the Agent Service, and a LiveKit **voice worker** that sends recognised speech to the same Agent Service. Text and voice share one assistant and one session history.

- **Base**: the committed source archive `agentscope-2.0.8+morari.1` (upstream `c7d8e31bfd0a2f85e67b6235bd44c09fce259106` plus Morari's five patches: pre-inbox delivery hook, execution lifecycle hooks, result retention, controlled tool lifetime, failure evidence), its build script and its SHA-256 lock, copied unchanged from Morari. No upgrade and no patch change in this port; upgrading to a newer AgentScope is a separate ticket after V2 launches, for Morari and hakkaGPT together.
- **Separate dependency locks**: the Agent Service (with the gateway) and the voice worker each have their own `pyproject.toml` and `uv.lock`, for Morari ADR-0002's reason: LiveKit's exact `json-repair` pin has no common solution with the patched AgentScope.
- **Coordinator semantics** come from Morari: one run per session at a time, durable acceptance before execution, a request ID that is accepted once (a resend reads the same request), outcomes recorded only from the native terminal receipt. PostgreSQL is the only durable store, with V2's own Alembic chain; Redis carries locks and live delivery only.
- **One main assistant per user**: the assistant (agent) ID is `leader-` + SHA-256 of the verified user ID (Morari ADR-0007); a caller can never choose it.
- **Layout**: V2 lives under `v2/` beside V1's `hakkagpt/` in the same repository. V1 and its production site stay unchanged until the user approves the switch (V2-COEXIST).
- Morari's timer tools, quick commands, long-term memory, per-user sandboxes and team members are not ported (V2-EXTRAS).

We chose to port a working architecture rather than redesign on AgentScope 2.0.12: Morari's patches and Coordinator have already been exercised in production, and a rewrite would re-open problems Morari has solved (queueing, interruption, restart recovery).

## Consequences

- hakkaGPT now carries a maintained AgentScope fork. Any change to the archive goes through the build script and the archive's hash lock; never edit the installed package.
- V1 code is not shared with V2. Ported Morari code drops its business features rather than keeping them disabled.
