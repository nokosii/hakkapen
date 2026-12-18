import json
import os

import pytest

from hakka_service.writing import WritingPolisher, WritingUnavailable
from hakka_service.priority_knowledge import PriorityKnowledge


class Knowledge:
    available = True
    def __init__(self, terms=None): self.terms = terms or []; self.queried = False
    def writing_terms(self, draft): self.queried = True; return self.terms


def composer(knowledge, text, *, tools=None, faithful=True):
    prompts = []
    async def compose(prompt):
        assert knowledge.queried  # No remote generation before dictionary retrieval.
        prompts.append(prompt)
        payload = {'text': text} if len(prompts) % 2 else {'faithful': faithful, 'reason': '語意比較'}
        return json.dumps(payload, ensure_ascii=False), tools or [], [], {'remote_tools': tools or []}
    return compose, prompts


async def test_full_draft_dictionary_then_edit_then_meaning_review():
    knowledge = Knowledge([{'headword': '火缽添油', 'meaning': '喻火上加油', 'id': 'real-row'}])
    compose, prompts = composer(knowledge, '他很生氣，我卻火缽添油。')
    result = await WritingPolisher(knowledge, compose).polish('他很生氣，我卻火上加油。')
    assert [step['stage'] for step in result['trace']] == ['priority_knowledge', 'polish', 'meaning_review']
    assert result['terms'] == [{'word': '火缽添油', 'meaning': '喻火上加油'}]
    assert 'real-row' in prompts[0] and '原稿' in prompts[1]


async def test_explicit_headword_alternatives_are_attested():
    knowledge = Knowledge([{'headword': '慢話先贏∕慢喂先贏', 'meaning': '後說者贏', 'id': 'actual-row'}])
    compose, _ = composer(knowledge, '阿婆說，慢話先贏。')
    result = await WritingPolisher(knowledge, compose).polish('阿婆說，後說者贏。')
    assert result['terms'][0]['word'] == '慢話先贏'


async def test_no_hit_still_edits_without_misreporting_a_dictionary_term():
    knowledge = Knowledge(); compose, _ = composer(knowledge, '我把今天的想法寫進筆記裡。')
    result = await WritingPolisher(knowledge, compose).polish('我在筆記裡寫下今天的想法。')
    assert not result['knowledge_matched'] and result['terms'] == []
    assert result['trace'][0]['status'] == 'no_match'


async def test_numeric_change_and_tool_violation_do_not_return_a_rewrite():
    knowledge = Knowledge(); compose, prompts = composer(knowledge, '我買了3本書。')
    with pytest.raises(WritingUnavailable, match='數字'):
        await WritingPolisher(knowledge, compose).polish('我買了2本書。')
    assert len(prompts) == 1
    compose, _ = composer(knowledge, '文字', tools=['search_web'])
    with pytest.raises(WritingUnavailable, match='文字編輯模式'):
        await WritingPolisher(knowledge, compose).polish('原稿')


async def test_meaning_change_is_rejected_and_draft_not_mutated():
    knowledge = Knowledge(); compose, _ = composer(knowledge, '我去了學校。', faithful=False)
    draft = '我沒有去學校。'
    with pytest.raises(WritingUnavailable, match='原意檢查'):
        await WritingPolisher(knowledge, compose).polish(draft)
    assert draft == '我沒有去學校。'


async def test_failed_meaning_review_is_repaired_once_then_reviewed_again():
    knowledge = Knowledge(); calls = []
    outputs = [({'text': '我去了學校。'}), ({'faithful': False, 'reason': '否定被改變'}),
               ({'text': '我並沒有去學校。'}), ({'faithful': True, 'reason': '保留否定'})]
    async def compose(prompt):
        calls.append(prompt)
        return json.dumps(outputs[len(calls)-1], ensure_ascii=False), [], [], {'remote_tools': []}
    result = await WritingPolisher(knowledge, compose).polish('我沒有去學校。')
    assert result['text'] == '我並沒有去學校。'
    assert '否定被改變' in calls[2]
    assert [attempt['passed'] for attempt in result['trace'][-1]['attempts']] == [False, True]


async def test_unavailable_knowledge_stops_before_remote_generation():
    knowledge = Knowledge(); knowledge.available = False
    compose, prompts = composer(knowledge, '不可回傳')
    with pytest.raises(WritingUnavailable, match='熟語典'):
        await WritingPolisher(knowledge, compose).polish('原稿')
    assert prompts == []


def test_live_index_matches_phrases_at_the_end_of_long_manuscript():
    database = os.getenv('HAKKA_TEST_PRIORITY_DATABASE')
    if not database: pytest.skip('Set HAKKA_TEST_PRIORITY_DATABASE to test real dictionary')
    matches = PriorityKnowledge(database).writing_terms('今天在寫文章。' * 300 + '他本來很生氣，我卻火上加油。')
    assert '火缽添油' in [row['headword'] for row in matches]
