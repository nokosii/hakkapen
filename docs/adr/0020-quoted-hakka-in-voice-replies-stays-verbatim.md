# Quoted Hakka in spoken Hakka replies stays verbatim, marked ⟦…⟧

In a Hakka voice turn the assistant writes Mandarin and the Agent Service translates it unit by unit (ADR-0017). When the reply quotes or teaches Hakka ("「做得」是什麼意思？"), that Hakka was translated a second time and changed ("做得" became "做到"). The voice-turn prompt also told the assistant "不要自己寫客語", which contradicted any reply that has to quote Hakka.

We adopt Morari-work#336 (Morari dev `e79d8b78`), now shared through gohakka-kit (#31):

- In a Hakka voice turn the assistant wraps only three kinds of Hakka in `⟦…⟧`: Hakka the user said, Hakka it is teaching, and Hakka a tool or memory returned (a `hakka_translate` result, a knowledge-base entry, a song or place name). Everything else stays Mandarin. It must never make up Hakka.
- The Service never sends marked text to translation and shows and speaks it as written. A marked span is never cut across units, unless it alone is over the 300-character limit; its pieces then stay verbatim. A unit whose other text fails to translate falls back to Mandarin as a whole (V2-HAKFAIL unchanged), marks dropped.
- The marks never reach any output in any turn (live stream, replay, request status, history, the voice worker). Native events and stored messages keep them, so the assistant's context stays what it wrote.

This is a narrow exception to ADR-0007, not a reversal: Hakka text still comes only from the translation service, except Hakka the assistant quotes verbatim that is already Hakka from the user, a tool or memory. Text mode and the pinyin rules (ADR-0008) are unchanged; text-mode prompts never mention the marks.

## Consequences

- The exception is enforced by the prompt, like ADR-0007: nothing in code checks that marked text really came from the user, a tool or memory.
- An unmatched mark is dropped and its text translated as if it were never marked.
- The public API, SSE events and OpenAPI do not change: the marks are removed before anything leaves the Service.
