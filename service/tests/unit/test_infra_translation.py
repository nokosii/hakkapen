import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from hakka_service.infra_translation import InfraTranslation,translation_input
from hakka_service.local_pipeline import Answer,LocalPipeline
from hakka_service.priority_knowledge import PriorityKnowledge

SEED=Path(__file__).resolve().parents[3]/'deploy/render/seed/priority-knowledge.sqlite3'


class Legacy:
    def __init__(self):self.calls=[]
    async def translate(self,question):
        self.calls.append(question)
        return Answer('備援譯文',adequate=True,status='translated')


def adapter(*,count=3,status=200,change=None):
    requests=[];legacy=Legacy()
    def handler(request):
        requests.append(request)
        form={key:value[0] for key,value in parse_qs(request.content.decode()).items()}
        reverse=form['source']=='hakka'
        texts=['今天天氣很好。','今天天氣真好。','今日天氣很好。'] if reverse else ['今晡日天時當好。','今晡日天時盡好。','今晡日好天。']
        weights={1:[1.0],2:[.6,.4],3:[.6,.3,.1]}[count]
        body={'object':'translation','source':form['source'],'target':'mandarin' if reverse else 'hakka','dialect_id':form['dialect_id'],'text':texts[0],'model_id':'test-model','request_id':'test-request','candidates':[{'text':text,'probability':weight} for text,weight in zip(texts[:count],weights)]}
        if change:change(body)
        return httpx.Response(status,json=body)
    return InfraTranslation('https://infra.test','test-token',legacy,transport=httpx.MockTransport(handler)),requests,legacy


async def stage(*_):pass


async def test_short_translation_requests_three_and_preserves_all_candidates_after_grounding():
    client,requests,legacy=adapter()
    class Empty:
        available=True
        def search(self,q):return []
    async def forbidden(_):pytest.fail('Adequate translation must stop before web')
    answer,trace=await LocalPipeline(Empty(),translate=client.translate,search=forbidden).answer('請把「今天天氣很好」翻成海陸客語',stage)
    assert len(requests)==1 and not legacy.calls
    assert requests[0].url.path=='/v1/translate'
    assert requests[0].headers['Authorization']=='Bearer test-token'
    assert not requests[0].headers['Content-Type'].startswith('application/json')
    assert parse_qs(requests[0].content.decode())=={'text':['今天天氣很好'],'source':['mandarin'],'dialect_id':['hailu'],'top_k':['3']}
    assert [row['stage'] for row in trace]==['mcp__ragflow__ragflow_retrieval','hakka_translate']
    assert len(answer.candidates)==3 and not answer.citations and answer.grounding_status=='no_hit'
    assert all(row['source_type']=='machine_translation' and row['review_status']=='未經覆核' and row['source_level']=='MT' for row in answer.candidates)
    assert answer.text==answer.candidates[0]['word'] and answer.units[0]['language']=='hak'


async def test_knowledge_hit_never_invokes_infra_translation():
    client,requests,legacy=adapter()
    result,trace=await LocalPipeline(PriorityKnowledge(SEED),translate=client.translate).answer('形容火上加油的客語有哪些',stage)
    assert not requests and not legacy.calls and len(trace)==1
    assert all(row['source_level']=='L1' for row in result.candidates)


async def test_cultural_question_goes_knowledge_translation_then_web_without_machine_answer():
    client,requests,legacy=adapter();observed=[]
    async def web(question):observed.append('web');return Answer('網路查詢回答',adequate=True,status='found')
    result,trace=await LocalPipeline(PriorityKnowledge(SEED),translate=client.translate,search=web).answer('請介紹客庄擐雞酒習俗的由來',stage)
    assert not requests and len(legacy.calls)==1 and observed==['web']
    assert not result.candidates and [row['stage'] for row in trace]==['mcp__ragflow__ragflow_retrieval','hakka_translate','search_web']


@pytest.mark.parametrize('material',['甲'*181,'第一行\n第二行'])
async def test_long_or_multiline_translation_does_not_request_multiple_candidates(material):
    client,requests,legacy=adapter()
    await client.translate('任務：文句翻譯\n客語腔調：四縣\n我的內容：\n'+material)
    assert not requests and len(legacy.calls)==1


async def test_scenario_fields_are_not_sent_as_translation_text():
    client,requests,_=adapter()
    question='任務：日常生活翻譯\n客語腔調：海陸\n情境：提醒家人\n讀者或說話對象：阿婆\n我的內容：\n今天天氣很好。'
    await client.translate(question)
    assert parse_qs(requests[0].content.decode())['text']==['今天天氣很好。']


@pytest.mark.parametrize('count',[1,2])
async def test_server_deduplication_may_return_fewer_without_inventing_candidates(count):
    client,_,_=adapter(count=count)
    result=await client.translate('請把「今天天氣很好」翻成客語')
    assert result.adequate and len(result.candidates)==count


