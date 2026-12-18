"""Exact headwords approved by the user, synced with the shared Hakka rules.

Canonical source: ~/.codex/shared/hakka/hakka_manual_overrides.tsv.
This deployable snapshot never rewrites substrings in sentences, and contains
no inferred dialect pronunciations or pinyin. See ADR-0023.
"""

APPROVED_HEADWORDS = {"啄木鳥": "啄樹鳥"}


def approved_headword(text: str, include_pinyin: bool = False) -> str | None:
    word = APPROVED_HEADWORDS.get(text.strip())
    if word is None:
        return None
    answer = f"客語：{word}\n來源：使用者校訂詞彙（2026-12-18）；未提供各腔調讀音。"
    if include_pinyin:
        answer += "\n尚無這筆校訂詞的核定拼音，無法提供，不可推測。"
    return answer
