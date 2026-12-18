# Every question retrieves candidates before human selection and rating

The user decided on 2026-12-18 that all questions, including translation requests,
must use mcp__ragflow__ragflow_retrieval and offer possible corresponding vocabulary
or answers for selection and correctness rating. This supersedes ADR-0002's
answer-without-RAG fallback, ADR-0007/0021's mandatory translation and ADR-0023's
direct approved-word answer. Shared corrections remain useful data, but are not
a bypass around retrieval. They need ingestion into the knowledge base separately.

Each run exposes only the named retrieval tool. Its first reasoning step forces
that tool, then tool choice is none; translation tools are unavailable. A missing
tool returns an unavailable message without asking the model. The system prompt
requires source-grounded verbatim candidates, abstention for failed/empty results,
no automatic choice and no invented dialect or pinyin. Existing sessions receive
the new prompt. Hakka voice auto-translation is disabled so it cannot translate
candidate answers while the user is choosing.

The frontend displays up to ten verbatim source chunks from the retrieval tool's
structured results, with document and chunk IDs. Unstructured/unsourced prose is
never turned into a candidate. The review panel supports one choice or none,
a 1–5 correctness rating, and an optional correction. Review waits for the turn
to finish. It does not trigger another translation.

The BFF verifies the login minted the user, checks session ownership through the
gateway, and matches the submitted candidate set to stored tool results. It
records question, source snapshots, choice, rating and comment in append-only
NDJSON (HAKKA_TESTUI_FEEDBACK_FILE), pending human review. Mount its directory
for persistence in containers. Feedback does not automatically alter RAG data.
The current history page must still contain the result or saving is refused.

Deploy backend and frontend together. A frontend deployment alone cannot enforce
the backend tool policy. Live retrieval needs the existing server-side RAGFlow MCP
URL/key; the tool name itself is not a connection address or credential.
