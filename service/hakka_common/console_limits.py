"""Bounds of the read-only console reads (#16), shared by the Agent Service, the gateway and the console server."""

SESSIONS_MAX = 500        # sessions per list answer
SESSIONS_DEFAULT = 200
MESSAGES_MAX = 100        # messages per history page
MESSAGES_DEFAULT = 50
CURSOR_MAX_LENGTH = 2048  # an opaque history cursor
