import os
from pathlib import Path
import pytest

from hakka_service.priority_knowledge import PriorityKnowledge
from hakka_service.retrieval_queries import meaning_target
from hakka_service.local_pipeline import LocalPipeline
from hakka_service.local_pipeline import Answer
from hakka_service.knowledge_evidence import KnowledgeEvidenceJudge
import json


def test_bundled_render_dictionary_keeps_original_records_and_reverse_lookup():
    default = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    knowledge = PriorityKnowledge(os.environ.get('HAKKA_TEST_PRIORITY_DATABASE', default))
    sources = knowledge.sources()
    assert len(sources) == 1 and sources[0]['source_name'] == '徐兆泉客語熟語典'
    assert sources[0]['source_rows'] == sources[0]['chunks'] == 7665
    results = knowledge.search('形容火上加油的客語有哪些')
    assert results[0]['headword'] == '火缽添油' and results[0]['source_row'] == 1255
    assert '燒爐添炭' in {row['headword'] for row in results}
    assert {row['headword'] for row in knowledge.search('挖東牆補西牆，客家話可以怎麼說')} == {'拆東籬補西壁', '挷東籬補西壁', '扯衫帕補背囊', '拆眠帳來做荷包'}


@pytest.mark.parametrize('question', [
    '形容丟臉', '如何用客語形容丟臉', '請問如何用客語形容丟臉？',
    '用客家話如何形容丟臉？', '客語怎麼形容丟臉？', '形容丟臉的詞彙',
    '任務：詞彙查詢\n\n客語腔調：四縣。\n\n我的內容：\n如何用客語形容丟臉',
])
async def test_description_frames_find_original_definitions_before_any_fallback(question):
    assert meaning_target(question) == '丟臉'
    path = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    async def forbidden(_): pytest.fail('Dictionary hit must not invoke translation or web')
    async def stage(*_): pass
    answer, trace = await LocalPipeline(PriorityKnowledge(path), translate=forbidden, search=forbidden).answer(question, stage)
    assert answer.adequate and answer.sources[0]['headword'] == '羞頭辱面'
    assert answer.sources[0]['source_row'] == 4265
    assert {'瀉人面皮', '攑頭毋起'} <= {row['headword'] for row in answer.sources}
    assert trace == [{'stage': 'mcp__ragflow__ragflow_retrieval', 'status': 'matched', 'adequate': True}]


@pytest.mark.parametrize('question,target', [('形容不丟臉','不丟臉'), ('如何用客語形容難堪','難堪'), ('形容詞的用法','形容詞的用法')])
def test_frame_removal_keeps_negation_and_does_not_split_the_word_adjective(question, target):
    assert meaning_target(question) == target


def test_unknown_descriptive_meaning_does_not_create_a_dictionary_hit():
    path = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    assert PriorityKnowledge(path).search('如何用客語形容不存在的測試詞彙QZXV997103') == []


@pytest.mark.parametrize('question', [
    '恩人過年是甚麼意思？', '「恩人過年」是什麼意思？', '恩人過年是甚麼意思？請說明詞義與歷史文化背景。',
    '客家義民祭的歷史由來是什麼？', '擐雞酒習俗的由來是什麼？', '鍾肇政的文學作品有哪些文化意義？',
])
async def test_general_cultural_questions_with_insufficient_evidence_follow_every_stage(question):
    path = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    knowledge = PriorityKnowledge(path)
    assert knowledge.search(question) == []
    calls = []
    async def translate(actual):
        assert actual == question
        calls.append('translate')
        return Answer('只有譯文，尚未回答文化問題', adequate=True, status='translated')
    async def search(actual):
        assert actual == question and calls == ['translate']
        calls.append('web')
        return Answer('依實際查得的文化資料回答', adequate=True, status='found')
    async def stage(*_): pass
    answer, trace = await LocalPipeline(knowledge, translate=translate, search=search).answer(question, stage)
    assert answer.adequate and answer.text == '依實際查得的文化資料回答'
    assert '摏上摏下' not in answer.text and '年三夜四' not in answer.text
    assert [item['stage'] for item in trace] == ['mcp__ragflow__ragflow_retrieval', 'hakka_translate', 'search_web']
    assert trace[1]['status'] == 'translated_context' and not trace[1]['adequate']
    assert calls == ['translate', 'web']
    assert len(knowledge.sources()) == 1 and knowledge.sources()[0]['source_rows'] == 7665


