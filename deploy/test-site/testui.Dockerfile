# syntax=docker/dockerfile:1
# The SvelteKit test front end (adapter-node). Build context: the repository root (each image's <name>.Dockerfile.dockerignore keeps only what it needs).
# The browser client package @aihakkalab/agent-client (from AIHakkaLab/agent-kits, #36) is installed from the
# packed tarball kept in testui/vendor/, so the image builds without GitHub Packages access or credentials,
# and installs as real files that resolve livekit-client from the front end's own node_modules.
FROM oven/bun:1.3 AS build
WORKDIR /testui
COPY testui/package.json testui/bun.lock ./
COPY testui/vendor/ ./vendor/
RUN bun install --frozen-lockfile
COPY testui/ ./
RUN bun run build

FROM oven/bun:1.3 AS deps
WORKDIR /testui
COPY testui/package.json testui/bun.lock ./
COPY testui/vendor/ ./vendor/
RUN bun install --frozen-lockfile --production

FROM node:22-slim AS runtime
ENV NODE_ENV=production TZ=UTC
WORKDIR /app
COPY --from=deps /testui/node_modules ./node_modules
COPY --from=build /testui/build ./build
COPY --from=build /testui/package.json ./
# The minted-user ledger (#19) lives in a volume mounted here; only the server's user reads it.
RUN mkdir -p /var/lib/hakkagpt-v2/testui && chown node /var/lib/hakkagpt-v2/testui && chmod 700 /var/lib/hakkagpt-v2/testui
USER node
CMD ["node", "build"]
