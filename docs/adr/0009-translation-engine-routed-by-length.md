# Translation engine is chosen by input length inside the tool

`_post_translate` (`hakkagpt/tools/translate.py`) picks the Gohakka Pro engine from the input length: `model` for 11–50 characters and `dict` otherwise. The agent never sees or chooses the engine. Input is capped at `MAX_TRANSLATE_TEXT_LENGTH = 300` characters, counted as Python code points, and the cap is checked before the API key is read.

The length bands are a product decision. The 300 cap comes from a measurement against the real API on 2026-07-18: 300 characters was accepted and 301 returned HTTP 400. That is not a documented upstream contract, so re-measure if the service changes. The engine is an internal transport detail and is not exposed as a tool argument, so the agent cannot pick a wrong one. There is no fallback engine, no automatic splitting and no truncation. Longer text is rejected with a fixed error.
