# User-approved exact headwords take priority over machine translation

On 2026-12-18 the user corrected 啄木鳥 to 啄樹鳥 after a word question was
answered by machine translation. This supersedes ADR-0007/0021 only for exact,
explicitly approved headwords returned by the translation tool. General API
output remains verbatim; there is no sentence-wide replacement or frontend fix.

The deployable snapshot in hakka_service/approved_vocabulary.py is synced with
the canonical ~/.codex/shared/hakka/hakka_manual_overrides.tsv and shared rules.
The tool checks the headword before making an external request and identifies
the source as user correction. Unknown words and sentences still use GoHakka.
The correction has no verified dialect pronunciation or pinyin, so the tool
does not claim either, including when pinyin is explicitly requested. Unsupported
dialects continue through the existing validation. Updating this snapshot requires
an explicit user correction and synchronization with the canonical shared files.

Vocabulary questions query the complete headword, consult the knowledge-base
tools when available, and distinguish translation suggestions from verified entries.
This is a local backend change; it takes effect on the remote service only after deployment.
