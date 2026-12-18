# Streaming diagnostics are recorded in three layers aligned by turn

To diagnose hung or truncated streams, `hakkagpt/recording/` records each turn at three layers, written as JSON Lines and linked by `turn_id`:

1. **raw**: the raw upstream model SSE (`transport.py`, an httpx transport wrapper)
2. **msg**: AgentScope message deltas (`msg_stream.py`)
3. **sse**: the final SSE sent to the client (`middleware.py`, an ASGI middleware)

Recording only observes: it changes no behaviour. Writes go through a bounded queue in `writer.py` that drops records when full instead of blocking, and recorder errors are isolated from the request. Files are kept for `stream_record_retention_days` (default 14, `hakkagpt/config.py`; purged by `retention.py`). We chose three layers because a single layer cannot show whether a hang happened upstream, inside AgentScope, or in our own SSE.
