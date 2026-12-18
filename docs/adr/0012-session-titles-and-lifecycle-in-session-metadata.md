# Session titles and lifecycle live in hakkaGPT's own `session_metadata` table

hakkaGPT stores session title and lifecycle data in its own `session_metadata` table (`hakkagpt/titles/repository.py`) and never alters AgentScope's `session` table, so AgentScope can keep owning its schema.

- **Title.** After each successful reply, `process` in `hakkagpt/app.py` hands the session to the background scheduler (`hakkagpt/titles/scheduler.py`), which updates the lifecycle and generates a title while the session has none, so the SSE stream never waits for it. The title is generated from the first user message only. The generation core (`hakkagpt/titles/core.py`) takes plain strings and imports no AgentScope types, so it survives a framework change. `set_title_if_empty` writes only when the title is empty: the first writer wins and a title is never overwritten.
- **Lifecycle.** `created_at` and `updated_at` mean the time of a successful reply, not row-write time. `touch_lifecycle` keeps the earliest `created_at`, and `updated_at` only moves forward. Soft delete is `deleted_at IS NOT NULL` (no boolean flag), and deleted sessions are left out of history listings (`hakkagpt/api/history.py`). Old sessions are not backfilled: when a session has no metadata row, the history API falls back to message timestamps at read time.
- **Ownership.** Every write checks `user_id` + `session_id` against the `session` table.

## Consequences

- There is no delete or restore endpoint yet; `deleted_at` is set only by hand.

> **May be revisited by V2.** The V2 architecture now being planned may move titles and lifecycle onto its own session model (for example a session name field) and drop `session_metadata`. Treat this ADR as describing V1.
