# Ragflow MCP is optional and connects with a bounded timeout

The Ragflow MCP knowledge-base tools are optional. `AgentFactory._maybe_connect_ragflow` (`hakkagpt/agents/factory.py`) skips Ragflow when its key or URL is empty. It wraps `connect()` in `asyncio.wait_for` with `ragflow_connect_timeout_seconds` (default 5 s, `hakkagpt/config.py`). On a timeout or any other error, it logs a warning and builds the agent without Ragflow tools. We did this because the MCP `streamable_http` connect hangs instead of failing when the host is unreachable, which used to hang the whole request.

## Consequences

- There is no retry and no reconnect per request. A cached session stays without Ragflow until the session is closed and rebuilt.
- `CancelledError` is deliberately not caught.
