# V2 test front end

SvelteKit page for testing V2 by text and voice: switch the simulated user ID, create and switch sessions,
chat with streaming, queue, promote, stop with a confirmed result, recover after a disconnect, and read
history. Voice mode (below the queue): choose 華語, 客語, 英語 or 自動, join a LiveKit room with the
microphone, see what was heard and the reply as it is spoken (a Hakka reply unit by unit, 此段為華語 marked),
interrupt by speaking, change the language mid-call, see voice errors, and type at any time in the same
session. All protocol logic is in the browser client package
[`@aihakkalab/agent-client`](https://github.com/AIHakkaLab/agent-kits/tree/main/packages/agent-client) (source in AIHakkaLab/agent-kits `packages/agent-client`, the same
package integrators install; only `livekit-client` and standard Web APIs, hakkaGPT's protocol names by
default); the Svelte files only render its state. `livekit-client` is pinned here too, so the app stays on the
version its tests ran with.

The app installs the package from the packed tarball in `vendor/` (`file:vendor/aihakkalab-agent-client-<version>.tgz`,
its SHA-512 in `bun.lock`, which bun itself does not check for a local tarball, so `src/vendor.test.ts` does), not from GitHub Packages: the test site's Docker image then builds with no
GitHub access or token, the same way `service/vendor/` and `voice/vendor/` hold agent-kits' Python wheels. A
`file:` link to an agent-kits checkout would not work there, because the image's build context keeps only `testui/` (`deploy/test-site/testui.Dockerfile.dockerignore`).
To take a newer version, check out agent-kits at its `agent-client-v<version>` tag and run
`make v2-testui-client-sync AGENT_KITS=/path/to/agent-kits` (`scripts/client-sync.sh`: refuses a checkout with
uncommitted package changes or off the tag unless `ALLOW_UNTAGGED=1`, tests and packs the package, then
replaces the tarball and refreshes `package.json` and `bun.lock`), then commit the three together.

## How it holds credentials

- The server side reads `HAKKA_TESTUI_API_KEY` (a key from `python -m hakka_gateway.cli issue --name testui`)
  and `HAKKA_TESTUI_GATEWAY_URL` from its environment. Neither reaches browser code.
- The browser asks `POST /testui/token {user_id}` for a short-lived token of a simulated user; the server
  exchanges the key for it (`src/lib/server/tokens.ts`).
- Each browser gets a login-session cookie (`hakka_testui_login`; the test-site login of #19 will replace
  it). The server records, per login session, every simulated user ID it minted tokens for
  (`src/lib/server/minted-users.ts`), so logging that session out can revoke exactly those users.
