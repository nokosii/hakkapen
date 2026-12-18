# Feature-first package layout with a single-process session agent cache

The code is grouped by feature under `hakkagpt/` (`agents/`, `api/`, `memory/`, `recording/`, `runtime/`, `titles/`, `tools/`), and the root `app_agent.py` stays a thin entry point because the AgentScope CLI loads a single file. We chose this over a CRUD-style `routers/services/models` split because the app is mostly an agent runtime, and AgentScope's `AgentApp` is already a FastAPI subclass.

Live agents are cached in process memory by `SessionAgentManager` (`hakkagpt/runtime/session_agent_manager.py`), keyed by `(user_id, session_id)`, with one lock per session. Idle entries are closed by the lifespan task (`hakkagpt/runtime/lifespan.py`). Agent state is saved through AgentScope's `JSONSession` on local disk (`hakkagpt/agents/factory.py`). Saving runs in the `finally` of `use()` and is not suppressed, so a failed save fails the request. Losing memory silently was judged worse than a failed request.

## Consequences

- Both the cache and the session files are process-local. Running several workers or instances needs sticky routing by session, or shared coordination that does not exist yet.
