import os
from pathlib import Path
import pytest

from hakka_service.priority_knowledge import PriorityKnowledge
from hakka_service.retrieval_queries import meaning_target
from hakka_service.local_pipeline import LocalPipeline
from hakka_service.local_pipeline import Answer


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


@pytest.mark.parametrize('question', ['恩人過年是甚麼意思？', '「恩人過年」是什麼意思？', '恩人過年是甚麼意思？請說明詞義與歷史文化背景。'])
async def test_culture_term_uses_traced_correction_instead_of_unrelated_new_year_idioms(question):
    path = Path(__file__).resolve().parents[3] / 'deploy/render/seed/priority-knowledge.sqlite3'
    knowledge = PriorityKnowledge(path)
    assert knowledge.search(question) == []
    async def forbidden(_): pytest.fail('An exact reviewed correction must not be machine-translated or searched again')
    async def stage(*_): pass
    answer, trace = await LocalPipeline(knowledge, translate=forbidden, search=forbidden).answer(question, stage)
    assert answer.adequate and answer.status == 'reviewed_correction'
    assert '農曆新年' in answer.text and '日治時期' in answer.text and '插天山之歌' in answer.text
    assert '摏上摏下' not in answer.text and '年三夜四' not in answer.text
    assert '𠊎等人' not in answer.text  # The suggested spelling has not been verified.
    assert all(unit['language'] == 'zh' for unit in answer.units)
    assert [item['stage'] for item in trace] == ['mcp__ragflow__ragflow_retrieval']
    assert trace[0]['evidence']['source_type'] == 'user_correction_with_background_verification'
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
