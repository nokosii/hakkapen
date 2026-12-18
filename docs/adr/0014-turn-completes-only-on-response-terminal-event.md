# A turn is complete only on a response-level terminal event; one turn per session at a time

A client must treat a turn as finished only when it receives the response-level terminal event (response `completed` or `failed`). Message-level or content-level `completed` events are not terminal, and a stream that closes before the terminal event counts as an interrupted turn, not a successful one.

On the server, a session never runs two turns at once: `SessionAgentManager.use()` holds a per-session lock (`hakkagpt/runtime/session_agent_manager.py`). There is no request queueing and no automatic resend. We considered queueing a second request behind the running turn, and letting clients resend automatically after a dropped stream. We rejected both: queued or resent turns interleave writes to the same agent memory, can run the same user message twice, and make it unclear which reply answers which request. The cost is that a client that loses its stream must wait, or stop the turn, before sending again.

The planned recovery work (stopping a running turn, a retryable `SESSION_BUSY` failure, request fingerprints) is tracked in #4 and is not implemented yet.

> **May be revisited by V2.** The V2 architecture now being planned may replace the `/process` SSE protocol, for example with a chat endpoint, a session event stream and an interrupt endpoint, which would change how turns end and how concurrency is enforced.
