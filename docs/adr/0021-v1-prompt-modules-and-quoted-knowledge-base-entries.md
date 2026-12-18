# V1 prompt modules work inside the Hakka output rules; synonym-table entries may be quoted in synonym answers

#37 adds two prompt modules to the V1 system prompt, `hakka-style-rhythm-rewriter` (style, persona and rhythm rewriting) and `hakka-rhetoric-diagnostics` (rhetoric analysis and enhancement), taken from the closing-report specs. It also adds 40,000 synonym pairs to the knowledge base so the assistant can answer "what are the similar words for 同".

- Each module lives in its own file under `hakkagpt/agents/prompt_modules/` and is rendered into `SYS_PROMPT` between the core rules and the limits. The model applies a module only when the request matches it, and at most one module per reply.
- The modules do not loosen ADR-0007 or ADR-0008. Hakka in the result sections comes verbatim from `hakka_translate`, whose input must be plain Mandarin. The spec's syntax and rhythm rules shape the Mandarin draft and the Mandarin explanation; they never justify editing tool output. Hakka words in the analysis come only from the user's text or this turn's tool output, never from a knowledge-base entry, the module text or its examples.
- Narrow exception to ADR-0007, in text mode, decided by the user (decision Q-37-KBQUOTE r1, answer A, 2026-11-26): only when answering a synonym / similar-word question, entries of the 《客語同義詞對照》 document may be quoted verbatim, with their dialect. No pinyin unless the user asks (then ADR-0008 applies), and no new Hakka sentences built from them. Without this, the synonym lookup the ticket asks for ("摎" for "同") cannot be answered.
- Everything else is unchanged: ordinary headword lookups ("X 的客語怎麼講"), other knowledge-base content and all module output still get their Hakka from `hakka_translate` / `hakka_to_chinese`.
- The synonym pairs are one new `table` document in the existing dataset `hk01`, so the existing single `dataset_id` in the prompt covers them.

## Consequences

- When the user gives Hakka text (sixian or hailu) to analyse or rewrite and names no dialect, the reply keeps the dialect of that text instead of the sixian default.
- The translation tools produce only sixian and hailu. Requests for 大埔, 饒平, 詔安 or 南四縣 get an explicit notice and a sixian (or hailu) result. A rhetoric diagnosis of such a text quotes the original as is, so that reply has two dialects.
- What the translator returns is final. If it drops a line break, a pause mark or a rhetorical device, the reply says so in Mandarin instead of fixing it.
- Like ADR-0007, all of this is enforced by the prompt only; `tests/unit/test_prompt_modules.py` pins the wording.
