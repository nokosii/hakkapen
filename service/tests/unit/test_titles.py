"""V1's title rules, applied to whatever the title model answers."""
import pytest

from hakka_service.titles import build_title_prompt, normalize_title


@pytest.mark.parametrize("raw, title", [
    ("客語問候", "客語問候"),
    ("「客語問候」。", "客語問候"),
    ('**"Hakka greetings"**', "Hakka greetings"),
    ("  How to say hello in Hakka  ", "How to say hello in Hakka"),
    ("一二三四五六七八九十一二三四五六", "一二三四五六七八九十一二三四五六"),
])
def test_titles_are_unwrapped_and_kept_within_v1_limits(raw, title):
    assert normalize_title(raw) == title


@pytest.mark.parametrize("raw", ["", "   ", "「」", None, "一二三四五六七八九十一二三四五六七",
                                 "one two three four five six seven"])
def test_empty_or_too_long_titles_are_refused(raw):
    assert normalize_title(raw) is None


def test_the_prompt_carries_only_the_first_message():
    prompt = build_title_prompt("「你好」客語怎麼講？")
    assert "<first_user_message>\n「你好」客語怎麼講？\n</first_user_message>" in prompt
    assert "at\n  most 16 Unicode code points" in prompt
