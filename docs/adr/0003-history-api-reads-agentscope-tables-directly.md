# History API reads AgentScope's memory tables directly

The conversation history API (`hakkagpt/api/history.py`) reads AgentScope's `users`, `session`, `message` and `message_mark` tables through read-only SQLAlchemy Core `Table` mirrors, joined with hakkaGPT's own `session_metadata` table for titles and lifecycle (see ADR 0012). It reuses the factory's engine. It does not import AgentScope's private ORM module or declare a second ORM base, so an AgentScope upgrade can only break us at the column level, and the tests catch that.

- At startup, `ensure_history_indexes` adds `CREATE INDEX IF NOT EXISTS hakkagpt_message_session_index ON message (session_id, "index")`. It skips this when the `message` table does not exist yet, because AgentScope creates its tables lazily.
- Asking for another user's session returns 404, not 403, so session ids cannot be probed.
- The session list uses offset paging and messages use cursor paging (`before_index`). The asymmetry is deliberate: messages are append-only and long.

## Consequences

- The index is created without `CONCURRENTLY`. That is fine at the current table size and should be revisited if the `message` table grows large.
