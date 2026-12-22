# syntax=docker/dockerfile:1
FROM oven/bun:1.4.5 AS frontend
WORKDIR /ui
COPY testui/package.json testui/bun.lock ./
COPY testui/vendor ./vendor
RUN bun install --frozen-lockfile
COPY testui/ ./
RUN bun run build

FROM oven/bun:1.4.5 AS dependencies
WORKDIR /ui
COPY testui/package.json testui/bun.lock ./
COPY testui/vendor ./vendor
RUN bun install --frozen-lockfile --production

FROM node:22-bookworm-slim AS node
FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libstdc++6 libatomic1 && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY deploy/render/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY --from=frontend /ui/build /app/testui/build
COPY --from=frontend /ui/package.json /app/testui/package.json
COPY --from=dependencies /ui/node_modules /app/testui/node_modules
COPY service/hakka_service /app/service/hakka_service
COPY scripts/serve_priority_knowledge.py /app/scripts/serve_priority_knowledge.py
COPY deploy/render/start.py /app/deploy/render/start.py
COPY deploy/render/seed /app/deploy/render/seed
COPY deploy/render/hakka /app/deploy/render/hakka
COPY deploy/render/ragflow /app/deploy/render/ragflow
ENV PYTHONUNBUFFERED=1 NODE_ENV=production HOST=0.0.0.0 PORT=10000 HAKKA_DEPLOYMENT_MODE=render HAKKA_DATA_DIR=/var/data/hakkapen
EXPOSE 10000
CMD ["python", "deploy/render/start.py"]
