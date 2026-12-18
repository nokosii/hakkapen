# syntax=docker/dockerfile:1
# The LiveKit voice worker (voice/, its own lock). Build context: the repository root (each image's <name>.Dockerfile.dockerignore keeps only what it needs).
FROM python:3.13-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.9.13 /uv /usr/local/bin/uv
WORKDIR /app/voice
ENV UV_PROJECT_ENVIRONMENT=/app/.venv UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY voice/pyproject.toml voice/uv.lock ./
# voice-agent-kit and gohakka-kit wheels (#30): path sources, so no GitHub access.
COPY voice/vendor/ ./vendor/
RUN uv sync --locked --no-dev --no-install-project
COPY voice/ ./
RUN uv sync --locked --no-dev --no-editable

FROM python:3.13-slim AS runtime
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 TZ=UTC HF_HUB_DISABLE_TELEMETRY=1
WORKDIR /app/voice
COPY --from=builder /app/.venv /app/.venv
RUN useradd --system --uid 10001 --create-home hakka \
    && mkdir -p /var/lib/hakkagpt-v2/language-id/models && chown -R hakka /var/lib/hakkagpt-v2
USER hakka
CMD ["python", "-m", "hakka_voice.agent", "start", "--log-level", "INFO"]
