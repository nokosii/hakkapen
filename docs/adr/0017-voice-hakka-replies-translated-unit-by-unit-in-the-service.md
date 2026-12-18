# Spoken Hakka replies are translated unit by unit inside the Agent Service

In voice mode the assistant answers in the language the user spoke (V2-VOICE-LANG). For a Hakka turn the assistant still writes Mandarin. The Agent Service cuts the streamed reply into units (sentence ends; at most 300 characters each), translates each unit with Gohakka Pro into the session's dialect (`sixian` or `hailu`, per session, default `sixian`), and only then sends it to the stream, the voice worker and the stored display copy. The voice worker speaks each unit with gohakka-infra Hakka speech synthesis in the same dialect.

- Hakka text still comes only from the translation service (ADR-0007). The engine is chosen by length as in text mode (ADR-0009), not fixed to `dict` as in Morari.
- A unit whose translation call fails (timeout, network error, error status, malformed or empty result) is spoken in Mandarin and marked "此段為華語" in captions, stream events and history; the next unit is translated again (V2-HAKFAIL). Translation quality is not judged. Repeated failures are logged and turn health to degraded.
- What AgentScope keeps (session state, model context) stays Mandarin, so the next turn's context is Mandarin.

We chose service-side translation over letting the model call the translation tool in voice turns because units can be translated while the reply is still streaming, every client (browser captions, voice worker, history) sees the same Hakka text, and a failed unit can fall back without ending the turn.

## Consequences

- Hakka voice turns carry per-unit language markers that clients must show.
- Morari reads the dialect once at process start; V2 must read it from the session for translation, recognition and synthesis.
- Amended by [ADR-0020](0020-quoted-hakka-in-voice-replies-stays-verbatim.md): Hakka the assistant quotes verbatim in `⟦…⟧` is not translated again.
