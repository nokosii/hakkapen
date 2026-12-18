import json
import httpx
import pytest

from hakka_service.hakkagpt_fallbacks import HakkaGPTFallbacks
from hakka_service.local_pipeline import LocalPipeline
from hakka_service.answer_text import direct_answer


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