async def test_reverse_translation_candidates_are_mandarin_without_hakka_reading_units():
    client,requests,_=adapter()
    result=await client.translate('請把「今晡日好天」翻成華語')
    assert parse_qs(requests[0].content.decode())['source']==['hakka']
    assert result.units[0]['language']=='zh' and all(row['language']=='zh' for row in result.candidates)


@pytest.mark.parametrize('status',[401,422,503])
async def test_infra_failure_keeps_translation_backup_and_does_not_fake_candidates(status):
    client,_,legacy=adapter(status=status)
    result=await client.translate('請把「今天天氣很好」翻成客語')
    assert result.adequate and len(legacy.calls)==1 and not result.candidates
    assert result.evidence['candidate_translation']['http_status']==status
    assert '單一譯文' in result.translation_notice


@pytest.mark.parametrize('change',[
    lambda body:body.pop('candidates'),
    lambda body:body.update(dialect_id='hailu'),
    lambda body:body.update(text='不相同的第一個譯文'),
    lambda body:body['candidates'][0].update(probability=float('nan')),
    lambda body:body['candidates'][0].update(probability=.1),
])
async def test_invalid_candidate_contract_falls_back_instead_of_mislabelling(change):
    client,_,legacy=adapter(change=change)
    result=await client.translate('請把「今天天氣很好」翻成四縣客語')
    assert len(legacy.calls)==1 and not result.candidates


async def test_pinyin_is_requested_but_never_attached_to_a_different_translation():
    client,_,legacy=adapter()
    async def reading(question):
        legacy.calls.append(question)
        return Answer('另一個譯文',adequate=True,status='translated',pinyin={'text':'different-reading','dialect':'sixian','verified':False,'system':'service'})
    legacy.translate=reading
    result=await client.translate('請把「今天天氣很好」翻成客語並附拼音')
    assert legacy.calls and not result.pinyin['text']
    assert all(not row['pinyin']['text'] for row in result.candidates)


async def test_matching_external_pinyin_can_be_attached_without_claiming_verification():
    client,_,legacy=adapter()
    async def reading(_):return Answer('今晡日天時當好。',adequate=True,status='translated',pinyin={'text':'actual-reading','dialect':'sixian','verified':False,'system':'service'})
    legacy.translate=reading
    result=await client.translate('請把「今天天氣很好」翻成客語並附拼音')
    assert result.pinyin['text']=='actual-reading' and not result.pinyin['verified']
    assert not result.candidates[1]['pinyin']['text']


async def test_both_translation_services_failing_reaches_web_after_knowledge_and_translation():
    client,requests,legacy=adapter(status=503)
    async def failure(_):return Answer('',status='unavailable')
    legacy.translate=failure
    class Empty:
        available=True
        def search(self,_):return []
    async def web(_):return Answer('網路資料',adequate=True,status='found')
    result,trace=await LocalPipeline(Empty(),translate=client.translate,search=web).answer('請把「今天天氣很好」翻成客語',stage)
    assert len(requests)==1 and not result.candidates
    assert [row['stage'] for row in trace]==['mcp__ragflow__ragflow_retrieval','hakka_translate','search_web']


@pytest.mark.parametrize('genre',['poetry','prose'])
async def test_writing_api_uses_single_passage_translation_and_never_calls_multi_candidate_api(tmp_path,genre):
    import importlib.util
    import shutil
    spec=importlib.util.spec_from_file_location('infra_writing_test_server',SEED.parents[3]/'scripts/serve_priority_knowledge.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    database=tmp_path/'knowledge.sqlite3';shutil.copyfile(SEED,database)
    client,requests,_=adapter();passages=[]
    async def compose(_):return json.dumps({'stanzas':[['第一行','第二行'],['第三行','第四行']]} if genre=='poetry' else {'text':'這是完整草稿。'}),[],[],{}
    async def passage(text,dialect):passages.append(text);return Answer(text,adequate=True,status='translated')
    app=module.create_app(database,translate=client.translate,compose=compose,translate_passage=passage)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as local:
        response=await local.post('/writing/generate',json={'topic':'雨天','keywords':'雨聲','genre':genre})
    assert response.status_code==200 and passages and not requests
    assert all(row.get('source_type')!='machine_translation' for row in response.json()['candidates'])


async def test_pronoun_ambiguity_requests_context_before_displaying_candidates():
    client,_,_=adapter()
    async def review(_):return json.dumps({'text':'今晡日天時當好。','needs_context':True}),[],[],{}
    client.pronoun_reviewer=review
    result=await client.translate('請把「我們出發」翻成客語')
    assert result.status=='clarification' and not result.candidates


@pytest.mark.parametrize('question,expected',[
    ('請把「明天一起吃飯」翻成客語','明天一起吃飯'),
    ('請將今天天氣很好翻成海陸客語','今天天氣很好'),
    ('翻譯：今天天氣很好','今天天氣很好'),
])
def test_translation_input_does_not_translate_question_framing(question,expected):
    assert translation_input(question)==expected