- Voice passes come from `POST /api/v2/assistant/voice/pass` with the same user token; the page then talks
  to LiveKit directly (the pass's `url`). The gateway needs its `HAKKAGPT_GATEWAY_LIVEKIT_*` settings and a
  running voice worker (the root `README.md`, Voice).
- `/api/v2/assistant/*` on this app is passed through to the gateway with only the browser's token, body and
  content headers (`src/lib/server/proxy.ts`). Behind the test site's front proxy, which routes that path to
  the gateway itself, set `HAKKA_TESTUI_PROXY=0`.

## Run

```bash
cd testui
bun install --frozen-lockfile
bun run build
HAKKA_TESTUI_GATEWAY_URL=http://127.0.0.1:8040 HAKKA_TESTUI_API_KEY=<key> PORT=3000 node build
```

`bun run dev` works the same with the two variables set. Simulated user and session are kept in the URL
(`?user=&session=`), so a reload reopens the session and resumes a running answer.

## Tests

```bash
make v2-testui-test        # bun test: the server routes
make v2-testui-e2e         # Chromium at 1440px and 390px against a real local V2 backend
make v2-testui-voice-e2e   # voice mode against a real local V2 with LiveKit and the voice worker (spends quota)
```

`e2e/run.sh` starts a disposable PostgreSQL and Redis, migrates, runs the real Agent Service with a scripted
model that streams slowly (`e2e/scripted_service.py`; everything else is real), the real gateway, issues a
fresh API key, builds and starts this app, and runs `e2e/text-flow.e2e.ts`. Each step is screenshotted in
light and dark (`TESTUI_SHOTS_DIR`, default `test-results/shots`), and each screenshot also checks: no
horizontal scroll, all text at least 16px, every control at least 44×44px, no text cut off sideways. The
test also checks that the API key appears in no request or response of the browser. Parallel worktrees set
`V2_TESTUI_E2E_PROJECT` and `V2_TESTUI_E2E_PORT_BASE` (three consecutive loopback ports, default 25261).

The scripted model streams until cancelled when a message contains 第一題 or 很長: those are the ones the test
promotes past or stops, so they are still running when it clicks, however loaded the host is.

`TESTUI_E2E_VOICE=1 e2e/run.sh` (`make v2-testui-voice-e2e`) adds a disposable LiveKit server, the real voice
worker with xAI speech, gohakka-infra recognition and Hakka speech, the real language identification models,
and gohakka Pro for Hakka replies (keys from `HAKKAGPT_V2_E2E_ENV_FILE`, default `.env.v2-e2e`; never
printed). Chromium's fake microphone plays real speech clips (`e2e/voice-helpers.ts`; `e2e/clips` was made
with `e2e/make_clips.py`), once each time the microphone opens: `e2e/voice-zh.e2e.ts` (a Mandarin turn, 停 and
a new question over playing replies, typing while answering), `e2e/voice-hak.e2e.ts` (a Hakka turn with one
unit's translation failing on purpose, a language change by RPC, Hakka speech failing) and
`e2e/voice-mobile.e2e.ts` (390px: a turn, recovery after a recognition error and after a lost connection).
Recognition and Hakka speech go through `e2e/gohakka_relay.py`, which the tests tell to fail requests on
purpose and which counts what reached gohakka-infra (printed at the end). Each step is screenshotted at 1440
and 390, light and dark, and checked for the layout bounds above plus: the voice state visible, captions and
controls neither cut off nor overlapping, the 此段為華語 label visible. One run spends about 8 recognitions,
8 xAI replies, 8 gohakka Pro and 4 Hakka speech calls. It uses eight ports from `V2_TESTUI_E2E_PORT_BASE`.

`TESTUI_E2E_RAW_LEVEL=1 e2e/run.sh` runs `e2e/raw-level.e2e.ts` on the same voice stack instead (#46: "too quiet"
judged on the microphone's own level). Each clip gets its own browser, session and room, so the relay's count
of recognition requests belongs to that clip: whispers at −64 dBFS, noises at −55 dBFS (`e2e/raw-level-clips.ts`
scales them by the loudest 32 ms window, as the worker's gate measures), then speech, 停 over a reply, English
and Hakka. The worker takes `HAKKAGPT_VOICE_RAW_LEVEL` from the caller's environment. `TESTUI_RAW_LEVEL_EXPECT=raw`
asserts the new behaviour (no request and no text for the whispers and noises; the run also fails when the
worker accepted no microphone report) and needs `HAKKAGPT_VOICE_RAW_LEVEL=true` and `@aihakkalab/agent-client`
0.2.0 or later in this app: until 0.2.0 is released, pack it in a scratch copy of the repository with
`ALLOW_UNTAGGED=1 scripts/client-sync.sh <agent-kits checkout>` and run there. `before` (default) only
asserts that speech is recognised and records the rest; `TESTUI_RAW_LEVEL_SET=gate` runs only the whispers,
noises and one question. Results per clip go to `test-results/raw-level/<TESTUI_RAW_LEVEL_LABEL>.json`, to
compare runs (raw level off, a client that never reports, the worker before #46). `HAKKAGPT_V2_E2E_ENV_FILE=-`
takes the keys from the environment, for a loader that injects them without a file. A full `raw` run spends
about 6 recognitions and 5 xAI replies; a `before` run against the worker before #46 about 11 and 9.

`TESTUI_E2E_KIT_RULES=1 e2e/run.sh` runs `e2e/kit-rules.e2e.ts` on the same voice stack (#47: the recognition rules
of the 0.5 kits). The worker takes `HAKKAGPT_VOICE_RAW_LEVEL`, `_REUSE_LAST_LANGUAGE`, `_CONFIDENCE_DROP` and
`_NOISE_THRESHOLD` from the caller's environment; `TESTUI_KIT_RULES_EXPECT=on` (the three on, raw level on,
agent-client 0.2.0 or later as for `raw` above) or `off` (the three off) says what it asserts, and
`TESTUI_KIT_RULES_ONLY=<regex>` picks cases. Cases: a steady MUSAN noise then Mandarin at −45 dBFS on one track
(`h-musan13.wav` and `h-musan06.wav` of the Morari-work#524 bench set, not in this repository; `TESTUI_NOISE_DIR` names their directory and is required), Mandarin at −45 dBFS on
joining, 停 over a reply, manual and `auto` Mandarin, English and Hakka, an identification timeout after a Hakka
utterance, and a low-confidence answer. The timeout is made by a test double: run.sh puts `e2e/lid_double` on the
worker's `PYTHONPATH`, and its `sitecustomize.py` makes each identification wait past the kit's limit while the file
`TESTUI_LID_SLOW_FILE` says `slow` (the test writes it between the two utterances); identification and recognition
stay real. The low-confidence answer is controlled: the relay replaces the scores of the next real recognition
answer (`POST /__e2e/confidence`). Recognition needs a gohakka-infra that returns `segments`:
`TESTUI_ASR_UPSTREAM` and `TESTUI_ASR_TOKEN_FILE` send it to such a stack while Hakka speech still goes to
`GOHAKKA_ASR_URL`. The relay's `/__e2e/calls` lists each answer's model and scores (never the text); results go to
`test-results/kit-rules/<TESTUI_KIT_RULES_LABEL>.json` and run.sh prints the worker's `low_confidence` drops and
reused languages. Only replies to a message holding 明天 are long, so an `on` run spends about 13 recognitions,
12 xAI replies and 4 gohakka Pro and Hakka speech calls each; an `off` run about 9, 11, 1 and 1.

Design values: [`DESIGN.md`](DESIGN.md).

## HakkaGPT redesigned interface

The home screen offers four editable starter prompts, with a green and warm-white theme,
responsive cards and a mobile session drawer. Text streaming, history, queue and voice still
use the vendored V2 agent-client package. Starter prompts create a session and fill the composer;
the user sends the message explicitly.

The default gateway is https://hakkagpt.ouob.net. Copy .env.example to .env and set the
server-only API key before running bun run dev. Never place credentials in PUBLIC_ variables.
For a built server, inject these environment variables when starting node build.

With the dev server on port 5173, run node scripts/redesign-smoke.mjs for a live API smoke
test (requires installed Microsoft Edge). It creates an isolated test user/session and sends
one short message, checks the reply and reload history, fills a starter prompt, and checks
mobile overflow, drawer and dark-mode screenshots under test-results/redesign/.
The full voice end-to-end suite remains a separate test requiring LiveKit and microphone fixtures.

### Passage reading

Assistant prose hides asterisk markers and offers on-demand Hakka reading with a 四縣/海陸
selector. Explicit Mandarin fallback units have no Hakka reading button. Only units explicitly marked language=hak without a Mandarin fallback label show reading controls.
Mandarin, unlabelled prose, and user messages have no reading controls. Long text is split
into 250-code-point speech requests. Playback can be stopped, changing sessions cancels it, and
starting another passage stops the previous one.

Set server-only GOHAKKA_TOKEN for POST /testui/speech. The route calls the documented GoHakka
/v3/pro/audio/speech endpoint with sourceCode=hak and Huffy (ov-default-selaie-kiwi), returns
only audio, validates length/dialect and hides upstream errors. It uses the existing test-site
guard; deploy behind that guard, as with token exchange. A dedicated GOHAKKA_TTS_TOKEN takes precedence over GOHAKKA_TOKEN. The latest
provided credential passed live synthesis and browser playback testing. Credentials
remain server-only and are never included in reports or client assets.

node scripts/reading-smoke.mjs tests star removal, the reading request, playback/stop using a
known WAV fixture, error feedback and reloaded/mobile controls. It uses mixed-language history fixtures;
fixture playback is not a test of synthesized Hakka pronunciation.

### Ordered sources and meaning lookup

For the idiom-dictionary-only local prototype, open /knowledge (sidebar: 優先知識庫試查).
See ../docs/local-priority-knowledge.md for building and starting its loopback
search service. This page uses the imported original source files. Set
HAKKA_TESTUI_LOCAL_CHAT_URL=http://127.0.0.1:8051 to route the main conversation
to the same local V2-compatible service, with durable local history and ordered
knowledge -> translation -> web fallback. The local mode is indicated in the chat header.
Only 徐兆泉客語熟語典 remains in the active source index. Main-chat results show a bold 客語詞彙 field and a separate 解釋 field. Original files for removed sources remain unchanged.

The backend prioritizes RAG → translation → web. It stops when evidence suffices.
RAG retrieval expands Mandarin meaning questions into focused meaning searches and,
for user-approved correspondences, alternative headword searches (up to three calls).
Original dataset/document filter parameters are preserved. Alias knowledge never
becomes a fabricated retrieval hit: source snippets must come from actual tool output.
Configure RAGFLOW_MCP_URL/RAGFLOW_API_KEY on the backend and deploy it with the UI.

The main conversation displays direct answers without reference/source panels, tool cards, choices or ratings. Source evidence stays in stored records for diagnostics. The separate /knowledge inspection page retains source excerpts. POST /testui/feedback
returns 410 and does not save data. Previously saved feedback is preserved.
node scripts/rag-sources-smoke.mjs checks read-only excerpts, absence of review
controls, disabled feedback writes, mobile layout and star removal using fixture
sources, not a live RAG server. Screenshots are in test-results/rag-sources/.

### HakkaGPT API fallbacks

The local main-chat service reuses HAKKA_TESTUI_GATEWAY_URL and HAKKA_TESTUI_API_KEY
for translation and web fallback, loaded using --fallback-env testui/.env. It
calls the remote assistant in separate stages and verifies remote tool records.
node scripts/hakkagpt-fallbacks-smoke.mjs tests real API responses and the main UI.
The source report includes remote session identifiers and executed tool names,
never API keys. See ../docs/local-priority-knowledge.md for the adapter's audit
limitations and detailed local setup.

node scripts/speech-live-smoke.mjs verifies real GoHakka synthesis and browser playback;
node scripts/speech-auth-smoke.mjs verifies the authorization-error UI using a fixture response.
