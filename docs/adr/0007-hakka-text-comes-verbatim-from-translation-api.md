# Hakka text shown to users comes verbatim from the translation API

The model writes poor Hakka when left alone: it mixes in POJ (Hokkien romanisation) and wrong characters. Every piece of Hakka text (characters or pinyin) in a reply must therefore come unchanged from the `hakka_translate` / `hakka_to_chinese` tools.

- For creative requests, the model drafts in Chinese first and then translates.
- One dialect is used for the whole reply, sixian (四縣) by default.
- The rule is enforced only by the system prompt ("客語輸出規則" in `hakkagpt/agents/prompts.py`). There is deliberately no regex check or output interception in code: prompt-only enforcement was chosen first, and a code-level guard is to be discussed only if the model is later found ignoring the rule.

## Consequences

- If the prompt rule is broken, nothing in code catches it. Prompt tests (`tests/unit/test_prompts_pinyin.py`) and the QA scenarios under `tests/qa_e2e/` are the only checks.
- Narrow exception ([ADR-0020](0020-quoted-hakka-in-voice-replies-stays-verbatim.md)): in a Hakka voice turn, Hakka the assistant quotes verbatim (from the user, a tool or memory) in `⟦…⟧` is shown as written; it is already Hakka and never model-made.
- Narrow exception ([ADR-0021](0021-v1-prompt-modules-and-quoted-knowledge-base-entries.md)): in text mode, entries of the 《客語同義詞對照》 synonym table may be quoted verbatim, only when answering a synonym question.
