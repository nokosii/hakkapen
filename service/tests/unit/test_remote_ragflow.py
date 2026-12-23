import copy
import io
import json
import zipfile
from pathlib import Path

import httpx
import pytest

from hakka_service.local_pipeline import Answer,LocalPipeline,finalize_answer
from hakka_service.remote_ragflow import RemoteRagflow,RagflowError,check_document
from hakka_service.remote_knowledge import RemoteKnowledge,remote_chunk,connection_failure
from hakka_service.remote_profile import HakkaProfileClient,profile_prompt
from hakka_service.research_store import ResearchStore
from hakka_service.profile_ragflow import ProfileRagflow,ProfileToolOrderError,TOOL


def manifest():
    def doc(identifier,name):return {'id':identifier,'name':name,'ready':True,'run':'DONE','progress':1,'chunk_count':10,'status':'1','size':20,'update_time':1}
    return {'profile_id':'profile-test','priority_dictionary':{'collection_id':'dict','document_id':'idioms'},'collections':[
        {'id':'dict','name':'熟語典集合','documents':[doc('idioms','熟語典.csv'),doc('another','其他辭典.csv')]},
        {'id':'culture','name':'文化文史集合','documents':[doc('history','文化.md'),{**doc('failed','失敗.md'),'ready':False,'run':'FAIL'}]}]}


def raw(identifier='chunk',document='idioms',dataset='dict',content=None):
    return {'id':identifier,'document_id':document,'dataset_id':dataset,'content':content or '- 客語漢字: 火缽添油\n- 華語解釋: 喻火上加油。\n- 四縣腔拼音: actual-reading','similarity':.8}


class Client:
    def __init__(self,config):self.config=config;self.calls=[];self.changed=None
    async def documents(self,identifier):
        rows=copy.deepcopy(next(group['documents'] for group in self.config['collections'] if group['id']==identifier))
        if self.changed:
            for row in rows:row.update(self.changed)
        return rows
    async def retrieve(self,question,dataset,documents):
        self.calls.append((question,dataset,documents))
        return [raw()] if 'idioms' in documents else [raw(document='history',dataset='culture',content='擐雞酒是新生兒賀喜的地方習俗，地方版本需要分別核對。')] if dataset=='culture' else []


class Gateway:
    def __init__(self):self.calls=[];self.tools=[];self.adequate=True
    async def _ask(self,prompt,**settings):
        self.calls.append((prompt,settings))
        return json.dumps({'adequate':self.adequate,'text':'擐雞酒是新生兒賀喜習俗。','indices':[0]}),self.tools,[],{'remote_session_id':'real-test-session'}


async def stage(*_):pass


class ProfileGateway:
    def __init__(self,config):self.config=config;self.calls=[];self.wrong_scope=False;self.changed_metadata={};self.other_tool=False
    async def _ask(self,prompt,**settings):
        self.calls.append((prompt,settings));args=json.loads(prompt.split('\n',1)[1])
        group=next(group for group in self.config['collections'] if group['id']==args['dataset_ids'][0])
        doc=next(doc for doc in group['documents'] if doc['id']==args['document_ids'][0])
        row=raw(document=doc['id'],dataset=group['id'])
        row['document_metadata']={**{key:doc.get(key) for key in ('name','size','chunk_count','update_date')},'document_id':doc['id'],'dataset_id':group['id'],**self.changed_metadata}
        if self.wrong_scope:args['document_ids']=['forbidden-document']
        tool='search_web' if self.other_tool else TOOL
        return '不得採用的模型摘要',[tool],[{'name':tool,'output':json.dumps({'chunks':[row]})}],{'tool_calls':[{'name':tool,'input':json.dumps(args)}]}


def profile_manifest():
    config=manifest()
    for group in config['collections']:
        for doc in group['documents']:doc['update_date']='2026-01-02T03:04:05'
    return config


