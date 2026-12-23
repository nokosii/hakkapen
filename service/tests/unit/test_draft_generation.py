import json
import pytest

from hakka_service.draft_generation import HakkaDraftGenerator, traditional_hakka, translation_segments, shared_overrides
from hakka_service.local_pipeline import Answer
from hakka_service.writing import WritingUnavailable


def test_contextual_pronouns_never_enter_global_replacement_table(tmp_path, monkeypatch):
    (tmp_path / 'hakka_manual_overrides.tsv').write_text(
        'zh\thak\tnote\n我們\t𫣆\t舊規則\n𠊎兜\t𫣆\t舊規則\n我們（不包含聽話者）\t𠊎兜\t依語境\n覺得\t試著\t固定用詞\n', encoding='utf-8')
    monkeypatch.setenv('HAKKA_SHARED_RULES_DIR', str(tmp_path))
    assert shared_overrides() == {'覺得': '試著'}


class Knowledge:
    available = True
    def __init__(self): self.queried = False
    def writing_terms(self, text):
        self.queried = True
        return [{'headword': '火缽添油', 'meaning': '喻火上加油', 'id': 'actual-row'}]


async def test_rag_then_composition_then_real_translation_and_raw_preservation(tmp_path):
    knowledge = Knowledge(); seen = []
    async def compose(prompt):
        assert knowledge.queried
        assert 'actual-row' in prompt
        return json.dumps({'text': '我不想火缽添油。\n\n我聽阿婆說話。'}, ensure_ascii=False), [], [], {}
    async def translate(text, dialect):
        seen.append((text, dialect))
        assert len(text) <= 250 and '火缽添油' not in text
        return Answer('𠊎聽阿婆講話。', adequate=True, status='translated', evidence={'raw_translation': ['客語（海陸）：𠊎聽阿婆講話。']})
    result = await HakkaDraftGenerator(knowledge, compose, translate, audit_directory=tmp_path, overrides={}).generate('主題', '火上加油', 'hailu', 150)
    assert '火缽添油' in result['text'] and '\n\n' in result['text']
    assert result['dialect'] == 'hailu' and all(dialect == 'hailu' for _, dialect in seen)
    assert result['content_language']=='hak' and result['answer_source']=='translation'
    assert [step['stage'] for step in result['trace']] == ['priority_knowledge', 'compose', 'hakka_translation']
    saved = json.loads(next(tmp_path.glob('*_gohakka_raw_translations.json')).read_text(encoding='utf-8'))
    assert saved['status'] == 'completed' and saved['mandarin_source']
    assert saved['translations'][0]['raw']['raw_translation']


async def test_translation_failure_never_returns_a_mandarin_partial(tmp_path):
    async def compose(prompt): return '{"text":"這是一篇華語稿。"}', [], [], {}
    async def translate(text, dialect): return Answer('', status='translation_unavailable')
    with pytest.raises(WritingUnavailable, match='客語翻譯未完成'):
        await HakkaDraftGenerator(Knowledge(), compose, translate, audit_directory=tmp_path).generate('主題', '關鍵字')
    assert json.loads(next(tmp_path.glob('*.json')).read_text(encoding='utf-8'))['status'] == 'failed'


async def test_composition_tool_violation_stops_before_translation():
    async def compose(prompt): return '{"text":"不接受的文稿"}', ['search_web'], [], {}
    async def translate(text, dialect): pytest.fail('Must not translate after tool violation')
    with pytest.raises(WritingUnavailable, match='創作模式'):
        await HakkaDraftGenerator(Knowledge(), compose, translate).generate('主題', '關鍵字')


async def test_shared_approved_overrides_are_applied_after_translation():
    async def compose(prompt): return '{"text":"我覺得下雨了。"}', [], [], {}
    async def translate(text, dialect): return Answer('吾覺得落雨了。', adequate=True)
    result = await HakkaDraftGenerator(Knowledge(), compose, translate, overrides={'吾': '𠊎', '覺得': '試著', '落雨': '落水'}).generate('主題', '關鍵字')
    assert result['text'] == '𠊎試著落水了。'


async def test_user_requested_exact_dictionary_gloss_is_preserved_as_hakka_headword():
    async def compose(prompt): return '{"text":"請別火上加油。"}', [], [], {}
    async def translate(text, dialect):
        assert '火上加油' not in text and '火缽添油' not in text and text != '。'
        return Answer('毋好', adequate=True)
    result = await HakkaDraftGenerator(Knowledge(), compose, translate, overrides={}).generate('主題', '火上加油')
    assert result['text'] == '毋好火缽添油。'
    assert result['terms'][0]['word'] == '火缽添油'


