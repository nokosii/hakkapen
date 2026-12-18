# Sources are ordered RAG, translation, then web

The user's latest clarification on 2026-12-18 supersedes ADR-0024's complete
ban on translation/web fallbacks. First query mcp__ragflow__ragflow_retrieval.
If sufficient, stop and offer candidates. If missing, failed or insufficient,
try the translation tools; only if still insufficient use search_web/read_url.
The prompt explains the reason for escalation and labels each source type.

The run's first model call forces retrieval when available. Until it completes,
the execution middleware refuses translators and web tools. Afterwards the
model may stop with RAG candidates or use translation; web schemas remain hidden
and execution is refused until translation completes. Missing tool stages are
reported explicitly and count as unavailable. This ordering is enforced even
if a stale tool list accidentally exposes search_web. Model reasoning judges
whether results are sufficient; it must not call every source just to finish
the sequence. Unknown tools are always denied.

Translation and search results also receive selection/rating panels. Translation
suggestions are labelled as such, web snippets retain title and URL, and feedback
is validated against the stored tool output, as with RAG candidates. Selection
does not automatically approve a new dictionary entry. Voice automatic translation
remains disabled while candidates are being compared.

The running remote API was tested with「眾庄人的籤筒是甚麼意思？」and its stored
tool trace contained search_web with no RAG tool. Local changes cannot change
that remote process: deploy the backend and frontend together and repeat the
live trace after deployment. No meaning of that phrase was inferred or added
as a verified entry from this test.
