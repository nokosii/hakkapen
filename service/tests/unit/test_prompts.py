"""The RAG-first review policy replaces direct translation for all questions."""
import pytest
from hakka_service.prompts import SYSTEM_PROMPT, dialect_section, voice_answer_section

@pytest.mark.parametrize("rule", [
    "mcp__ragflow__ragflow_retrieval", "RAG → translate → web", "保留完整詞", "來源", "逐字引自本次工具結果",
    "直接回答問題", "不要求使用者選擇答案或評分", "華語詞義反查客語", "查無結果", "不可自行推測", "不使用星號",
])
def test_rag_first_rules(rule):
    assert rule in SYSTEM_PROMPT

@pytest.mark.parametrize(("dialect", "label"), [("sixian", "四縣"), ("hailu", "海陸")])
def test_each_run_states_the_session_dialect(dialect, label):
    assert dialect_section(dialect) == f"# 本對話設定\n- 客語腔調：{label}（{dialect}）"

def test_voice_does_not_request_direct_translation():
    assert "不要直接翻譯整段回覆" in voice_answer_section("hak")
