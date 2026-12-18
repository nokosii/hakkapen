import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from hakka_service.priority_knowledge import PriorityKnowledge
from hakka_service.rag_first import RETRIEVAL_TOOL


@pytest.fixture
def imported_knowledge():
    path = os.environ.get('HAKKA_TEST_PRIORITY_DATABASE')
    if not path or not Path(path).is_file():
        pytest.skip('Set HAKKA_TEST_PRIORITY_DATABASE for original-source import validation')
    return PriorityKnowledge(path)


def test_meaning_query_finds_original_idiom_without_hakka_query_alias(imported_knowledge):
    results = imported_knowledge.search('形容火上加油的客語有哪些')
    assert results[0]['headword'] == '火缽添油'
    assert results[0]['document_name'] == '徐兆泉客語熟語典'
    assert results[0]['source_row'] == 1255
    assert '喻火上加油' in results[0]['meaning']
    assert '燒爐添炭' in {row['headword'] for row in results}
    assert all(row['document_name'] != '徐兆泉四縣腔辭典' for row in results)
    assert all('火上加油' in row['content'] for row in results)


def test_only_idiom_dictionary_is_retained(imported_knowledge):
    sources = imported_knowledge.sources()
    assert len(sources) == 1
    assert [source['priority'] for source in sources] == [1]
    assert sources[0]['source_name'] == '徐兆泉客語熟語典'
    assert all(len(source['sha256']) == 64 and source['source_rows'] > 0 for source in sources)
    assert sum(source['source_rows'] for source in sources) == 7665
    assert sum(source['chunks'] for source in sources) == 7665


def test_unknown_query_does_not_manufacture_a_hit(imported_knowledge):
    assert imported_knowledge.search('不存在的測試詞彙QZXV997103') == []


def test_idiom_question_returns_actual_dictionary_expressions_not_a_translated_question(imported_knowledge):
    rows = imported_knowledge.search('挖東牆補西牆，客家話可以怎麼說')
    assert {row['headword'] for row in rows} == {'拆東籬補西壁','挷東籬補西壁','扯衫帕補背囊','拆眠帳來做荷包'}
    assert all(row['document_name']=='徐兆泉客語熟語典' for row in rows)
    assert all('客話做得' not in row['headword'] for row in rows)


def test_missing_database_is_explicitly_unavailable(tmp_path):
    knowledge = PriorityKnowledge(tmp_path / 'missing.sqlite3')
    assert not knowledge.available
    assert knowledge.search('火上加油') == []


async def test_actual_assistant_tool_searches_priority_sources_without_remote_calls(imported_knowledge):
    from hakka_service.assistant_tools import AssistantTools
    from hakka_service.settings import ServiceSettings
    settings = ServiceSettings(database_url='postgresql+asyncpg://unused/unused', redis_url='redis://unused',
                               priority_kb_path=str(imported_knowledge.path))
    tools = AssistantTools(settings, engine=None, run_db=None)
    async def forbidden():
        raise AssertionError('Remote RAG must not be contacted on a priority hit')
    tools.ragflow.tools = forbidden
    built = await tools.build('local-test', 'local-session', 'sixian')
    retrieval = next(tool for tool in built if tool.name == RETRIEVAL_TOOL)
    result = await retrieval(question='形容火上加油的客語有哪些')
    body = json.loads(result.content[0].text)
    assert body['backend'] == 'local_priority'
    assert body['data']['chunks'][0]['headword'] == '火缽添油'