async def test_unknown_cultural_phrase_does_not_stop_at_a_partial_new_year_match():
    path = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    async def translate(_): return Answer('翻譯只供參考', status='translated_context')
    async def search(_): return Answer('依查得文化資料回答', adequate=True, status='found')
    async def stage(*_): pass
    answer, trace = await LocalPipeline(PriorityKnowledge(path), translate=translate, search=search).answer('外星人過年是甚麼意思？', stage)
    assert answer.text == '依查得文化資料回答'
    assert [item['stage'] for item in trace] == ['mcp__ragflow__ragflow_retrieval', 'hakka_translate', 'search_web']
    assert trace[0]['status'] == 'no_match'


def test_complete_new_year_idiom_still_matches_the_original_dictionary():
    path = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    assert PriorityKnowledge(path).search('年三夜四是甚麼意思？')[0]['headword'] == '年三夜四'


async def test_dictionary_gloss_must_not_stand_in_for_requested_historical_background():
    path = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    knowledge = PriorityKnowledge(path)
    question = '「年三夜四」這個說法的歷史背景是什麼？'
    assert knowledge.search(question)
    async def compose(prompt):
        assert question in prompt and '單純詞義或例句不足' in prompt
        return json.dumps({'adequate': False, 'indices': [0], 'reason': '片段只有年節時段的詞義，沒有歷史背景'}), [], [], {}
    async def translate(_): return Answer('譯文', status='translated_context')
    async def search(_): return Answer('有依據的歷史說明', adequate=True, status='found')
    async def stage(*_): pass
    answer, trace = await LocalPipeline(knowledge, translate=translate, search=search,
        assess_knowledge=KnowledgeEvidenceJudge(compose).assess).answer(question, stage)
    assert answer.text == '仍待查證的歷史說明'
    assert answer.grounding_status != 'hit'
    assert trace[0]['status'] == 'insufficient'
    assert trace[0]['evidence']['relevance_review']['status'] == 'insufficient'


@pytest.mark.parametrize('value', [ {'adequate': True, 'indices': [99]}, {'adequate': True, 'indices': []}, {'adequate': 'yes', 'indices': [0]} ])
async def test_malformed_relevance_reviews_never_fabricate_support(value):
    async def compose(_): return json.dumps(value), [], [], {}
    selected, evidence = await KnowledgeEvidenceJudge(compose).assess('文化由來', [{'headword': '詞條', 'meaning': '詞義', 'content': '原始片段'}])
    assert selected == [] and evidence['status'] == 'unavailable'


async def test_adequate_relevance_review_returns_only_selected_original_chunks():
    rows = [{'headword': '詞條', 'meaning': '文化背景說明', 'content': '可核對的歷史片段'}]
    async def compose(_): return json.dumps({'adequate': True, 'indices': [0], 'reason': '可直接回答'}), [], [], {}
    selected, evidence = await KnowledgeEvidenceJudge(compose).assess('這個詞的文化背景？', rows)
    assert selected == rows and selected[0] is rows[0] and evidence['status'] == 'adequate'


async def test_partial_candidate_alone_cannot_answer_even_a_simple_word_question():
    class PartialKnowledge:
        available = True
        def search(self, _): return [{'headword': '無關熟語', 'meaning': '只談過年', 'content': '片段', 'match_kind': 'partial'}]
    async def translate(_): return Answer('翻譯參考', adequate=True, status='translated')
    async def search(_): return Answer('網路查核的說明', adequate=True, status='found')
    async def stage(*_): pass
    result, trace = await LocalPipeline(PartialKnowledge(), translate=translate, search=search).answer('某個過年說法是什麼意思？', stage)
    assert result.text == '網路查核的說明'
    assert [item['stage'] for item in trace] == ['mcp__ragflow__ragflow_retrieval', 'hakka_translate', 'search_web']
    assert trace[0]['status'] == 'insufficient'
