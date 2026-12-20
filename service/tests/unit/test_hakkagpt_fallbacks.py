import json
import httpx
import pytest

from hakka_service.hakkagpt_fallbacks import HakkaGPTFallbacks
from hakka_service.local_pipeline import LocalPipeline
from hakka_service.answer_text import direct_answer
from hakka_service.pronoun_rules import PRONOUN_RULE, review_pronouns
from hakka_service.retrieval_queries import literal_translation_request


@pytest.mark.parametrize('task', ['詞彙查詢', '語法查詢', '造句', '文學創作', '研究輔助', '客家文史典故'])
async def test_scenario_boilerplate_does_not_turn_a_question_into_literal_translation(task):
    question = f'任務：{task}\n\n客語腔調：四縣。\n\n資料不足時依序使用翻譯，最後才搜尋網路。\n\n我的內容：\n「擐雞酒」的歷史背景是什麼？'
    assert not literal_translation_request(question)
    client, seen = remote('hakka_translate', '客語（四縣）：擐雞酒')
    result = await client.translate(question)
    assert not result.adequate and result.status == 'translated_context'
    assert '<text>擐雞酒</text>' in json.loads(seen[1].content)['text']


async def test_translation_uses_selected_scenario_dialect_and_context():
    question = '任務：文句翻譯\n\n客語腔調：海陸。\n\n情境：孫女傳訊息給阿婆，語氣親切。\n\n請做華語轉客語。\n\n我的內容：\n明天下午市場見面。'
    client, seen = remote('hakka_translate', '客語（海陸）：天光日當晝市場見面。')
    result = await client.translate(question)
    assert result.adequate and result.units[0]['dialect'] == 'hailu'
    assert json.loads(seen[0].content) == {'dialect': 'hailu'}
    prompt = json.loads(seen[1].content)['text']
    assert '孫女傳訊息給阿婆' in prompt and '翻成海陸客語' in prompt


async def test_reverse_scenario_translation_requests_mandarin_tool():
    question = '任務：日常生活翻譯\n\n請做客語轉華語。\n\n我的內容：\n𠊎轉屋下。'
    client, seen = remote('hakka_to_chinese', '華語：我回家。')
    result = await client.translate(question)
    assert result.adequate and result.text == '我回家。' and result.units[0]['language'] == 'zh'
    assert '請只呼叫 hakka_to_chinese' in json.loads(seen[1].content)['text']

async def test_direct_hailu_request_sends_real_dialect_and_requests_pinyin():
    client,seen=remote('hakka_translate','客語（海陸）：阿婆在屋下。\n拼音：actual-service-reading')
    result=await client.translate('請將「阿婆在屋下」翻成海陸客語並附拼音')
    assert json.loads(seen[0].content)=={'dialect':'hailu'}
    assert 'include_pinyin=True' in json.loads(seen[1].content)['text']
    assert result.pinyin['dialect']=='hailu' and result.pinyin['text']=='actual-service-reading'
    assert not result.pinyin['verified']

async def test_wrong_dialect_tool_response_is_not_relabelled():
    client,_=remote('hakka_translate','客語（四縣）：阿婆在屋下。')
    result=await client.translate('請將「阿婆在屋下」翻成海陸客語')
    assert result.status=='invalid_response' and not result.adequate


async def test_web_receives_translation_only_as_an_unverified_search_hint():
    client, seen = remote('search_web', json.dumps([{'url': 'https://example.test/culture', 'snippet': '可核對的文化資料'}]))
    result = await client.search_with_context('某個客家習俗的由來是什麼？', '上一階段的譯文')
    assert result.adequate
    prompt = json.loads(seen[1].content)['text']
    assert '上一階段的譯文' in prompt and '不是已查證的文化史實' in prompt


@pytest.mark.parametrize('source,raw,corrected', [
    ('我對鄰居說我們這一家三口明天回老家，不包含鄰居。', '𫣆天光日轉屋下。', '𠊎兜天光日轉屋下。'),
    ('我邀請你，我們兩個明天一起去。', '𠊎兜天光日共下去。', '𫣆天光日共下去。'),
    ('前一句我們指我家，不含你；後一句我們指我和你。', '𫣆先食飯，𠊎兜再去行。', '𠊎兜先食飯，𫣆兜再去行。'),
])
async def test_pronoun_review_preserves_everything_except_contextual_plural_forms(source, raw, corrected):
    async def compose(prompt):
        assert PRONOUN_RULE in prompt and source in prompt
        return json.dumps({'text': corrected, 'needs_context': False}), [], [], {}
    text, review = await review_pronouns(source, raw, compose, '四縣')
    assert text == corrected and review == {'status': 'reviewed', 'changed': True}