async def test_profile_retrieval_uses_only_persisted_tool_output_and_exact_scope():
    config=profile_manifest();gateway=ProfileGateway(config);group=config['collections'][0]
    rows=await ProfileRagflow(gateway,config['profile_id']).retrieve('火上加油',group,[group['documents'][0]])
    assert len(rows)==1 and rows[0]['content'].startswith('- 客語漢字: 火缽添油')
    assert gateway.calls[0][1]=={'clean':False,'profile_id':'profile-test','record_tool_inputs':True}
    gateway.wrong_scope=True
    with pytest.raises(ProfileToolOrderError):await ProfileRagflow(gateway,config['profile_id']).retrieve('火上加油',group,[group['documents'][0]])


async def test_only_malformed_nonexistent_document_id_gets_one_copy_retry():
    config=profile_manifest();config['collections'][0]['documents'][0]['id']='a'*32;group=config['collections'][0]
    class CopyGateway(ProfileGateway):
        async def _ask(self,prompt,**kwargs):
            value=await super()._ask(prompt,**kwargs)
            if len(self.calls)==1:
                args=json.loads(value[3]['tool_calls'][0]['input']);args['document_ids']=['a'*31];value[3]['tool_calls'][0]['input']=json.dumps(args)
            return value
    gateway=CopyGateway(config)
    assert await ProfileRagflow(gateway,config['profile_id']).retrieve('火上加油',group,[group['documents'][0]])
    assert len(gateway.calls)==2


async def test_unavailable_collection_does_not_discard_other_verified_remote_results():
    config=profile_manifest()
    class PartlyAvailable(ProfileRagflow):
        async def retrieve(self,question,group,documents):
            if group['id']=='dict':raise RagflowError('temporarily_unavailable')
            return [raw(document='history',dataset='culture')]
    groups=[(group,[doc for doc in group['documents'] if doc['ready']]) for group in config['collections']]
    result=await PartlyAvailable(None,config['profile_id']).batches('擐雞酒',groups)
    assert not result[0] and result[1][0]['document_id']=='history'
    assert result.details['collection_errors']==[{'collection_id':'dict','error':'RagflowError'}]


@pytest.mark.parametrize('changed',[{'size':999},{'chunk_count':0},{'update_date':'changed'},{'name':'replaced.csv'},{'document_id':'foreign'},{'dataset_id':'foreign'}])
async def test_profile_metadata_must_match_audited_document_version(changed):
    config=profile_manifest();gateway=ProfileGateway(config);gateway.changed_metadata=changed;group=config['collections'][0]
    assert not await ProfileRagflow(gateway,config['profile_id']).retrieve('火上加油',group,[group['documents'][0]])


async def test_html_403_uses_existing_profile_rag_and_keeps_dictionary_first():
    config=profile_manifest();gateway=ProfileGateway(config)
    direct=RemoteRagflow('https://rag.test','key',transport=httpx.MockTransport(lambda request:httpx.Response(403,headers={'content-type':'text/html'},text='Forbidden')))
    remote=RemoteKnowledge(direct,config,gateway,profile_retriever=ProfileRagflow(gateway,config['profile_id']))
    async def forbidden(_):pytest.fail('A verified remote dictionary hit must stop here')
    answer,trace=await LocalPipeline(None,remote_knowledge=remote,translate=forbidden,search=forbidden).answer('形容火上加油的客語有哪些',stage)
    assert len(trace)==1 and answer.adequate and answer.candidates[0]['word']=='火缽添油'
    assert trace[0]['evidence']['retrieval_transport']=='hakkagpt_profile_mcp'
    assert trace[0]['evidence']['live_embedding_status_available'] is False
    assert trace[0]['evidence']['direct_connection_failure']['http_status']==403
    assert answer.citations[0]['document_id']=='idioms'


