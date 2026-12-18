.PHONY: v2-test v2-integration v2-console-test \
	v2-console-e2e v2-e2e v2-testui-client-sync v2-testui-test v2-testui-e2e v2-testui-voice-e2e v2-voice-test v2-voice-integration v2-voice-e2e \
	v2-site-up v2-site-down v2-site-status v2-site-acceptance

# --- V2 (ADR-0015) ---
# V2 unit tests: the Agent Service and gateway project, its own lock.
v2-test:
	cd service && uv run --locked pytest -q

# V2 integration tests: disposable PostgreSQL and Redis (compose.integration.yml),
# removed afterwards. Parallel worktrees set V2_INTEGRATION_PROJECT=hakkagpt_v2_integration_<task>.
v2-integration:
	scripts/integration.sh

# V2 read-only console (console/): provenance contract, types, unit tests, build, bundle scan.
v2-console-test:
	cd console && bun install --frozen-lockfile && bun run contract:check && bun run test:unit && bun run build && bun run bundle:check

# V2 read-only console in a real browser on a disposable stack (scripted model; nothing outside).
# Parallel worktrees set V2_CONSOLE_E2E_PROJECT (not V2_INTEGRATION_PROJECT, which v2-integration uses). CONSOLE_E2E_SHOTS=<dir> saves screenshots.
v2-console-e2e: v2-console-test
	console/tests/e2e/run.sh

# V2 real-service tests (OpenRouter, gohakka Pro, search providers, RAGFlow): spend real
# quota. Keys from the git-ignored env file HAKKAGPT_V2_E2E_ENV_FILE (default .env.v2-e2e).
v2-e2e:
	scripts/e2e.sh

# V2 voice worker (voice/, its own lock): unit tests.
v2-voice-test:
	cd voice && uv run --locked pytest -q

# V2 voice worker on a disposable LiveKit, PostgreSQL and Redis, with the Agent Service and
# the gateway as processes; all removed afterwards. Parallel worktrees set V2_INTEGRATION_PROJECT
# and may set V2_VOICE_LIVEKIT_PORT (LiveKit uses it and the next two ports on loopback).
v2-voice-integration:
	scripts/voice-integration.sh

# V2 voice against the real speech services (xAI synthesis, gohakka-infra recognition): spends
# real quota. Keys from the git-ignored env file HAKKAGPT_V2_E2E_ENV_FILE (default .env.v2-e2e).
v2-voice-e2e:
	scripts/voice-e2e.sh

# The browser client @aihakkalab/agent-client lives in AIHakkaLab/agent-kits (packages/agent-client, #36); the
# test front end installs its packed tarball from testui/vendor/. Replace that tarball with a newer packed
# one: make v2-testui-client-sync AGENT_KITS=/path/to/agent-kits (checked out at the release tag).
v2-testui-client-sync:
	testui/scripts/client-sync.sh "$(AGENT_KITS)"

# V2 test front end (testui/): the server routes.
v2-testui-test:
	cd testui && bun install --frozen-lockfile && bunx svelte-kit sync && bun test src

# V2 test front end in Chromium at 1440px and 390px against a real local V2 backend
# (disposable PostgreSQL and Redis, Agent Service with a scripted model, gateway),
# removed afterwards. Parallel worktrees set V2_TESTUI_E2E_PROJECT and V2_TESTUI_E2E_PORT_BASE.
v2-testui-e2e:
	cd testui && bun install --frozen-lockfile && ./e2e/run.sh

# V2 test front end voice mode in Chromium with a fake microphone against a real local V2 with LiveKit and
# the voice worker: real xAI, gohakka-infra and gohakka Pro (spends quota; keys from .env.v2-e2e).
v2-testui-voice-e2e:
	cd testui && bun install --frozen-lockfile && TESTUI_E2E_VOICE=1 ./e2e/run.sh

# --- V2 test site on this host (#17, deploy/test-site/README.md) ---
# Compose project hakkagpt-v2-test; HTTPS entry https://localhost:25400 (loopback only). First time:
# deploy/test-site/site.sh create-db && deploy/test-site/site.sh init.
v2-site-up:
	deploy/test-site/site.sh up

v2-site-down:
	deploy/test-site/site.sh down

v2-site-status:
	deploy/test-site/site.sh status

# Playwright on the running site with the real services (spends quota).
v2-site-acceptance:
	cd testui && bun install --frozen-lockfile && ../deploy/test-site/acceptance.sh
