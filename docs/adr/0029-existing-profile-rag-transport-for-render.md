# Use the existing HakkaGPT RAG tool when direct Render access is refused

Render's configured RAGFlow URL and key were verified against the working local settings. Its direct requests receive HTTP 403 with a non-JSON response, while the same API key returns HTTP 200 locally. The exact origin access rule is not visible to the knowledge-base account. No firewall, network ACL or credential was changed. The user requested handling this with the existing access.

The existing authenticated HakkaGPT profile successfully invokes `mcp__ragflow__ragflow_retrieval`. It returns actual RAGFlow chunks with dataset/document/chunk IDs and current document version metadata. Use that supported service integration only after a non-JSON direct 403. Do not switch transports for a JSON authentication error. The process remembers the direct refusal until restart.

Each collection is queried separately. Accept only persisted tool results, never model summaries. Require exactly one allowed tool call, the exact question and dataset, and the complete audited document allowlist. Validate document name, size, chunk count and update date against the audit, then apply the same withdrawal, relevance, citation and tool-order checks. Unexpected tools or scope changes stop the request. The local seed is never substituted for a remote hit.

Opaque document IDs must be copied exactly. If an otherwise scoped call contains only malformed hexadecimal IDs with the wrong length, discard its output and allow one corrective retry of the same collection/question/allowlist. A different 32-character ID, a different dataset/question, omitted scope or unexpected tools never gets this exception. This is an invalid-ID transcription recovery, not permission to query other documents.

This qualifies ADR-0028's per-request readiness guarantee: direct mode still checks live run/progress/status, but the existing MCP service does not return those fields. MCP mode explicitly reports `live_embedding_status_available=false`; it checks live document version metadata against the completed embedding audit instead. Changed or unversioned documents are excluded. It must not be described as a fresh per-request embedding-status check. The original file audit is retained; current metadata was rechecked before enabling this transport.

The order remains remote idiom dictionary, other allowed remote documents, translation, then web. Reading, candidate selection, writing and polishing retain their existing behavior. `HAKKA_RAG_PROFILE_FALLBACK=0` disables this transport explicitly.
