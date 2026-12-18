# syntax=docker/dockerfile:1
# One image for the Agent Service, the gateway, the console server, the login guard and the migrations
# (all of service/, one lock), with the built read-only console page.
# Build context: the repository root (each image's <name>.Dockerfile.dockerignore keeps only what it needs).

FROM oven/bun:1.3 AS console
WORKDIR /console
COPY console/package.json console/bun.lock ./
RUN bun install --frozen-lockfile
COPY console/ ./
RUN bun run build

FROM python:3.13-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.9.13 /uv /usr/local/bin/uv
WORKDIR /app/service
ENV UV_PROJECT_ENVIRONMENT=/app/.venv UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY service/pyproject.toml service/uv.lock ./
COPY service/vendor/ ./vendor/
RUN uv sync --locked --no-dev --no-install-project
COPY service/ ./
RUN uv sync --locked --no-dev --no-editable

FROM python:3.13-slim AS runtime
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 TZ=UTC
WORKDIR /app/service
COPY --from=builder /app/.venv /app/.venv
COPY service/alembic.ini ./alembic.ini
COPY service/alembic/ ./alembic/
COPY --from=console /console/build /app/console
RUN useradd --system --uid 10001 --create-home hakka \
    && mkdir -p /var/lib/hakkagpt-v2/workspaces /var/lib/hakkagpt-v2/guard \
    && chown hakka /var/lib/hakkagpt-v2/workspaces /var/lib/hakkagpt-v2/guard \
    && chmod 700 /var/lib/hakkagpt-v2/guard
USER hakka
