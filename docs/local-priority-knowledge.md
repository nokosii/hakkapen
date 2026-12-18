# Local priority knowledge prototype

Only 徐兆泉客語熟語典 is retained as the active priority source. Original source files are preserved. Records are imported without modifying the originals. The
manifest records source SHA-256, original row count and indexed chunk count.
Each record retains source file, sheet, row, headword, Mandarin meaning, original
fields and a stable chunk ID. Long articles are split with context overlap.
Default answer excerpts omit explicit pinyin columns; original fields remain in
the auditable record. No hand-written definition is substituted for source text.

The local index is SQLite FTS5 with Chinese bigram tokens over headwords, meanings
and body text. A meaning-question frame is removed before searching; the first
query uses only the Mandarin meaning, not the known Hakka query alias. Exact
matches outrank partial overlap. Source priority breaks equally relevant ties in
this active source only: 徐兆泉客語熟語典.
徐兆泉四縣腔辭典 has been removed from the index/export; its original workbook is preserved.
The idiom dictionary is consulted before external RAG, translation or web fallback.
This local full-text prototype is not a claim that a remote RAGFlow vector index
was populated or that its recall has been verified.

## Build

### Answerability and partial matches

Short phrases now require every query bigram for a non-exact match; longer
queries require at least 80% coverage. Matching only 人過年 cannot establish
the meaning of 恩人過年. Existing exact dictionary lookups and the constrained
character backoff for different Mandarin/Hakka expressions remain supported.

The retrieval stage has no per-question fixed-answer lookup. It assesses
whether the original excerpts can actually answer cultural, historical,
comparative and contextual questions. A short gloss is not sufficient evidence
for an origin story or historical explanation. These requests use a server-only
Gemini relevance review; invalid or unavailable reviews do not count as proof.
Insufficient retrieval proceeds to translation and then web search. A translation
alone cannot answer a non-translation question, even if the provider marks it
adequate. Basic complete dictionary lookups retain their original excerpts.
The priority dictionary remains the sole corpus, with 7,665 records.

Scenario task routing reads the selected task and actual material separately;
the generic fallback instructions are not treated as a literal translation
request. Translation receives the selected dialect, direction, context and
audience. Web search for culture/history focuses on the complete question,
source-backed background and original written forms, rather than related idioms.

### Dictionary refresh: 2026-12-18

Rebuilt the local index and authorized Render seed from the updated
`C:/Codex/HakkaGPT/徐兆泉客語熟語典.xlsx` (source SHA-256
`0335620e2f95efe9f0205242dad6858498529a43816ad920fb47808b5e53be4b`).
The source still contains 7,665 records. Compared by original sheet row,
17 records changed, including 16 headwords and 10 definitions. The import
preserves the workbook content, original fields and row locations.
Reverse lookup for 火上加油 and 求人不如求己 still finds 火缽添油 and
看人面毋當看泥面. The seed manifest records both source and database hashes.

From the repository root, with Python and openpyxl available:

```powershell
python scripts/build_priority_knowledge.py --input-root C:/Codex/HakkaGPT --output C:/Codex/HakkaGPT/outputs/priority-knowledge
```

The output directory holds priority-knowledge.sqlite3, one JSONL per source,
and manifest.json. Do not check the corpus/database or credentials into Git.

## Local trial

```powershell
service/.venv/Scripts/python.exe scripts/serve_priority_knowledge.py --database C:/Codex/HakkaGPT/outputs/priority-knowledge/priority-knowledge.sqlite3
```

This starts a read-only loopback API at 127.0.0.1:8051. With testui's Vite server
running on 5173, open http://127.0.0.1:5173/knowledge or the sidebar's
「優先知識庫試查」 link. The page queries this local index directly and shows
original headwords, Mandarin meanings and source row references. It makes no
translation, model or web-search calls.

The main conversation now also uses this local service when testui has
HAKKA_TESTUI_LOCAL_CHAT_URL=http://127.0.0.1:8051 in its private environment. The
local service implements the V2 token, session, history and streaming endpoints
used by the existing agent-client package. Its chat records are persisted in
local-chat.sqlite3 beside the source index. It does not create remote sessions.
A successful knowledge hit returns an extractive answer and stops the pipeline.
A miss proceeds through translation, then web only if still insufficient.
Optional external provider settings are loaded only through the explicit
--fallback-env testui/.env argument. No unavailable source is replaced by a guess.
The local prototype does not provide voice calls or queue promotion.

## Agent Service integration

