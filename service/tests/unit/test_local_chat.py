import json
import uuid

from fastapi import FastAPI
import httpx
import pytest

from hakka_service.local_chat import local_chat_router
from hakka_service.local_pipeline import Answer, LocalPipeline


class EmptyKnowledge:
    available = True
    def search(self, question): return []


async def stages(trace, name, phase, result):
    if phase == 'result': trace.append(name)


async def test_adequate_translation_stops_before_web():
    called = []; trace = []
    async def translation(question):
        called.append('translate'); return Answer('翻譯測試',adequate=True,status='translated')
    async def forbidden(question): raise AssertionError('web must not run')
    result, _ = await LocalPipeline(EmptyKnowledge(),translate=translation,search=forbidden).answer('請翻譯測試',lambda *args:stages(trace,*args))
    assert result.text == '翻譯測試'
    assert trace == ['mcp__ragflow__ragflow_retrieval','hakka_translate']
    assert called == ['translate']


async def test_insufficient_translation_reaches_web_in_order():
    trace=[]
    async def translation(question): return Answer('資料不足',status='unavailable')
    async def web(question): return Answer('網頁測試摘要',adequate=True,status='found')
    result,_=await LocalPipeline(EmptyKnowledge(),translate=translation,search=web).answer('查詢',lambda *args:stages(trace,*args))
    assert trace == ['mcp__ragflow__ragflow_retrieval','hakka_translate','search_web']
    assert result.text == '網頁測試摘要'


async def test_translation_context_is_forwarded_after_knowledge_miss():
    async def translation(_): return Answer('已取得的翻譯線索', status='translated_context')
    async def web(question, hint):
        assert question == '文化典故的由來？' and hint == '已取得的翻譯線索'
        return Answer('經搜尋核對的回答', adequate=True, status='found')
    async def stage(*_): pass
    result, trace = await LocalPipeline(EmptyKnowledge(), translate=translation, search_with_context=web).answer('文化典故的由來？', stage)
    assert result.text == '經搜尋核對的回答'
    assert [row['stage'] for row in trace] == ['mcp__ragflow__ragflow_retrieval', 'hakka_translate', 'search_web']


async def test_all_missing_sources_do_not_invent_an_answer():
    result,trace=await LocalPipeline(EmptyKnowledge()).answer('查詢',lambda *args:stages([],*args))
    assert not result.adequate and result.status=='service_unavailable'
    assert [row['stage'] for row in trace] == ['mcp__ragflow__ragflow_retrieval','hakka_translate','search_web']
    assert '服務連線或授權失敗' in result.text


async def test_local_protocol_persists_replays_and_isolates_users(tmp_path):
    class Knowledge:
        available=True
        def search(self,question):
            return [{'headword':'火缽添油','meaning':'喻火上加油。','chunk_id':'real-fixture','document_name':'徐兆泉客語熟語典','source_row':1255}]
    async def forbidden(question): raise AssertionError('fallback must not execute on a hit')
    pipeline=LocalPipeline(Knowledge(),translate=forbidden,search=forbidden)
    app=FastAPI();app.include_router(local_chat_router(pipeline,tmp_path/'chat.sqlite3'))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as client:
        async def token(user):
            response=await client.post('/api/v2/auth/tokens',headers={'Authorization':'Bearer local-prototype','X-User-ID':user})
            assert response.status_code==201
            return {'Authorization':'Bearer '+response.json()['token']}
        headers=await token('user-a')
        session=(await client.post('/api/v2/assistant/sessions',headers=headers)).json()['session_id']
        body={'session_id':session,'request_id':str(uuid.uuid4()),'text':'形容火上加油的客語有哪些'}
        response=await client.post('/api/v2/assistant/text/stream',headers=headers,json=body)
        assert 'event: final' in response.text and '火缽添油' in response.text
        history=(await client.get(f'/api/v2/assistant/sessions/{session}/messages',headers=headers)).json()
        assert len(history['items'])==2
        assert history['items'][-1]['answer_source']=='rag'
        assert history['items'][-1]['content_language']=='mixed'
        assert [row['stage'] for row in history['items'][-1]['source_trace']]==['mcp__ragflow__ragflow_retrieval']
        # Retry the same request without executing or writing the turn again.
        assert (await client.post('/api/v2/assistant/text/stream',headers=headers,json=body)).status_code==200
        assert len((await client.get(f'/api/v2/assistant/sessions/{session}/messages',headers=headers)).json()['items'])==2
        other=await token('user-b')
        assert (await client.get(f'/api/v2/assistant/sessions/{session}/messages',headers=other)).status_code==404
        assert (await client.get('/api/v2/assistant/sessions')).status_code==401
        conflict={**body,'text':'不同問題'}
        assert (await client.post('/api/v2/assistant/text/stream',headers=headers,json=conflict)).status_code==409


@pytest.mark.parametrize('language,label,expected',[('hak',None,'hak'),('zh',None,'zh'),('hak','mandarin_fallback','zh')])
async def test_saved_translation_language_comes_from_confirmed_units_not_user_request(tmp_path,language,label,expected):
    async def translate(_):
        unit={'index':0,'language':language,'text':'測試文字'}
        if label:unit['label']=label
        return Answer('測試文字',adequate=True,status='translated',units=[unit])
    app=FastAPI();app.include_router(local_chat_router(LocalPipeline(EmptyKnowledge(),translate=translate),tmp_path/'chat.sqlite3'))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as client:
        token=(await client.post('/api/v2/auth/tokens',headers={'Authorization':'Bearer local-prototype','X-User-ID':'reader'})).json()['token']
        headers={'Authorization':'Bearer '+token}
        session=(await client.post('/api/v2/assistant/sessions',headers=headers)).json()['session_id']
        await client.post('/api/v2/assistant/text/stream',headers=headers,json={'session_id':session,'request_id':str(uuid.uuid4()),'text':'請翻譯這段客語'})
        message=(await client.get(f'/api/v2/assistant/sessions/{session}/messages',headers=headers)).json()['items'][-1]
        assert message['content_language']==expected and message['answer_source']=='translation'