@pytest.mark.parametrize('status',[401,403])
async def test_json_auth_failure_does_not_switch_to_profile_transport(status):
    config=profile_manifest();gateway=ProfileGateway(config)
    direct=RemoteRagflow('https://rag.test','key',transport=httpx.MockTransport(lambda request:httpx.Response(status,json={'message':'Unauthorized'})))
    answer=await RemoteKnowledge(direct,config,gateway,profile_retriever=ProfileRagflow(gateway,config['profile_id'])).answer('火上加油',True)
    assert answer.status=='unavailable' and not gateway.calls


async def test_profile_transport_unexpected_tool_stops_before_later_stages():
    config=profile_manifest();gateway=ProfileGateway(config);gateway.other_tool=True
    direct=RemoteRagflow('https://rag.test','key',transport=httpx.MockTransport(lambda request:httpx.Response(403,text='Forbidden')))
    remote=RemoteKnowledge(direct,config,gateway,profile_retriever=ProfileRagflow(gateway,config['profile_id']))
    async def forbidden(_):pytest.fail('Unexpected tools must stop the request')
    answer,trace=await LocalPipeline(None,remote_knowledge=remote,translate=forbidden,search=forbidden).answer('火上加油',stage)
    assert answer.status=='service_unavailable' and len(trace)==1


async def test_http_failure_retains_safe_status_and_service_without_secrets():
    config=manifest()
    client=RemoteRagflow('https://rag.test','private-token',transport=httpx.MockTransport(lambda request:httpx.Response(401,json={'message':'private-token'})))
    result=await RemoteKnowledge(client,config,Gateway()).answer('火上加油',True)
    assert result.status=='unavailable'
    assert result.evidence=={'backend':'remote_ragflow','error':'HTTPStatusError','http_status':401,'upstream_host':'rag.test','upstream_service':'ragflow','response_format':'json'}
    assert 'private-token' not in json.dumps(result.evidence)


def test_edge_block_diagnostics_exclude_body_cookies_and_authorization():
    request=httpx.Request('GET','https://rag.test/api/v1/datasets?token=private-token',headers={'Authorization':'Bearer private-token'})
    response=httpx.Response(403,request=request,headers={'server':'cloudflare','cf-ray':'abc123-PDX','cf-mitigated':'challenge','set-cookie':'private-cookie'},text='private-token private-cookie')
    evidence=connection_failure(httpx.HTTPStatusError('private-token',request=request,response=response))
    assert evidence['edge_provider']=='cloudflare' and evidence['edge_action']=='challenge' and evidence['edge_request_id']=='abc123-PDX'
    assert 'private-' not in json.dumps(evidence)


def test_file_checks_detect_truncation_empty_invalid_csv_and_json():
    assert check_document(b'','empty.md')['integrity']=='failed'
    assert check_document(b'hello','file.md',6)['reason']=='size_mismatch'
    assert check_document(b'a,b\n1,2\n','file.csv')['rows']==1
    assert check_document(b'a,b\n1,2,3\n','file.csv')['integrity']=='failed'
    assert check_document(b'{bad}','file.json')['integrity']=='failed'
    assert check_document(b'{"x":1}\nnot-json\n','file.jsonl')['integrity']=='failed'
    assert check_document(b'hello','file.unknown')['integrity']=='unverified'


def test_excel_check_parses_real_workbook_and_rejects_broken_zip():
    from openpyxl import Workbook
    book=Workbook();book.active.append(['詞目','釋義']);book.active.append(['熟語','詞義']);buffer=io.BytesIO();book.save(buffer)
    good=check_document(buffer.getvalue(),'file.xlsx')
    assert good['integrity']=='passed' and good['rows']==2
    assert check_document(buffer.getvalue()[:-100],'file.xlsx')['integrity']=='failed'


async def test_business_error_in_http_200_is_not_success():
    client=RemoteRagflow('https://rag.test','token',transport=httpx.MockTransport(lambda request:httpx.Response(200,json={'code':401,'message':'unauthorized'})))
    with pytest.raises(RagflowError):await client.datasets()


