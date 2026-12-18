import os
from pathlib import Path
import pytest

from hakka_service.priority_knowledge import PriorityKnowledge
from hakka_service.retrieval_queries import meaning_target
from hakka_service.local_pipeline import LocalPipeline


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
