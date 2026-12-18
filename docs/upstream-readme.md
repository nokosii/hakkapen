# hakkaGPT V2

V2 is the Morari Agent architecture ported to hakkaGPT ([ADR-0015](docs/adr/0015-v2-adopts-morari-architecture-and-patched-agentscope.md)). It is the only application in this repository: V1 was retired on 2026-12-08 and V2 moved from `v2/` to the root ([ADR-0022](docs/adr/0022-v1-retired-and-v2-at-the-repository-root.md)). Names that say `v2` (the `make v2-*` targets, `HAKKAGPT_V2_*` settings, the compose project `hakkagpt-v2-test`, `/api/v2/`) keep it.

## Layout

| Path | What it is |
| --- | --- |
| `service/` | One Python project (`pyproject.toml`, `uv.lock`) with two processes: the internal **Agent Service** (`hakka_service`) and the public **gateway** (`hakka_gateway`), plus what both share (`hakka_common`: error shape, JSON logs, env files), and the test site's login (`hakka_guard`, #19; see [deploy/test-site/README.md](deploy/test-site/README.md#login)). Also V2's Alembic chain (`alembic/`) and tests. |
| `service/vendor/` | The patched AgentScope source archive `agentscope-2.0.8+morari.1.tar.gz` and the agent-kits wheels (`voice-agent-kit[service]`, `gohakka-kit[service]`: Hakka reply translation, the gohakka Pro client, database threads, live streaming, run outcomes, diagnostics), all locked by SHA-256 in `service/uv.lock`. Update the wheels with agent-kits' `tools/agent_kits_release.py vendor-sync`. |
| `agentscope/` | The five Morari patches and `build-patched-agentscope.sh`, which rebuilds the archive byte for byte. |
| `voice/` | The LiveKit voice worker (`hakka_voice`), with its own lock and no AgentScope; see [Voice](#voice). |
| `voice/vendor/` | The agent-kits wheels (`voice-agent-kit[voice]`, `gohakka-kit[voice]`: barge-in, noise gate, resumable speech, language selection, room lifecycle, utterance trace, gohakka recognition and Hakka speech, language identification), locked by SHA-256 in `voice/uv.lock`. Update them with agent-kits' `tools/agent_kits_release.py vendor-sync`. |
| `console/` | The read-only monitoring console: a standalone React page adopted from the AgentScope web UI through Morari ([ADR-0019](docs/adr/0019-v2-console-reads-through-a-server-held-admin-key.md)), with its own `bun` lock. Its server is `hakka_console` in `service/`. |
| `docs/integration-guide.md` | **The integration guide** for product teams (Traditional Chinese): tokens, the text flow and stream events, disconnect recovery, queue, promote and stop, times in UTC, errors, voice mode, and how to install the browser client package `@aihakkalab/agent-client` in Next.js. |
| `testui/` | The SvelteKit test front end ([testui/README.md](testui/README.md)), built on `@aihakkalab/agent-client`, the framework-neutral browser client of the V2 text and voice API that integrators install from GitHub Packages. Its source and releases are in AIHakkaLab/agent-kits ([packages/agent-client](https://github.com/AIHakkaLab/agent-kits/tree/main/packages/agent-client)); `testui/vendor/` holds its packed tarball. |
| `compose.integration.yml`, `scripts/integration.sh` | Disposable PostgreSQL and Redis for the integration tests. |
| `docs/adr/`, `GLOSSARY.md` | Decisions (V1's included) and the project's terms. |
| `Makefile`, `.suite-gate.json` | The test targets below and the suites the merge gate runs. |
| `deploy/test-site/` | The local test site, compose project `hakkagpt-v2-test`: images, front nginx, LiveKit config, `site.sh` to start and stop it, the acceptance run ([deploy/test-site/README.md](deploy/test-site/README.md)). |

The Agent Service and the gateway share one lock because the gateway's tests run both in one process. The voice worker cannot share it: LiveKit's exact `json-repair` pin has no common solution with the patched AgentScope.

## How a message flows

1. The caller's server sends `POST /api/v2/assistant/text/stream` to the gateway with `Authorization: Bearer <API key>` and `X-User-ID: <user>` (or a browser sends a user token instead; see below).
2. The gateway checks the credential in the database on every request, then forwards the body plus the verified `user_id` to the Agent Service's `POST /internal/text/stream`, with the internal service token. It forwards no caller header.
3. The Agent Service checks the session belongs to that user, accepts the request durably in PostgreSQL (the Coordinator), and runs the user's main assistant (`leader-` + SHA-256 of the user ID).
4. The stream carries `accepted`, then `event` frames (native AgentScope events such as `TEXT_BLOCK_DELTA`), then `final`. Sending the same `request_id` again returns only `sync_required` with the request's state; it is never run twice.

## Text contract

All under `/api/v2/assistant`, documented with fields and examples at the gateway's `/docs` (OpenAPI from the code; every response status lists its error codes from `hakka_gateway/error_catalog.py`, and `tests/unit/test_openapi.py` fails on any undocumented operation, parameter, response, field or example). How to use it end to end: [docs/integration-guide.md](docs/integration-guide.md); a one-page start for the frontend developer: [docs/frontend-quickstart.html](docs/frontend-quickstart.html).

| Route | What it does |
| --- | --- |
| `POST /sessions`, `GET /sessions` | Create a session; list the user's sessions with `title` and `activity_at` (the last successful reply, as in V1), newest first. |
| `GET /sessions/{id}/messages?cursor&limit` | Stored messages, oldest first in a page; the first page is the newest, `next_cursor` reads older ones. |
| `DELETE /sessions/{id}` | Hides the session (a tombstone): it leaves the list and every route answers 404; its data is kept. |
| `POST /text/stream` | Send a message, stream `accepted` → `event`… → `final`. A busy session queues it (at most 5 waiting, then 429). |
| `GET /sessions/{id}/pending` | The running and queued messages, in acceptance order. |
| `POST /text/promote` | Answer a queued message next; stops the running one if it is still `expected_run_id`, else `stale`. |
| `POST /text/cancel` | Stop a run: `accepted`, `already_stopping`, `already_ended` or `stale`. A confirmed stop ends `cancelled`; a restart or unknown result is `interrupted`. |
| `GET /sessions/{id}/requests/{request_id}` | A request's status; final once `completed`/`cancelled`/`failed`/`interrupted`. |
| `GET /sessions/{id}/requests/{request_id}/stream` | Re-follow after a disconnect: the whole live text so far, then the rest; only `sync_required` when it can no longer be replayed. |

The Coordinator runs one turn per session at a time and dispatches voice first, then promoted text, then text, then background input. Voice has its own queue budget, so a full text queue never blocks speech. A stream that falls behind (its live queue overflows) ends with `sync_required`: read the status until final, then reload history.

Titles follow V1's rules (ADR-0012): after a session's first completed reply, a title is generated from its first message (V1's prompt and length limits) and written into the AgentScope session name, once; a failed generation is retried after the next completed reply. Native auto-naming is off.

PostgreSQL is the only durable store. Redis holds AgentScope's session locks and live delivery only; emptying it loses nothing.

## Run locally

```bash
cd service
uv sync --locked
# Migrate the V2 database (its own chain; version table hakkagpt_v2_alembic_version).
HAKKAGPT_V2_DATABASE_URL=postgresql+psycopg://... uv run --locked alembic upgrade head
# Agent Service (loopback by default; never publish it).
uv run --locked python -m hakka_service --env-file /explicit/service.env --port 8030
# Gateway.
uv run --locked python -m hakka_gateway --env-file /explicit/gateway.env --port 8040
```

Nothing reads `.env` implicitly. `--env-file` names one file; a missing file is an error, and variables already in the environment win (ADR-0006).

| Variable | Process | Meaning |
| --- | --- | --- |
| `HAKKAGPT_SERVICE_DATABASE_URL` | Service | V2 database, `postgresql+asyncpg://...` |
| `HAKKAGPT_SERVICE_REDIS_URL` | Service | Redis for locks and live delivery |
| `HAKKAGPT_SERVICE_WORKSPACE_DIR` | Service | Native runtime working directories (default `/var/lib/hakkagpt-v2/workspaces`) |
| `HAKKAGPT_SERVICE_OPENROUTER_API_KEY` | Service | OpenRouter key; model `HAKKAGPT_SERVICE_OPENROUTER_MODEL` (default `google/gemini-3.7-flash`) |
| `HAKKAGPT_SERVICE_PENDING_INPUT_LIMIT` | Service | Queued messages per session (default 5) |
| `HAKKAGPT_GATEWAY_DATABASE_URL` | Gateway, key tool | Same V2 database, `postgresql+asyncpg://...` |
| `HAKKAGPT_GATEWAY_AGENT_SERVICE_URL` | Gateway | The Agent Service's internal origin (default `http://127.0.0.1:8030`) |
| `HAKKAGPT_GATEWAY_MAX_SERVICE_CONNECTIONS` | Gateway | Connections to the Agent Service (default 512); each open stream holds one, so this caps concurrent streams per gateway process |
| `HAKKAGPT_GATEWAY_TOKEN_TTL_SECONDS` | Gateway | Lifetime of a short-lived user token (default 900, i.e. 15 minutes; 60-86400) |
| `HAKKAGPT_GATEWAY_REVOCATION_INTERVAL_SECONDS` | Gateway | How often open streams are re-checked for revocation (default 1; at most 2) |
| `HAKKAGPT_INTERNAL_SERVICE_TOKEN` | Both | Shared service token; empty refuses every internal call |
| `GOHAKKA_PRO_API_KEY` | Service | gohakka Pro translation key (also `HAKKAGPT_SERVICE_GOHAKKA_PRO_API_KEY`) |
| `SERPAPI_API_KEY`, `SERPENT_API_KEY`, `TAVILY_API_KEY`, `SEARCH_API_KEY` (+ `SEARCH_API_URL`) | Service | `search_web` providers (SerpsBot is `SEARCH_API_*`); a provider without a key is skipped |
| `RAGFLOW_API_KEY`, `RAGFLOW_MCP_URL` | Service | The Hakka knowledge base over MCP; optional |
| `HAKKAGPT_SERVICE_COMPRESSION_TRIGGER_TOKENS` | Service | Compression threshold (default 200000; keeps the 2 latest messages) |

## The Hakka assistant

V1's rules, carried over as V2's own code ([ADR-0018](docs/adr/0018-v2-ports-v1-assistant-rules-instead-of-importing-v1.md)):

| Part | Where | Behaviour |
| --- | --- | --- |
| System prompt | `hakka_service/prompts.py` | V1's rules (Hakka only from the translation tools, pinyin only when asked, one dialect throughout, fast and research modes). Each run appends the session's dialect. |
| Translation | `hakka_service/translation.py` | `hakka_translate`, `hakka_to_chinese`: gohakka Pro (gohakka-kit's client), at most 300 characters, engine by length, fixed error strings. |
| Session dialect | `hakka_service/session_settings.py` | `sixian` (default) or `hailu`, in `hakka_session_settings`. Set at `POST /api/v2/assistant/sessions` (`{"dialect": ...}`), by `PATCH /api/v2/assistant/sessions/{id}`, or by the assistant's `set_dialect` tool when the user asks. Read once when a run starts, so a change applies from the next turn. |
| Web search | `hakka_service/search.py` | Morari's `search_web`: SerpApi, Serpent, Tavily, SerpsBot; untried providers first, then fastest recent average; a failing one cools down 5 minutes, an out-of-quota one is disabled until its quota returns. `read_url` reads only public http(s) pages (the address actually connected to is checked too) and at most 2 MB of each. |
| Knowledge base | `hakka_service/ragflow.py` | RAGFlow over MCP. Unset or unreachable: the assistant answers without it, and the server is not tried again for 60 seconds. |
| Compression | `hakka_service/compression.py` | Past 200k tokens, all but the 2 latest messages become a summary written by the dialogue model; if that fails, they are dropped with a note. |

The model is `google/gemini-3.7-flash` on OpenRouter at low reasoning effort. Compression uses the same model, as production V1 does (`COMPRESSION_MODEL_NAME=google/gemini-3.7-flash`); V1 left the compression call at the provider's default reasoning, V2 summarises at the dialogue's low effort. There is no Vertex setting. The assistant gets none of AgentScope's native tools (files, shell, schedules, teams); `hakka_service/tool_surface.py` removes everything but the tools above on every run.

## Health

The gateway's `GET /health` is `{"status": "ok"}` only when the database, the Agent Service, the revocation watch and, where voice is configured, LiveKit and the voice worker all answer; otherwise `{"status": "degraded"}`. It shows nothing more; each part that is down is logged as `health_component_down` with its `component` and a `reason` (an exception type, never its message) (`database`, `agent_service`, `revocation_watch`, `livekit`, `voice_worker`). The Agent Service's internal `/health` adds `translation: failing` (see Hakka turns).

## Logs

Every process writes one JSON object per line to stdout (`hakka_common/logs.py`): `ts` (UTC), `level`, `logger`, `layer` (`agent-service`, `gateway`, `console` or `guard`; the test front end writes the same shape with `testui`), `message` as a snake_case event name, and the event's fields. Every HTTP request gets a log id (`X-Request-Id`, echoed in the response; the gateway passes its own to the Agent Service), and each response of 500 or more is logged as `http_error`. Exceptions are logged with their type and stack locations only, never their message: driver and provider messages can quote credentials or user text. Message text, keys and tokens are never logged.

## API keys

```bash
cd service
uv run --locked python -m hakka_gateway.cli issue --name terry   # prints the key once, on stdout
uv run --locked python -m hakka_gateway.cli list                 # key IDs, names, states; never keys
uv run --locked python -m hakka_gateway.cli revoke <key_id>
```

Only the SHA-256 of each key is stored. A missing, unknown or revoked key gets `401 {"error": "invalid_api_key", ...}` on the next request.

`issue --admin` makes an **administrator key**, the only credential the console reads (`/api/v2/admin/*`) accept; `list` shows each key as `admin` or `ordinary`. Issue one only for the console server.

## User tokens and revocation

Browsers never hold an API key. The caller's server exchanges its key for a short-lived **user token** and gives it to that user's browser (ADR-0016):

```bash
curl -X POST https://<gateway>/api/v2/auth/tokens -H "Authorization: Bearer $API_KEY" -H "X-User-ID: user-42"
# 201 {"token": "hkt_...", "token_type": "Bearer", "user_id": "user-42", "expires_at": "...", "expires_in": 900}
```

The browser then calls the session and text routes with `Authorization: Bearer hkt_...` and no `X-User-ID` (a different one makes the token invalid). The token reaches only that user's sessions; another user's session is `404 session_not_found`, the same as a missing one. To renew, the server exchanges again; a token cannot mint tokens or revoke users.

`hakka_gateway/auth.py` holds the two route dependencies: `caller` (API key plus `X-User-ID`, or a token) and `key_holder` (API key only). A token is valid while it has not expired, the key that issued it is not revoked, and it was issued after the user's latest revocation. All three are one database query on every request, on the database clock; nothing is cached. A failing token is always `401 {"error": "invalid_token", ...}`, whichever rule failed.

| Action | Effect |
| --- | --- |
| `POST /api/v2/auth/users/revoke` with the API key and `X-User-ID` (the user logged out) | Every token of that user issued until now returns 401 from the next request; the user's open streams, by token or by API key, end within 5 seconds. Tokens exchanged afterwards work. |
| `python -m hakka_gateway.cli revoke <key_id>` | The key and every token it issued return 401 from the next request; their open streams end within 5 seconds. |

Each gateway process runs one `RevocationWatch` (`hakka_gateway/revocation.py`). Every streamed response is wrapped in `app.state.revocations.guarded(who, chunks)`; about every second the watch re-reads the revocation state of the open streams' keys and users and ends revoked ones without `final`. It fails closed: a stream it could not re-check for 4 seconds (database unreachable or hung) ends too, and `/health` turns `degraded`. A token that merely expires does not end a stream already open; only its next request is refused.

Code that must react to revocations, such as removing voice rooms (#12), calls `app.state.revocations.subscribe(callback)`. The callback runs in its own task and gets each `Revocation(kind="user" | "api_key", subject, revoked_at)` made after it subscribed, whichever process made it, within about one interval. Limits a subscriber must allow for:

- Every gateway process announces the same revocation, so the reaction must be idempotent.
- A failing callback is logged, not retried. Calls to one subscriber run one at a time in order, so a callback must finish quickly (give its own network calls a deadline); one that hangs holds back that subscriber's later revocations.
- Revocations still waiting for a callback when the gateway shuts down are dropped and not replayed after restart: reconcile at startup (next item). Subscribe from async code after the watch has started; a watch is not restarted after `stop()`.
- Revocations made while no gateway runs are not announced; reconcile at startup from `gateway_user_revocations` and `gateway_api_keys.revoked_at`, which stay the source of truth.
- A revocation whose transaction ran longer than 30 seconds may be missed by the feed (never by stream checks or request checks).

The gateway's `/docs` and `/openapi.json` need no credential; on the test site they sit behind the site's login (Spec #7 R1-2, the test-site protection ticket).

## Voice

Mandarin, English (#12) and Hakka (#13) voice turns. The browser joins a LiveKit room with a **voice pass**; the voice worker (`voice/`, dispatched as `hakkagpt-voice`) hears it, recognises each utterance, sends the text to the same Agent Service as a voice turn, and speaks the reply. Voice and text turns share the session, its queue and its history.

| Route | What it does |
| --- | --- |
| `POST /api/v2/assistant/voice/pass` | `{session_id, voice_language}` (`zh`, `hak`, `en`, `auto`; default `zh`) → a LiveKit `token`, `url`, `room`, `expires_at`. API key + `X-User-ID`, or a user token; 404 for another user's or a deleted session; 503 `voice_unavailable` while LiveKit is not configured. |
| `POST /api/v2/assistant/voice/abandon` | Drop an utterance that has not become a turn yet (by the `request_id` of its room events). |

A pass is a LiveKit token for one new room `hakka-<user ID>-<session ID>-<8 hex>`, identity = the user ID, unchangeable metadata (`hakka_common/voice_pass.py`: user, session, starting language, the API key behind it, the database time of the credential that asked for it, and its expiry), dispatched to `hakkagpt-voice`, valid for joining for 10 minutes. The room carries the same metadata.

**Join check.** Before taking a join, and again when the user rejoins, the worker checks that the participant is the pass's user in the room issued for that user and session, then asks `POST /internal/voice/admission` whether the pass still admits them: the session is still theirs, the key is not revoked, the user was not revoked at or after the pass's credential time (the same rule as a user token), and, for a first join, the pass created its room before it expired (the room's creation time, so a worker taking over a long call does not refuse it; LiveKit's own token check allows about a minute of clock leeway). Otherwise it deletes the room and starts no conversation. It fails closed when the Agent Service cannot answer. While a rejoin is being checked, the user's next utterance waits before it reaches the Agent Service.

**Revocation.** `VoiceRooms` (`hakka_gateway/voice.py`) subscribes to the revocation feed: on every revocation, at startup and every 30 seconds it lists the LiveKit rooms named `hakka-…` with hakkaGPT pass metadata and deletes those whose pass the database no longer admits; a pass after a revocation that fails (LiveKit or the database unreachable, one room that cannot be deleted) is retried for 7 seconds, and every room is tried. A revoked user's or key's rooms go within about one revocation interval plus the LiveKit call (the requirement is 10 seconds; the integration tests assert it); every gateway process does the same, idempotently. A pass issued before a revocation is refused when it is used, rejoins included.

**A turn.** Morari's pipeline: Silero voice activity detection; an utterance ends when its recognition result arrives; LiveKit's own interruption and preemptive generation are off, and so is its echo cancellation warm-up (which fed recognition silence for the first 3 seconds of the first reply, so 停 said then went unheard, #34). Speech start reports `start` to `POST /internal/voice` (it stops the session's running turn if it is still the `expected_run_id`; voice has its own budget, `HAKKAGPT_SERVICE_VOICE_PENDING_LIMIT`, default 5 utterances waiting or queued), speech end `end`, then `final` with the text and its language, or `failed`. Typed input sent meanwhile waits behind the utterance, then runs after its turn. The worker follows the reply on the request's live stream and speaks it with xAI. The assistant is told the turn's spoken language and answers in it (`VOICE_ANSWER_LANGUAGES` in `prompts.py`); a Hakka turn is answered as below.

**Barge-in** (Morari's rule; voice-agent-kit `barge_in` with gohakka-kit's Mandarin/Hakka words, `hakka_voice/kit.py`). Speech over a playing reply pauses it until its text is known. "停" or "等" alone, or a real new utterance, stops the reply and becomes the next turn; anything shorter than 2 characters, only fillers (嗯, 喔, um…), or mostly the reply's own words (echo) resumes it.

**Language.** The pass's `voice_language` is the starting selection; the browser changes it with the RPC `hakkagpt.voice.set_language` to the agent participant: `{"language": "zh"|"hak"|"en"|"auto", "seq": n}` applies only when `seq` is newer than the current one and only from the room's user (others get RPC error 2403; a malformed one 2400); the answer is the current `{language, seq, applied}`. `auto` identifies each utterance with Morari's two trained classifiers (gohakka-kit `language_id`: ECAPA VoxLingua107 and XLS-R-300M layer 18, averaged; optional thresholds below which Hakka or English counts as Mandarin); an identification that fails or takes over 3 seconds gives the session's last known language (selected, or identified; `zh` when none yet, or always `zh` with `HAKKAGPT_VOICE_REUSE_LAST_LANGUAGE=false`; #47) (one that outlived its limit is waited for before the next starts, so they never pile up on the CPU). Recognition goes through gohakka-infra by the routing table `ROUTES` in gohakka-kit `gohakka_stt`: `zh` and `en` to Whisper with that language, `hak` to the Hakka Whisper model (`whisper-large-v2-taiwanese-hakka-v1`) in the session's dialect, looked up for each Hakka utterance (`dialect` of `/internal/voice/session`; `sixian` when unset; if the lookup fails, the one read at that utterance's speech start). The final carries that dialect; a Hakka final without one gets the session's.

**Hakka turns** ([ADR-0017](docs/adr/0017-voice-hakka-replies-translated-unit-by-unit-in-the-service.md); the translation is gohakka-kit's `HakkaReply`, hakkaGPT keeps the storage and wiring in `hakka_service/hakka_reply.py` and `text.py`). The turn's dialect is the one its speech was recognised in: the prompt, the translation tools, the reply translation and the speech all use it, so a dialect changed by text or by `PATCH` applies from the next utterance, and every session keeps its own (there is no process-wide dialect, unlike Morari). The assistant writes Mandarin. The Agent Service cuts the streamed reply into units (sentence ends, the first unit also at an early comma; at most 300 characters) and translates each with gohakka Pro, the engine chosen by length (ADR-0009), each call bounded by `HAKKAGPT_SERVICE_HAKKA_REPLY_TRANSLATE_TIMEOUT_SECONDS` (10). Each unit is saved (`hakka_reply_units`), then sent as one `TEXT_BLOCK_DELTA` with `unit: {index, language, dialect}`. A unit whose translation times out, fails on the network, gets an error status or a malformed or empty result is sent in the Mandarin the assistant wrote with `language: "zh"` and `label: "此段為華語"`, followed once per turn by a `REPLY_NOTICE` (`translation_unavailable`); the next unit is translated again (V2-HAKFAIL). The request's status lists the same `units`, the stored reply is their text, and history shows them in place of the Mandarin with the message's `units` (the stored message and the model's context stay Mandarin). Text the assistant wraps in `⟦…⟧` (Hakka the user said, Hakka it teaches, Hakka a tool or memory gave; [ADR-0020](docs/adr/0020-quoted-hakka-in-voice-replies-stays-verbatim.md), Morari-work#336) is never sent to translation and is shown and spoken as written; the marks never reach the stream, its replay, the status, history or the worker in any turn, while the stored message keeps them. Three failures in a row, counted across all sessions of the Agent Service process, log `hakka_reply_translation_failing` once and turn `/health` `degraded` (`translation: failing`) until a unit translates. The worker speaks Hakka units with gohakka-infra OmniVoice (`omnivoice-hakka-community-1`, voice `ov-default-016-kiwi`) in the unit's dialect and Mandarin units with xAI, in order, captioning each unit (`reply_unit`). A Hakka synthesis that fails on its retry too leaves the rest of the turn silent and sends `voice_error` `tts_hakka_unavailable`.

**Room events**, JSON on the data topic `hakkagpt.voice.events`, each with the utterance's `request_id` where it has one: `start_of_speech`, `end_of_speech`, `final_transcript` (`text`, `language`), `reply_unit` (a Hakka turn's caption, one per unit: `index`, `language`, `dialect`, `text`, and `label` `此段為華語` on a Mandarin unit), `reply_finished` (the request's status and `reply`, plus `units` for a Hakka turn), `voice_error` (`kind`: `stt_unavailable`, `stt_warming`, `agent_service_unavailable`, `tts_hakka_unavailable`, or a refusal code with `status`), `voice_idle_timeout` (the room closes after 15 minutes with the microphone off and nothing playing).

**Shared voice parts** (#30). The barge-in rule, the noise gate, resumable speech, language selection, the room lifecycle and the per-utterance trace come from `voice-agent-kit[voice]`; gohakka recognition and Hakka speech, language identification and the Mandarin/Hakka word lists from `gohakka-kit[voice]` (AIHakkaLab/agent-kits, installed from the wheels in `voice/vendor/`, so the image build needs no GitHub access). `hakka_voice/kit.py` holds hakkaGPT's choices for them; the voice pass, settings, the Agent Service bridge and the voice agent stay in `hakka_voice`. Ending the voice at sign-out (the kit's optional sign-out RPC) is off.

**Utterance trace** (log lines only, no table). Every utterance gets an id when its speech starts; when it ends, one `voice_utterance_trace` line: `utterance_id`, `session_id`, `outcome` (`sent`; `dropped` as noise or a false barge-in; `failed`: recognition failed or gave nothing, or the Agent Service refused or failed; `interrupted`: the user left while it was open; `abandoned`: still open when the speech stream or job ended), `reason`, `language`, `dialect`, and the UTC times `speech_started_at`, `speech_ended_at`, `recognition_started_at`, `recognized_at`, `sent_at` (null when not observed). When the reply to a sent utterance starts playing, one `voice_reply_playback` line with the same `utterance_id`, `session_id` and `playback_started_at`. Never the recognised text, audio or a key, and none of the fields LiveKit adds to the job's other log lines (`user_id`, `pid`, `job_id`, `room`); a line that cannot be written leaves one `voice_trace_write_failed` line and the voice goes on.

**Raw level** (`HAKKAGPT_VOICE_RAW_LEVEL`, #46; voice-agent-kit `raw_level`). On, the worker announces `agent_kits.audio_input` = `{"version": 1, "auto_gain_control": false}` on its participant and answers the RPC `agent_kits.report_microphone` from the room's user. A microphone reported with its auto gain control off gets no gain before the noise gate (the worker's own gain control is skipped for it): an utterance whose loudest 32 ms window is under −50 dBFS is dropped as `too_quiet`, one that passes is raised to −20 dBFS before recognition. Any other microphone, and every microphone with the setting off, is judged as before. Each report leaves one `voice_microphone_reported` line (`track_sid`, `auto_gain_control`, `raw_level`); a dropped utterance's `voice_utterance_dropped` line has `loudest_dbfs`, and for a raw microphone `raw_level: true` and `min_loudest_dbfs`. Client side and measurements: [docs/integration-guide.md](docs/integration-guide.md) §9.10.

**Recognition rules of the 0.5 kits** (#47, Spec Morari-work#554; each its own setting, each off exactly as before). `HAKKAGPT_VOICE_REUSE_LAST_LANGUAGE` (on): above. `HAKKAGPT_VOICE_CONFIDENCE_DROP` (on): gohakka-kit's `DEFAULT_CONFIDENCE_RULES` on the per-segment scores gohakka-infra's `/v1/asr/sync` returns in `segments` (gohakka-infra #128); a final whose every text segment is past its language's rule (Hakka `no_speech_prob` > 0.6, Mandarin `avg_logprob` < −1.5, English `avg_logprob` < −1.0) is dropped as `low_confidence`: no caption, no turn; a response without `segments` keeps every final. Off passes no rules (`confidence_rules={}`). `HAKKAGPT_VOICE_NOISE_THRESHOLD` (off, D144): on a microphone judged raw, the too-quiet threshold is max(−50 dBFS, ambient noise + 9 dB). Log lines: `voice_utterance_dropped` with `reason` `low_confidence` and `confidence_score`, `confidence_threshold`, `confidence_scores`, or with `noise_dbfs`; `voice_language_identified` with `reused_language`. Never the text. Details for integrators: [docs/integration-guide.md](docs/integration-guide.md) §9.11.

Run the worker (environment only; LiveKit Agents reads `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` itself):

```bash
cd voice
uv sync --locked
uv run --locked python -m hakka_voice.agent start
```

| Variable | Process | Meaning |
| --- | --- | --- |
| `HAKKAGPT_GATEWAY_LIVEKIT_URL` | Gateway | LiveKit server API, for removing rooms (default `http://127.0.0.1:7880`) |
| `HAKKAGPT_GATEWAY_LIVEKIT_PUBLIC_URL` | Gateway | The LiveKit URL browsers join (default `ws://127.0.0.1:7880`) |
| `HAKKAGPT_GATEWAY_LIVEKIT_API_KEY`, `..._API_SECRET` | Gateway | Sign passes and call the server API; unset refuses passes (503) |
| `HAKKAGPT_GATEWAY_VOICE_PASS_TTL_SECONDS` | Gateway | Time to join with a pass (default 600) |
| `HAKKAGPT_GATEWAY_VOICE_WORKER_HEALTH_URL` | Gateway | The voice worker's health listener (e.g. `http://voice:8081/`); set, `/health` is `degraded` while it does not answer 200. LiveKit (`..._LIVEKIT_URL`) is checked the same way whenever voice is configured |
| `HAKKAGPT_VOICE_AGENT_SERVICE_URL` | Worker | The Agent Service's internal origin (default `http://127.0.0.1:8030`) |
| `HAKKAGPT_INTERNAL_SERVICE_TOKEN` | Worker | The shared service token |
| `XAI_API_KEY`, `XAI_VOICE` | Worker | xAI speech synthesis (voice default `eve`) |
| `GOHAKKA_ASR_URL`, `GOHAKKA_ASR_TOKEN` | Worker | gohakka-infra recognition and Hakka speech synthesis |
| `HAKKAGPT_VOICE_LANGUAGE_ID_CLASSIFIER_DIR` | Worker | The trained classifiers `ecapa_lr_emb.pkl`, `xlsr_lr_l18.pkl` (kept out of Git); required |
| `HAKKAGPT_VOICE_LANGUAGE_ID_MODEL_DIR` | Worker | Download cache of the two base models at their pinned revisions, fetched at start if absent; required. The worker checks both and runs the models once before taking jobs; each job process loads them (about 0.8 GB) and warms them once |
| `HAKKAGPT_VOICE_LANGUAGE_ID_HAKKA_THRESHOLD`, `..._ENGLISH_THRESHOLD` | Worker | Optional; unset, the most likely language wins |
| `HAKKAGPT_VOICE_LANGUAGE_ID_DISABLED` | Worker | `true` only on test stacks without the models: `auto` is then Mandarin |
| `HAKKAGPT_VOICE_GOHAKKA_HAKKA_ASR_MODEL`, `..._HAKKA_TTS_MODEL`, `..._HAKKA_TTS_REF_ID` | Worker | Hakka models and voice (defaults above; Morari's `GOHAKKA_HAKKA_*` names work too). Both Hakka models are CC-BY-NC-4.0 |
| `HAKKAGPT_VOICE_RAW_LEVEL` | Worker | `true` judges "too quiet" on the microphone's own level (voice-agent-kit `raw_level`, #46): the worker announces auto gain control off, and a microphone whose client reports it off is dropped under −50 dBFS and raised to −20 dBFS before recognition. Default `false`: nothing announced, voice exactly as before. See [docs/integration-guide.md](docs/integration-guide.md) |
| `HAKKAGPT_VOICE_REUSE_LAST_LANGUAGE` | Worker | Default `true`: an `auto` utterance whose identification fails or times out uses the session's last known language. `false`: Mandarin, as before #47 |
| `HAKKAGPT_VOICE_CONFIDENCE_DROP` | Worker | Default `true`: drop a final whose recognizer scores say it is not speech (gohakka-kit rules, §9.11 of the guide). `false`: keep every final, as before #47 |
| `HAKKAGPT_VOICE_NOISE_THRESHOLD` | Worker | Default `false`. `true` (needs `HAKKAGPT_VOICE_RAW_LEVEL`): a raw microphone's too-quiet threshold rises over the ambient noise; it can drop speech followed within half a second by a loud sound |
| `HAKKAGPT_VOICE_IDLE_TIMEOUT_SECONDS`, `HAKKAGPT_VOICE_MAX_JOBS`, `HAKKAGPT_VOICE_HEALTH_PORT` | Worker | Idle close (900), jobs the worker is sized for (25; its reported load is jobs / this, never the host CPU, which made LiveKit stop dispatching on a busy host), its health port (8081) |

## Read-only console

The console shows every user's sessions (deleted ones marked, with their deletion time) and each conversation with every tool call's input and output. It only reads: no write, no live stream, no latency, member or key pages ([ADR-0019](docs/adr/0019-v2-console-reads-through-a-server-held-admin-key.md)).

| Layer | Routes |
| --- | --- |
| Agent Service | `GET /internal/console/sessions?user_id&limit`, `/internal/console/sessions/{id}`, `/internal/console/sessions/{id}/messages?cursor&limit` (service token; SQL reads, nothing written) |
| Gateway | `GET /api/v2/admin/sessions`, `/sessions/{id}`, `/sessions/{id}/messages`: administrator key only (none or dead: 401; ordinary key or user token: 403), `Cache-Control: no-store` |
| Console server (`hakka_console`) | `GET /console/` (the page) and `GET /console/api/sessions[/{id}[/messages]]`, relayed to the gateway with the held key |

```bash
cd console && bun install --frozen-lockfile && bun run build      # -> console/build
cd service
uv run --locked python -m hakka_gateway.cli issue --name console --admin
HAKKAGPT_CONSOLE_ADMIN_KEY=<that key> HAKKAGPT_CONSOLE_GATEWAY_URL=http://127.0.0.1:8040 \
HAKKAGPT_CONSOLE_STATIC_DIR=../console/build uv run --locked python -m hakka_console --port 8050
# open http://127.0.0.1:8050/console/
```

| Variable | Meaning |
| --- | --- |
| `HAKKAGPT_CONSOLE_ADMIN_KEY` | The administrator key. It stays in this process: no page, response or log contains it. Empty: every read is 503. |
| `HAKKAGPT_CONSOLE_GATEWAY_URL` | The gateway's origin (default `http://127.0.0.1:8040`) |
| `HAKKAGPT_CONSOLE_STATIC_DIR` | The built page (`console/build`) |

The console server listens on loopback by default and has no login: until the test site's protection (#19) is in front of it, never publish its port. The local test site (`deploy/test-site`) serves it through its HTTPS entry, which is bound to `127.0.0.1` for that reason. Its pages carry a strict Content-Security-Policy (own scripts plus the hash of the official theme script only).

`console/upstream/manifest.json` records the AgentScope source (tag `v2.0.8`, commit `c7d8e31b...`), the Morari commit it came through, and the SHA-256 of every adopted file; `upstream/patches/` holds the exact diff of each changed file. `bun run contract:check` rejects any drift, new style value or inline style; after an intended change, `bun scripts/write-upstream-patches.ts` regenerates the diffs, which must be reviewed.

## Tests

```bash
make v2-test          # unit tests
make v2-integration   # gateway HTTP seam: Agent Service + gateway in one process over ASGI,
                      # real PostgreSQL and Redis (disposable), scripted model
make v2-console-test  # console: contract, types, unit tests, build and a scan of the built bundle
make v2-console-e2e   # console in a real browser on a disposable stack (scripted model, no outside service)
make v2-e2e           # real OpenRouter, gohakka Pro, search providers and RAGFlow (spends quota);
                      # keys from the git-ignored env file HAKKAGPT_V2_E2E_ENV_FILE (default .env.v2-e2e)
make v2-voice-test         # voice worker unit tests: a real AgentSession with scripted VAD and recognition
make v2-voice-integration  # disposable LiveKit + PostgreSQL + Redis, Agent Service and gateway processes,
                           # the real worker: dispatch, join checks, RPC, revocation, scripted voice turns
make v2-voice-e2e          # real xAI synthesis, gohakka-infra recognition and Hakka synthesis, and the real
                           # language identification models on committed clips (spends quota; same env file)
make v2-testui-test   # test front end: client module and server routes (bun test)
make v2-testui-e2e    # test front end in Chromium against a real local backend (testui/README.md)
make v2-testui-voice-e2e  # its voice mode with a fake microphone against LiveKit, the voice worker and the real
                          # speech services (spends quota; same env file)
```

`make v2-voice-integration` (`scripts/voice-integration.sh`) runs LiveKit on loopback with host networking: it uses `V2_VOICE_LIVEKIT_PORT` and the next two ports (a free random port when unset), under the compose project `${V2_INTEGRATION_PROJECT}_voice`. `VOICE_IT_LOG_DIR=<dir>` keeps the processes' and LiveKit's logs of a failed run. `make v2-voice-e2e` reaches the env file's `host.docker.internal` ASR address on loopback when run on the host; it reads the classifiers from `~/.local/share/hakkagpt-v2/language-id/classifiers` and the base models from the Hugging Face cache unless `HAKKAGPT_VOICE_LANGUAGE_ID_*_DIR` say otherwise.

The in-process seam proves the order and content of stream events. `tests/integration/test_full_process.py` runs the Agent Service and the gateway as real uvicorn processes and shows events relayed while the turn runs, a dropped connection and recovery by re-following.

`tests/e2e` calls real external services and fails without their keys; `make v2-e2e` runs it on a disposable database with the keys from the env file (the title model test needs `HAKKAGPT_SERVICE_OPENROUTER_API_KEY`). It takes pytest arguments through `scripts/e2e.sh <path or -k ...>`; given arguments replace the default `tests/e2e`, so one test can be rerun without spending the rest of the quota. It is listed in `.suite-gate.json` `suites` but not in `full_suites`, because it spends paid quota. `make v2-integration` starts `compose.integration.yml` under `V2_INTEGRATION_PROJECT` (default `hakkagpt_v2_integration`; parallel worktrees set their own), migrates, runs `tests/integration` and removes the containers and volumes. Docker picks free loopback ports.

`make v2-console-e2e` (`console/tests/e2e/run.sh`) starts the disposable PostgreSQL and Redis under its own compose project `V2_CONSOLE_E2E_PROJECT` (default `hakkagpt_v2_console_e2e`; never shared with `make v2-integration`), the Agent Service with the scripted model, the gateway and the console server, seeds sessions through the gateway (`tests/console_seed.py`: two users, a deleted session, a conversation with `hakka_translate`, `search_web` and `read_url` calls), and runs Playwright. With `CONSOLE_E2E_SHOTS=<dir>` it also saves desktop (1440px) and phone (390px) screenshots in light and dark.

## Rebuild the patched AgentScope

```bash
agentscope/build-patched-agentscope.sh /new/disposable/clone /new/disposable/out.tar.gz
cmp /new/disposable/out.tar.gz service/vendor/agentscope-2.0.8+morari.1.tar.gz
```

The archive must match byte for byte (SHA-256 `5d8f8bfdb71969790fd714354b3c418920c2837e09858b0bc3f8d4365bb7ad89`, the same file Morari ships). Upgrading AgentScope is a separate ticket.