async def test_retrieval_is_scoped_and_rejects_foreign_documents_and_collections():
    observed=[]
    def handler(request):
        observed.append(json.loads(request.content));return httpx.Response(200,json={'code':0,'data':{'chunks':[raw(),raw(document='not-allowed'),raw(dataset='not-allowed')]}})
    client=RemoteRagflow('https://rag.test','secret',transport=httpx.MockTransport(handler))
    rows=await client.retrieve('火上加油','dict',['idioms'])
    assert len(rows)==1 and observed[0]['dataset_ids']==['dict'] and observed[0]['document_ids']==['idioms']


async def test_remote_dictionary_hit_never_queries_other_collections_or_local_or_fallback():
    config=manifest();client=Client(config);remote=RemoteKnowledge(client,config,Gateway())
    class Local:
        available=True
        def search(self,_):pytest.fail('Remote mode must not silently substitute local data')
    async def forbidden(_):pytest.fail('Adequate remote dictionary stops here')
    result,trace=await LocalPipeline(Local(),remote_knowledge=remote,translate=forbidden,search=forbidden).answer('形容火上加油的客語有哪些',stage)
    assert len(trace)==1 and trace[0]['stage']=='ragflow_dictionary'
    assert client.calls[0][2]==['idioms'] and len(client.calls)==1
    assert result.citations[0]['collection_id']=='dict' and result.citations[0]['document_id']=='idioms'
    assert result.pinyin['verified'] and result.candidates[0]['word']=='火缽添油'


async def test_other_remote_collections_use_custom_profile_and_bound_excerpt_citations():
    config=manifest();client=Client(config);gateway=Gateway();remote=RemoteKnowledge(client,config,gateway)
    gateway.adequate=False
    first=await remote.answer('擐雞酒的習俗',True)
    assert first.status=='insufficient'
    assert gateway.calls[0][1]['profile_id']=='profile-test'
    gateway.calls=[]
    gateway.adequate=True
    second=finalize_answer('擐雞酒的習俗',await remote.answer('擐雞酒的習俗',False))
    assert second.adequate and gateway.calls[0][1]['profile_id']=='profile-test'
    assert second.citations[0]['binding']=='excerpt' and second.citations[0]['document_id']=='history'
    assert not second.candidates  # document names must never become vocabulary candidates
    assert all('failed' not in call[2] and 'idioms' not in call[2] for call in client.calls[1:])


@pytest.mark.parametrize('changed',[{'run':'RUNNING'},{'progress':.5},{'chunk_count':0},{'status':'0'},{'size':21},{'update_time':2}])
async def test_runtime_readiness_is_rechecked_against_audited_snapshot(changed):
    config=manifest();client=Client(config);client.changed=changed
    result=await RemoteKnowledge(client,config,Gateway()).answer('火上加油',True)
    assert not result.adequate and not client.calls


async def test_partial_vocabulary_cannot_be_used_to_translate_a_whole_new_sentence():
    config=manifest();gateway=Gateway()
    result=await RemoteKnowledge(Client(config),config,gateway).answer('請把「阿婆今天下午三點半去市場買菜。」翻成海陸客語',True)
    assert result.status=='insufficient' and not gateway.calls


