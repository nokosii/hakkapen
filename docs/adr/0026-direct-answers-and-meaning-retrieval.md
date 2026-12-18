# Direct answers with meaning-to-headword retrieval; no selection or rating

On 2026-12-18 the user cancelled selection and correctness ratings, and reported
that a Mandarin meaning question about 火上加油 missed 火缽添油 even though a
direct question about the headword received an answer. This supersedes the review
UI in ADR-0024/0025. Source order remains RAG → translation → web.

The UI now shows read-only source excerpts and direct answers. The feedback
endpoint returns 410 without writing anything; old feedback files are preserved.
Prompts no longer ask the user to choose or rate an answer.

Retrieval input strips common meaning-question framing, preserving the complete
semantic expression. The retrieval tool middleware performs up to three searches
using the meaning, Mandarin meaning variants, and the user-approved Hakka
headword where a known correspondence exists. Dataset/document filters are kept
unchanged. Separate structured result blocks retain their source metadata; the
query aliases themselves are never inserted as source evidence. The user-provided
火上加油 ↔ 火缽添油 mapping is synchronized with shared Hakka vocabulary rules.
The general prompt also requests definition/example lookup and synonym retries
before escalation. No dictionary entry or pronunciation is invented when there
is no matching source chunk.

Live checks of both original questions against the currently running gateway
showed only search_web calls, no ragflow_retrieval. In the meaning question, the
model even claimed to have checked the database without a corresponding tool
call. Therefore the live behavior is not evidence of a RAG recall failure, and
the direct headword answer is not evidence of RAG coverage. Deploy the ordered
backend policy and confirm actual RAG traces before claiming live recall is fixed.
Local retrieval tests use fixture chunks and validate expansion, source retention,
and the absence of fabricated hits when all searches are empty.