@pytest.mark.parametrize('raw,invalid', [
    ('𫣆天光日轉屋下。', '𠊎兜今晡日轉屋下。'),  # Changing time is forbidden.
    ('𠊎天光日轉屋下。', '𫣆天光日轉屋下。'),  # Singular is not plural.
    ('𫣆天光日轉屋下。', '𠊎等天光日轉屋下。'),  # South Sixian cannot leak into Sixian.
])
async def test_pronoun_review_rejects_unrelated_or_wrong_dialect_edits(raw, invalid):
    async def compose(_): return json.dumps({'text': invalid, 'needs_context': False}), [], [], {}
    text, review = await review_pronouns('我們的說法', raw, compose, '四縣')
    assert text == raw and review['status'] == 'unavailable'


async def test_ambiguous_we_requests_context_instead_of_proceeding_to_web():
    client, seen = remote('hakka_translate', '客語（四縣）：𫣆天光日出發。')
    async def compose(_): return json.dumps({'text': '𫣆天光日出發。', 'needs_context': True}), [], [], {}
    client.pronoun_reviewer = compose
    result = await client.translate('請把「我們明天出發」翻成客語')
    assert result.adequate and result.status == 'clarification'
    assert '包含聽話者嗎' in result.text and not result.units
    assert PRONOUN_RULE in json.loads(seen[1].content)['text']


async def test_passage_translation_keeps_raw_tool_evidence_after_pronoun_correction():
    client, _ = remote('hakka_translate', '客語（四縣）：𫣆天光日出發。')
    async def compose(_): return json.dumps({'text': '𠊎兜天光日出發。', 'needs_context': False}), [], [], {}
    client.pronoun_reviewer = compose
    result = await client.translate_passage('我們家明天出發，不包括聽話者。')
    assert result.text == '𠊎兜天光日出發。' and result.adequate
    assert result.evidence['raw_translation'] == ['客語（四縣）：𫣆天光日出發。']
    assert result.evidence['pronoun_review']['changed'] is True


async def test_draft_passage_retries_timeout_once_and_preserves_dialect_and_pinyin():
    client,_=remote('hakka_translate','')
    prompts=[]
    async def ask(prompt,**settings):
        prompts.append((prompt,settings))
        if len(prompts)==1:raise httpx.ReadTimeout('fixture timeout')
        return '',['hakka_translate'],[{'name':'hakka_translate','output':'客語（海陸）：阿婆在屋下。\n拼音：actual-reading'}],{}
    client._ask=ask
    result=await client.translate_passage('阿婆在家。','hailu',True)
    assert result.adequate and len(prompts)==2 and prompts[0]==prompts[1]
    assert result.pinyin['dialect']=='hailu' and result.pinyin['text']=='actual-reading'
    assert result.evidence['attempts'][0]['status']=='timeout'


async def test_draft_passage_does_not_retry_unauthorized_response():
    client,_=remote('hakka_translate','');calls=[]
    async def ask(*args,**kwargs):
        calls.append(1)
        response=httpx.Response(401,request=httpx.Request('POST','https://fixture.test'))
        raise httpx.HTTPStatusError('unauthorized',request=response.request,response=response)
    client._ask=ask
    result=await client.translate_passage('阿婆在家。')
    assert result.status=='unauthorized' and len(calls)==1


async def test_duplicate_tool_translations_are_displayed_only_once():
    client, _ = remote('hakka_translate', '')
    async def ask(*_, **__):
        return '', ['hakka_translate', 'hakka_translate'], [
            {'name': 'hakka_translate', 'output': '客語：𫣆共下去。'},
            {'name': 'hakka_translate', 'output': '客語（四縣）：𫣆共下去。'}], {}
    client._ask = ask
    result = await client.translate('請把「我們一起去」翻成客語')
    assert result.text == '𫣆共下去。'


def remote(tool, output, reply='**直接答案**\n來源：https://example.test/source'):
    seen=[]
    def handler(request):
        seen.append(request)
        assert request.headers['authorization']=='Bearer fixture-api-key'
        if request.url.path.endswith('/sessions'):
            return httpx.Response(201,json={'session_id':'fixture-session'})
        if request.url.path.endswith('/text/stream'):
            return httpx.Response(200,headers={'content-type':'text/event-stream'},text='event: final\ndata: '+json.dumps({'status':'completed','reply':reply})+'\n\n')
        return httpx.Response(200,json={'items':[{'role':'assistant','content':[
            {'type':'tool_call','name':tool},{'type':'tool_result','name':tool,'output':[{'type':'text','text':output}]}]}]})
    return HakkaGPTFallbacks('https://hakkagpt.test','fixture-api-key',transport=httpx.MockTransport(handler)),seen


async def test_translation_uses_hakkagpt_key_and_actual_tool_output():
    client,seen=remote('hakka_translate','客語（四縣）：這艘太空船天光日出發')
    result=await client.translate('請把「這艘太空船明天出發」翻成客語')
    assert result.adequate and result.text=='這艘太空船天光日出發'
    assert result.units[0]['language']=='hak'
    assert result.evidence['remote_tools']==['hakka_translate']
    assert 'fixture-api-key' not in json.dumps(result.evidence)
    assert len(seen)==3