async def test_reverse_meaning_review_excludes_related_irony_and_preserves_original_dictionary_units():
    config=manifest()
    class Source(Client):
        async def retrieve(self,*_):
            return [raw(identifier=str(i),content=f'- 客語漢字: {head}\n- 華語解釋: {meaning}') for i,(head,meaning) in enumerate([
                ('羞頭辱面','羞恥、丟臉。'),('瀉人面皮','使人丟臉、讓人丟人現眼。'),
                ('見笑毋會死，慣勢就好','丟臉不會死，習慣就好。諷刺臉皮厚的人。')])]
    class Reviewer:
        def __init__(self):self.calls=[]
        async def _ask(self,prompt,**kwargs):
            self.calls.append(prompt)
            assert '整體詞義及實際語用' in prompt and '反諷' in prompt
            return json.dumps({'adequate':True,'indices':[0,1],'reason':'第三筆是反諷厚臉皮，不能當成直接形容丟臉'}),[],[],{}
    reviewer=Reviewer()
    answer=finalize_answer('形容丟臉的客語有哪些',await RemoteKnowledge(Source(config),config,reviewer).answer('形容丟臉的客語有哪些',True))
    assert len(reviewer.calls)==1  # reviewed dictionary rows are never rewritten by another model
    assert {row['word'] for row in answer.candidates}=={'羞頭辱面','瀉人面皮'}
    assert '見笑毋會死' not in answer.text and len(answer.citations)==2
    assert '解釋：使人丟臉、讓人丟人現眼。' in answer.text
    assert [row['language'] for row in answer.units]==['hak','zh','hak','zh']


async def test_example_after_an_unrelated_definition_cannot_bypass_semantic_review():
    config=manifest()
    class Source(Client):
        async def retrieve(self,*_):return [raw(content='- 客語漢字: 替人作嫁\n- 華語解釋: 喻徒為他人勞苦。例句：獨立自主。')]
    gateway=Gateway();gateway.adequate=False
    answer=await RemoteKnowledge(Source(config),config,gateway).answer('形容獨立自主的客語有哪些',True)
    assert not answer.adequate and len(gateway.calls)==1


async def test_remote_new_year_word_overlap_is_insufficient_for_the_full_cultural_term():
    config=manifest()
    class Source(Client):
        async def retrieve(self,*_):return [raw(content='- 客語漢字: 年三夜四\n- 華語解釋: 年關將近時，過年前準備年節。')]
    gateway=Gateway();gateway.adequate=False
    answer=await RemoteKnowledge(Source(config),config,gateway).answer('恩人過年是甚麼意思',True)
    assert not answer.adequate and answer.status=='insufficient' and not answer.sources
    assert '年三夜四' in gateway.calls[0][0]  # actually reviewed, rather than a fixed answer lookup


async def test_cultural_review_keeps_full_context_alongside_an_exact_dictionary_headword():
    config=manifest()
    class Source(Client):
        async def retrieve(self,question,dataset,documents):
            if dataset=='dict':return [raw(document='another',content='- 客語漢字: 擐雞酒\n- 華語解釋: 提著雞酒。')]
            return [raw(document='history',dataset='culture',content='地方文獻記載擐雞酒是元宵祈福與分享的習俗，這段另有歷史源流記述。')]
    class Reviewer:
        def __init__(self):self.calls=0
        async def _ask(self,prompt,**kwargs):
            self.calls+=1
            if self.calls==1:
                assert '提著雞酒。' in prompt and '歷史源流記述' in prompt
                return json.dumps({'adequate':True,'indices':[1],'reason':'文化問題需要完整文獻脈絡'}),[],[],{}
            assert '不把單一作品或地方經驗擴大成普遍史實' in prompt
            return json.dumps({'adequate':True,'indices':[0],'text':'依地方文獻記述，擐雞酒與元宵祈福及分享相關。'}),[],[],{}
    reviewer=Reviewer()
    result=await RemoteKnowledge(Source(config),config,reviewer).answer('擐雞酒的歷史背景是什麼',False)
    assert result.adequate and result.sources[0]['document_id']=='history' and reviewer.calls==2


async def test_dictionary_insufficient_other_insufficient_translation_then_web_order():
    class Remote:
        async def answer(self,question,priority):return Answer('',status='insufficient')
    calls=[]
    async def translate(_):calls.append('translation');return Answer('',status='unavailable')
    async def web(_):calls.append('web');return Answer('網路回答',adequate=True,status='found')
    result,trace=await LocalPipeline(None,remote_knowledge=Remote(),translate=translate,search=web).answer('文化問題',stage)
    assert calls==['translation','web']
    assert [row['stage'] for row in trace]==['ragflow_dictionary','ragflow_collections','hakka_translate','search_web']


