# Upstream source for the read-only monitoring console

The console (hakkaGPT #16, [ADR-0019](../../../docs/adr/0019-v2-console-reads-through-a-server-held-admin-key.md)) adopts the shell of the official AgentScope web UI example at a fixed revision and keeps it read-only:

- Repository: https://github.com/agentscope-ai/agentscope
- Tag `v2.0.8`, commit `c7d8e31bfd0a2f85e67b6235bd44c09fce259106`
- Path: `examples/web_ui/frontend`
- License: Apache License 2.0, copied unchanged to [`LICENSE`](LICENSE). The upstream repository has no `NOTICE` file at this revision.

It came through Morari's read-only agent console (`ouob-tw/Morari`, `console/`, commit `af529a4b4999d6f80c4ec97b03f5fc62e571e0de`, Morari ADR-0010) and was cut down to what Spec #7 V2-ADMIN keeps: the cross-user session list with its deleted mark, the conversation, and every tool call's input and output. Every file is still checked against the AgentScope original, never against Morari.

## Files

- [`manifest.json`](manifest.json) records the source above (`source`, and `source.via` for the Morari copy) and lists every upstream file: its local path, upstream path, the SHA-256 of the upstream original and whether it is `unmodified`, `patched` or `reference` (class-token source only, not compiled), with the reason for each patch.
- `original/` holds the upstream originals byte-for-byte.
- `patches/` holds the saved unified diff for each patched file. A patched local file must equal its original with this diff applied.

`bun run contract:check` (`scripts/console-contract.ts`) enforces this: drift from an original or its diff, a class token upstream never used, a new arbitrary value, inline styles, media or SVG in local files, unregistered style imports, and floating dependency versions all fail. After an intended change, `bun scripts/write-upstream-patches.ts` records the hashes and regenerates the diffs; every regenerated diff must be reviewed.

## What is adopted

- The official layout: the icon rail (Chat and the language switch only), the session list sidebar, the chat viewport, the message bubble with its tool-call group and the generic tool renderer, and the UI primitives they use.
- Removed rather than disabled: every write, execute and live feature (message input, send, stop, create, rename, delete, tool confirmation, model and permission controls, SSE and running marks), remembered state in cookies or storage, raw HTML, Markdown plugins, remote media and non-http(s) links.
- Not adopted (kept only as `reference` for class tokens): the dedicated Bash, Read, Write, Edit, Glob, Grep and TaskCreate renderers, the panel dock and its plan, permission and team panels, the agent picker and settings dialog, and the credential page. Morari's latency, voice, member, dispatch and debug panels are not adopted either.

## Local code

`src/console/` holds the hakkaGPT integration, using only class tokens that already occur in `original/`:

- `api.ts`: the only network access, three fixed GET reads of the console's own server (`api/sessions`, `api/sessions/{id}`, `api/sessions/{id}/messages`). The page holds no credential; the server holds the administrator key.
- `useConsole.ts`: the session list and the open conversation, in memory only; nothing polls, a manual refresh reads again.
- The user filter, the deleted mark and deletion time, the per-message details (usage, status and times, stored error or interruption beside the user-side text, raw data as YAML with 複製 JSON), and Taiwan time for every shown time.
- `src/i18n/zh-hant.ts`: Traditional Chinese for the official UI strings (the official `zh` resource is Simplified).
