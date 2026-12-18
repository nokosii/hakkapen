import os
from pathlib import Path

from hakka_service.priority_knowledge import PriorityKnowledge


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