async def test_profile_tool_order_violation_stops_before_translation_or_web():
    config=manifest();gateway=Gateway();gateway.tools=['search_web']
    async def forbidden(_):pytest.fail('Do not continue after an unexpected remote tool call')
    result,trace=await LocalPipeline(None,remote_knowledge=RemoteKnowledge(Client(config),config,gateway),translate=forbidden,search=forbidden).answer('擐雞酒歷史',stage)
    assert result.status=='service_unavailable' and len(trace)==1


async def test_withdrawn_remote_entry_is_not_quoted_or_used_for_writing(tmp_path):
    config=manifest();store=ResearchStore(tmp_path/'governance.sqlite3');remote=RemoteKnowledge(Client(config),config,Gateway(),governance=store)
    first=await remote.answer('火上加油',True);row=first.sources[0]
    store.revise(row['entry_id'],row,'withdrawn','來源撤回')
    assert not await remote.async_writing_terms('火上加油')
    assert not (await remote.answer('火上加油',True)).adequate


def test_profile_includes_real_collection_ids_priority_document_and_preserves_base_rules():
    config=manifest();prompt=profile_prompt('既有客語規則',config)
    assert '既有客語規則' in prompt and 'dict' in prompt and 'culture' in prompt and 'idioms' in prompt
    assert 'failed' in prompt and 'verified_retrieval' in prompt


def test_replacement_character_excerpt_is_not_used_as_evidence():
    config=manifest();group=config['collections'][0];document=group['documents'][0]
    assert remote_chunk(raw(content='原始文字中有\ufffd損失'),group,document) is None


async def test_profile_must_be_applied_before_any_assistant_message():
    from hakka_service.hakkagpt_fallbacks import HakkaGPTFallbacks
    calls=[]
    def handler(request):calls.append(request);return httpx.Response(201,json={'session_id':'test','profile_id':None})
    client=HakkaGPTFallbacks('https://gateway.test','key',transport=httpx.MockTransport(handler))
    with pytest.raises(ValueError,match='profile_not_applied'):await client._ask('問題',profile_id='required-profile')
    assert len(calls)==1


async def test_profile_creation_uses_api_key_without_end_user_header():
    requests=[]
    def handler(request):
        requests.append(request)
        assert request.headers['Authorization']=='Bearer api-key' and 'X-User-ID' not in request.headers
        if request.method=='GET' and request.url.path.endswith('/text'):return httpx.Response(200,json={'system_prompt':'內建規則'})
        if request.method=='GET':return httpx.Response(200,json={'items':[]})
        body=json.loads(request.content);return httpx.Response(201,json={**body,'profile_id':'new-profile'})
    result=await HakkaProfileClient('https://gateway.test','api-key',transport=httpx.MockTransport(handler)).ensure(manifest())
    assert result['profile_id']=='new-profile' and requests[-1].method=='POST'


async def test_gateway_request_attaches_profile_on_session_creation_only():
    from hakka_service.hakkagpt_fallbacks import HakkaGPTFallbacks
    requests=[]
    def handler(request):
        requests.append(request)
        if request.url.path.endswith('/sessions'):return httpx.Response(201,json={'session_id':'test',**({'profile_id':json.loads(request.content)['profile_id']} if 'profile_id' in json.loads(request.content) else {})})
        if request.url.path.endswith('/text/stream'):return httpx.Response(200,text='event: final\ndata: {"status":"completed","reply":"{}"}\n\n')
        return httpx.Response(200,json={'items':[]})
    client=HakkaGPTFallbacks('https://gateway.test','key',transport=httpx.MockTransport(handler))
    await client._ask('資料',profile_id='profile-test')
    assert json.loads(requests[0].content)=={'profile_id':'profile-test'}
    requests.clear();await client._ask('翻譯',dialect='hailu')
    assert json.loads(requests[0].content)=={'dialect':'hailu'}