Set HAKKAGPT_SERVICE_PRIORITY_KB_PATH to the index path in the Agent Service
environment before starting it. The existing mcp__ragflow__ragflow_retrieval
tool name then resolves to a local-first wrapper. A local hit returns actual
source chunks without connecting to remote RAG. No local hit falls through to
the configured external RAG; translation/web retain their ordered gates.
The built-in tool schema describes its accepted arguments; no remote dataset
ID is needed to search the local idiom dictionary. Keep the database mounted
read-only when deploying a container. No remote service was changed in this trial.

## Verified query

Input: 形容火上加油的客語有哪些

The imported original sources return 火缽添油 (熟語典 row 1255), 燒爐添炭
(row 5805). Removed 四縣腔辭典 entries are not returned. The query
does not contain 火缽添油 and no approved-headword alias is used in local search.
See outputs/priority-knowledge/query-test-report.json in the shared workspace.

Tests:

```powershell
$env:HAKKA_TEST_PRIORITY_DATABASE='C:/Codex/HakkaGPT/outputs/priority-knowledge/priority-knowledge.sqlite3'
service/.venv/Scripts/python.exe -m pytest service/tests/unit/test_priority_knowledge.py -q
```

From testui, node scripts/priority-knowledge-smoke.mjs exercises the real imported
database through the local HTTP service and UI, including source counts, an
unknown query, absence of rating controls, mobile layout and no external requests.

## Main conversation verification

node scripts/local-main-chat-smoke.mjs (from testui) exercises the actual main
conversation, not the standalone knowledge page or a mocked gateway. It verifies
that the specified Mandarin query returns 火缽添油 and 燒爐添炭, persists through
reload, has only one retrieval call in its stored trace, and excludes the removed
dictionary. Reports and desktop/mobile screenshots are in test-results/local-main-chat/.
Local pipeline tests separately verify translation success stops before web and
translation failure permits web, in that order.

## HakkaGPT-backed fallback verification

The local server now reads HAKKA_TESTUI_GATEWAY_URL and HAKKA_TESTUI_API_KEY
from the explicitly supplied fallback env file. Both fallback stages use the
existing https://hakkagpt.ouob.net assistant API. Direct GoHakka/search-provider
keys are not used for this local conversation path.

The integration uses assistant sessions rather than assuming per-tool RPC endpoints.
Translation and web therefore use separate stage-specific requests, and the
adapter audits the persisted remote tool calls/results before accepting an answer.
A translation-stage web call is rejected and the local pipeline stops rather
than claiming it obeyed the required order. This is an audit of remote behavior,
not a new remote tool-permission endpoint; a remote misbehaving tool could already
have executed before the audit detects it. No remote server settings were changed.

node scripts/hakkagpt-fallbacks-smoke.mjs exercises the real main interface and
remote API. It verifies a knowledge-only answer, a no-match -> actual remote
hakka_translate answer, and a no-match -> actual remote hakka_translate context
-> actual remote search_web answer. Reports/screenshots are in
 testui/test-results/hakkagpt-fallbacks/. The earlier direct-GoHakka 401 diagnostic
has been superseded by these successful HakkaGPT API calls.

The conversation now renders only answer text. Source/reference panels, tool
cards and inline source fields are hidden, including in persisted old messages.
Source evidence and remote tool traces are retained in server-side records for
verification; they are not displayed in the answer. User-entered source fields
are preserved as input. Knowledge trial /knowledge remains a separate inspection
view for the original records.

The current main-chat output labels each match 客語詞彙 (the term is rendered with a semantic strong element) and 解釋. No Markdown star delimiters are inserted. Speech synthesis receives only the term, excluding the field label.

## Expression lookup intent

Questions such as「挖東牆補西牆，客家話可以怎麼說」and「挖東牆補西牆有哪些客語的說法」
are normalized to the Mandarin meaning「挖東牆補西牆」. They ask for existing
corresponding expressions. Only explicit requests using 翻譯/翻成 are treated as
literal sentence translation. An expression-question translation can provide
context for web fallback but cannot by itself be accepted as the final answer.

When no adequate bigram match exists for a short Chinese expression, local
retrieval uses a conservative character backoff (at least three headword
anchors, at least 80% coverage in headword/definition). It then follows only
explicit 又作/亦作/也作 links to records that actually exist in the dictionary.
No Hakka answer is constructed by replacing Mandarin characters.

The live main-chat test for the above question returns 拆東籬補西壁、挷東籬補西壁、
扯衫帕補背囊、拆眠帳來做荷包 from the original dictionary. Its stored tool trace
contains retrieval only, with no translation or web calls. Run
node scripts/expression-lookup-smoke.mjs from testui to reproduce.