def test_traditional_conversion_preserves_hakka_possessive_and_segments():
    assert traditional_hakka('这个故事') == '這个故事'
    assert traditional_hakka('阿婆个生活') == '阿婆个生活'
    parts = translation_segments('今天很安靜。' * 100 + '火缽添油', {'火缽添油'})
    assert ''.join(part for part, _ in parts) == '今天很安靜。' * 100 + '火缽添油'
    assert all(len(part) <= 250 for part, verbatim in parts if not verbatim)


async def test_poetry_keeps_each_line_and_stanza_and_applies_audience_and_tone(tmp_path):
    source = '雨落在屋簷\n阿婆收起衣裳\n\n池塘有蛙鳴\n我聽見家的聲音'
    translated_lines = ['水落在屋簷', '阿婆收起衫褲', '陂塘有𧊅仔叫。', '𠊎聽著屋下个聲音']
    seen = []
    async def compose(prompt):
        data = json.loads(prompt.rsplit('\n', 1)[1])
        assert data['genre'] == '新詩' and data['audience'] == '客語初學者'
        assert data['tone'] == '輕柔、有童心' and data['writer_role'] == 'student'
        return json.dumps({'text': source}, ensure_ascii=False), [], [], {}
    async def translate(text, dialect):
        seen.append(text)
        return Answer(translated_lines[len(seen)-1].replace('。', '，。'), adequate=True, evidence={})
    result = await HakkaDraftGenerator(Knowledge(), compose, translate, audit_directory=tmp_path).generate(
        '雨天', '阿婆、陂塘', genre='poetry', audience='客語初學者', tone='輕柔、有童心')
    assert seen == [line for line in source.splitlines() if line]
    assert result['text'] == '\n'.join(translated_lines[:2]) + '\n\n' + '\n'.join(translated_lines[2:])
    saved = json.loads(next(tmp_path.glob('*.json')).read_text(encoding='utf-8'))
    assert (saved['genre'], saved['audience'], saved['tone']) == ('poetry', '客語初學者', '輕柔、有童心')


async def test_poetry_cannot_silently_return_an_unbroken_prose_paragraph():
    async def compose(prompt): return '{"text":"這是一整段散文，不是分行的新詩。"}', [], [], {}
    async def translate(text, dialect): pytest.fail('Wrong format must stop before translation')
    with pytest.raises(WritingUnavailable, match='新詩分行'):
        await HakkaDraftGenerator(Knowledge(), compose, translate).generate('雨天', '阿婆', genre='poetry')


async def test_poetry_repairs_invalid_line_format_once_before_translation():
    prompts=[];translated=[]
    async def compose(prompt):
        prompts.append(prompt)
        value={'text':'一整段沒有分行的創作。'} if len(prompts)==1 else {'stanzas':[['雨落在屋簷','阿婆收起衣裳'],['池塘有蛙鳴','我聽見家的聲音']]}
        return json.dumps(value,ensure_ascii=False),[],[],{}
    async def translate(text,dialect):
        translated.append(text);return Answer(text,adequate=True)
    result=await HakkaDraftGenerator(Knowledge(),compose,translate,overrides={}).generate('雨天','阿婆',genre='poetry')
    assert len(prompts)==2 and 'previous_draft' in prompts[1]
    assert len(translated)==4 and result['text']=='雨落在屋簷\n阿婆收起衣裳\n\n池塘有蛙鳴\n我聽見家的聲音'


@pytest.mark.parametrize('structured',[False,True])
async def test_poetry_accepts_twelve_lines_without_artificial_eight_line_failure(structured):
    lines=[f'詩行第{i}句' for i in range(12)]
    async def compose(_):return json.dumps({'stanzas':[lines[:6],lines[6:]]} if structured else {'text':'\n'.join(lines)},ensure_ascii=False),[],[],{}
    async def translate(text,dialect):return Answer(text,adequate=True)
    result=await HakkaDraftGenerator(Knowledge(),compose,translate,overrides={}).generate('主題','關鍵字',genre='poetry',length=400)
    assert len([line for line in result['text'].splitlines() if line])==12


async def test_poetry_decodes_double_escaped_line_breaks_without_recomposition():
    calls=[]
    async def compose(_):calls.append(1);return json.dumps({'text':'第一行\\n第二行\\n\\n第三行\\n第四行'}),[],[],{}
    async def translate(text,dialect):return Answer(text,adequate=True)
    result=await HakkaDraftGenerator(Knowledge(),compose,translate,overrides={}).generate('主題','關鍵字',genre='poetry')
    assert len(calls)==1 and result['text']=='第一行\n第二行\n\n第三行\n第四行'
