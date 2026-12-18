import json
import pytest
from agentscope.message import TextBlock
from agentscope.tool import ToolChunk
from hakka_service.retrieval_queries import retrieval_queries
from hakka_service.retrieval_queries import literal_translation_request
from hakka_service.ragflow import MeaningRetrieval


def test_mandarin_meaning_question_becomes_meaning_and_headword_searches():
    queries = retrieval_queries('客語熟語典中形容火上加油的客語有哪些?')
    assert queries[0] == '火上加油'
    assert '火缽添油' in queries
    assert any('火上澆油' in query for query in queries)
    assert len(queries) <= 3


def test_hakka_headword_search_also_searches_the_meaning():
    queries = retrieval_queries('火缽添油是甚麼?')
    assert queries[0] == '火缽添油'
    assert any('火上加油' in query for query in queries)


def test_unknown_meaning_is_extracted_without_inventing_a_hakka_answer():
    assert retrieval_queries('客語熟語典中形容十分忙碌的客語有哪些？') == ['十分忙碌']


@pytest.mark.parametrize('question', [
    '挖東牆補西牆，客家話可以怎麼說',
    '挖東牆補西牆有哪些客語的說法',
    '「挖東牆補西牆」的客語怎麼說？',
    '客家話可以怎麼說挖東牆補西牆？',
])
def test_expression_question_keeps_only_the_requested_meaning(question):
    assert retrieval_queries(question)[0] == '挖東牆補西牆'
    assert not literal_translation_request(question)


def test_explicit_sentence_translation_is_still_translation():
    assert literal_translation_request('請把「我家門前有一棵樹」翻成客語。')
    assert retrieval_queries('請把「我家門前有一棵樹」翻成客語。')[0] == '我家門前有一棵樹'


async def test_expansion_retains_filters_and_actual_source_results_only():
    calls = []
    async def retrieve(**kwargs):
        calls.append(kwargs)
        chunks = [{'id':'fire-1', 'document_name':'客語熟語典（測試資料）', 'content':'火缽添油：火上加油。'}] if kwargs['question'] == '火缽添油' else []
        yield ToolChunk(content=[TextBlock(text=json.dumps({'data':{'chunks':chunks}}, ensure_ascii=False))])
    output = [chunk async for chunk in MeaningRetrieval().on_tool_call(None, {'question':'客語熟語典中形容火上加油的客語有哪些?', 'dataset_ids':['fixed'], 'page_size':10}, retrieve)]
    assert len(calls) == 3
    assert all(call['dataset_ids'] == ['fixed'] and call['page_size'] == 10 for call in calls)
    assert len(output) == 1
    # Separate valid JSON blocks, not concatenated JSON or a fabricated answer.
    data = [json.loads(block.text) for block in output[0].content]
    assert sum(len(row['data']['chunks']) for row in data) == 1


async def test_empty_retrieval_stays_empty_despite_a_known_query_alias():
    async def retrieve(**kwargs):
        yield ToolChunk(content=[TextBlock(text='{"data":{"chunks":[]}}')])
    output = [chunk async for chunk in MeaningRetrieval().on_tool_call(None, {'query':'火上加油'}, retrieve)]
    assert all(not json.loads(block.text)['data']['chunks'] for block in output[0].content)