async def test_generated_passage_sets_real_hailu_session_and_reads_tool_output():
    client, seen = remote('hakka_translate', '客語（海陸）：𠊎聽阿婆講話。', reply='不能當翻譯結果的模型文字')
    result = await client.translate_passage('我聽阿婆說話。', 'hailu')
    assert result.adequate and result.text == '𠊎聽阿婆講話。'
    assert json.loads(seen[0].content) == {'dialect': 'hailu'}
    assert result.evidence['raw_translation'] == ['客語（海陸）：𠊎聽阿婆講話。']


async def test_generated_passage_rejects_wrong_dialect_and_wrong_tool():
    client, _ = remote('hakka_translate', '客語（四縣）：這是四縣。')
    assert not (await client.translate_passage('文字', 'hailu')).adequate
    client, _ = remote('search_web', '[]')
    assert (await client.translate_passage('文字')).status == 'order_violation'


async def test_general_question_translation_is_context_not_a_final_answer():
    client,_=remote('hakka_translate','客語（四縣）：望遠鏡')
    result=await client.translate('請介紹韋伯太空望遠鏡的用途')
    assert not result.adequate and result.status=='translated_context'


async def test_how_to_say_is_not_accepted_as_a_literal_translation_answer():
    client,seen=remote('hakka_translate','客語（四縣）：東挖西補')
    result=await client.translate('挖東牆補西牆，客家話可以怎麼說')
    assert not result.adequate and result.status=='translated_context'
    prompt=json.loads(seen[1].content)['text']
    assert '<text>挖東牆補西牆</text>' in prompt
    assert '客家話可以怎麼說' not in prompt


async def test_search_requires_real_search_results_and_hides_citations():
    output=json.dumps([{'title':'來源標題','url':'https://example.test/info','snippet':'實際資料摘要'}])
    client,_=remote('search_web',output)
    result=await client.search('問題')
    assert result.adequate and result.text=='直接答案'
    assert result.evidence['remote_tools']==['search_web']
    assert result.sources[0]['url']=='https://example.test/info'


async def test_out_of_stage_remote_call_is_not_accepted():
    client,_=remote('search_web','[]')
    result=await client.translate('請把「測試句子」翻成客語')
    assert result.status=='order_violation' and not result.adequate


async def test_no_search_hit_is_not_misreported_as_success():
    client,_=remote('search_web','[]')
    assert not (await client.search('問題')).adequate


def test_answer_cleanup_preserves_meaning_but_hides_source_annotations():
    assert direct_answer('**火缽添油**\n喻火上加油。[1]\n來源：字典，第1255列。')=='火缽添油\n喻火上加油。'
    assert direct_answer('答案\n\n參考資料\nhttps://example.test')=='答案'
    assert direct_answer('火缽添油，形容火上加油。來源：熟語典。')=='火缽添油，形容火上加油。'


async def test_service_authorization_errors_are_not_reported_as_no_dictionary_evidence():
    from hakka_service.local_pipeline import Answer
    class EmptyKnowledge:
        available = True
        def search(self, question): return []
    remote = HakkaGPTFallbacks('https://hakkagpt.test', 'fixture-secret', transport=httpx.MockTransport(lambda _: httpx.Response(401, json={'error': 'invalid_key'})))
    async def stage(*_): pass
    answer, trace = await LocalPipeline(EmptyKnowledge(), translate=remote.translate, search=remote.search).answer('詔安有關雞酒的習俗', stage)
    assert answer.status == 'service_unavailable' and '授權失敗' in answer.text
    assert '請換個說法' not in answer.text
    assert [item['stage'] for item in trace] == ['mcp__ragflow__ragflow_retrieval', 'hakka_translate', 'search_web']
    assert trace[-1]['evidence']['http_status'] == 401
    assert 'fixture-secret' not in json.dumps(trace)


async def test_failed_search_tool_is_not_misreported_as_an_empty_search():
    client, seen = remote('search_web', '網路搜尋目前沒有可用的服務或查詢失敗。')
    result = await client.search('詔安有關雞酒的習俗')
    assert not result.adequate and result.status == 'unavailable'
    assert len(seen) == 6  # One bounded retry, each with its own session.
    assert len(result.evidence['attempts']) == 2


async def test_transient_search_failure_recovers_before_reporting_failure():
    client, _ = remote('search_web', '[]')
    answers = [('', ['search_web'], [{'name': 'search_web', 'output': '網路服務暫時無法使用。'}], {}),
               ('依搜尋資料整理的習俗說明', ['search_web'], [{'name': 'search_web', 'output': json.dumps({'results': [{'url': 'https://example.test/custom', 'snippet': '實際文化資料'}]})}], {})]
    async def ask(*_, **__): return answers.pop(0)
    client._ask = ask
    result = await client.search('詔安有關雞酒的習俗')
    assert result.adequate and result.status == 'found'
    assert [row['status'] for row in result.evidence['attempts']] == ['unavailable', 'found']


async def test_genuine_empty_search_does_not_retry_or_invent_an_answer():
    client, seen = remote('search_web', '[]')
    result = await client.search('不存在的資料')
    assert result.status == 'no_match' and not result.adequate
    assert len(seen) == 3
