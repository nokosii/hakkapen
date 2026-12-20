"""Roadmap acceptance against the bundled corpus; external services remain isolated."""
import json
from pathlib import Path
import shutil

from fastapi import FastAPI
import httpx
import pytest

from hakka_service.priority_knowledge import PriorityKnowledge
from hakka_service.local_pipeline import Answer, LocalPipeline, finalize_answer
from hakka_service.sovereignty import contract, normalize, sentence_diff
from hakka_service.research_store import ResearchStore
from hakka_service.sovereignty_api import sovereignty_router
from hakka_service.writing import WritingPolisher
from hakka_service.draft_generation import HakkaDraftGenerator

SEED=Path(__file__).resolve().parents[3]/'deploy/render/seed/priority-knowledge.sqlite3'

async def stage(*_): pass

async def test_reverse_lookup_binds_both_real_entries_and_never_calls_fallback():
    async def forbidden(_): pytest.fail('Do not call fallback on an adequate hit')
    answer,trace=await LocalPipeline(PriorityKnowledge(SEED),translate=forbidden,search=forbidden).answer('形容火上加油的客語有哪些',stage)
    assert answer.grounding_status=='hit'
    assert {'火缽添油','燒爐添炭'} <= {row['entry'] for row in answer.citations}
    assert 2 <= len(answer.candidates) <= 4
    assert all(row['source_row'] and row['entry_id'] and row['source_level']=='L1' for row in answer.citations)
    assert len(trace)==1

def test_unused_retrieval_never_claims_dictionary_grounding():
    rows=PriorityKnowledge(SEED).search('火上加油')
    result=finalize_answer('不存在的詞',Answer('根據辭典有依據的回答',rows,status='found'))
    assert result.grounding_status=='no_hit' and not result.citations
    assert '根據辭典' not in result.text and '有依據' not in result.text

@pytest.mark.parametrize('dialect,label',[('sixian','四縣'),('hailu','海陸')])
async def test_requested_pinyin_preserves_actual_dictionary_system(dialect,label):
    answer,_=await LocalPipeline(PriorityKnowledge(SEED)).answer(f'火缽添油是甚麼意思？請附{label}拼音',stage)
    assert answer.pinyin['text'] and answer.pinyin['dialect']==dialect and answer.pinyin['verified']
    assert '原典' in answer.pinyin['system']

def test_external_pinyin_is_not_marked_verified():
    data=contract('譯文',pinyin={'system':'service','dialect':'hailu','text':'actual reading','verified':False},dialect='hailu',requested=True)
    assert data['pinyin']['verified'] is False and data['grounding_status']=='no_hit'

def test_normalization_is_hot_reloaded_and_diff_retains_original(monkeypatch,tmp_path):
    path=tmp_path/'normalization.json'
    monkeypatch.setenv('HAKKA_SHARED_RULES_DIR',str(tmp_path))
    path.write_text(json.dumps([{'from':'客莊','to':'客庄','dialects':['*'],'reason':'客庄用字規範'}]),encoding='utf-8')
    assert normalize('客莊故事')[0]=='客庄故事'
    diff=sentence_diff('客莊故事。','客庄故事。')
    assert diff['sentences'][0]['before']=='客莊故事。'
    assert diff['sentences'][0]['reasons']==['客庄用字規範']
    assert {row['type'] for row in diff['sentences'][0]['operations']} >= {'delete','insert'}
    assert sentence_diff('客庄故事。','客庄故事。')['message'].startswith('本次未實質修改')
    path.write_text(json.dumps([{'from':'甲','to':'乙','dialects':['hailu'],'reason':'測試'}]),encoding='utf-8')
    assert normalize('甲','hailu')[0]=='乙' and normalize('甲','sixian')[0]=='甲'

def test_normalized_display_keeps_original_source_headword():
    value=contract('客庄', [{'headword':'客莊','meaning':'原載用字','document_name':'fixture','source_row':1}])
    assert value['citations'][0]['entry']=='客莊'
    assert value['citations'][0]['display_entry']=='客庄'

def test_minimal_events_and_explicit_research_consent(tmp_path,monkeypatch):
    store=ResearchStore(tmp_path/'events.sqlite3')
    payload={'draft':'private manuscript','query':'private query','consent':True,'chars':18,'email':'private@example.org'}
    store.event('person','query_submitted',payload)
    value=json.loads(store.export())[0]
    assert value['user_id']!='person' and 'draft' not in value['payload'] and 'email' not in value['payload']
    monkeypatch.setenv('HAKKA_RESEARCH_MODE','1');monkeypatch.setenv('HAKKA_RESEARCH_RECORD_TEXT','1')
    store.event('person','draft_generated',{**payload,'consent':False})
    store.event('person','draft_generated',payload)
    values=json.loads(store.export())
    assert 'draft' not in values[1]['payload'] and values[2]['payload']['draft']=='private manuscript'
    assert values[0]['user_id']==values[2]['user_id']
    assert 'private@example.org' not in store.export('csv')

async def test_export_requires_token_and_reports_are_owner_scoped(tmp_path,monkeypatch):
    store=ResearchStore(tmp_path/'events.sqlite3');app=FastAPI()
    app.include_router(sovereignty_router(store,PriorityKnowledge(SEED,store),'internal'))
    monkeypatch.setenv('HAKKA_RESEARCH_EXPORT_TOKEN','export-test')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as client:
        assert (await client.get('/research/export')).status_code==401
        owner={'Authorization':'Bearer internal','X-Hakka-Owner':'person-a'}
        response=await client.post('/governance/reports',headers=owner,json={'category':'culture','description':'請核對地方版本','source_id':'entry'})
        assert response.status_code==200
        assert len((await client.get('/governance/my-reports',headers=owner)).json()['items'])==1
        assert not (await client.get('/governance/my-reports',headers={**owner,'X-Hakka-Owner':'person-b'})).json()['items']
        assert (await client.get('/research/export',headers={'Authorization':'Bearer export-test'})).status_code==200
        assert 'event_type' in (await client.get('/research/export?format=csv',headers={'Authorization':'Bearer export-test'})).text
        assert (await client.get('/governance/queue',headers=owner)).status_code==401

async def test_conflicting_sources_are_parallel_and_withdrawal_removes_citation(tmp_path):
    store=ResearchStore(tmp_path/'events.sqlite3');knowledge=PriorityKnowledge(SEED,store)
    original=knowledge.search('火缽添油')[0]
    alternate={'headword':'火缽添油','meaning':'另一個地方版本（測試資料）','source_level':'L4','document_name':'測試社群來源','supplement':True,'license_status':'authorized','attribution':'測試者'}
    store.revise('alternative',alternate,'disputed','測試兩種說法')
    answer,_=await LocalPipeline(knowledge).answer('火缽添油是甚麼意思',stage)
    assert {'L1','L4'} <= {row['source_level'] for row in answer.citations}
    assert alternate['meaning'] in answer.text
    store.revise(original['entry_id'],original,'withdrawn','測試撤回')
    assert original['entry_id'] not in {row['entry_id'] for row in knowledge.search('火缽添油')}
    store.revise('alternative',alternate,'withdrawn','測試撤回')
    assert 'alternative' not in {row['entry_id'] for row in knowledge.search('火缽添油')}

def test_revision_and_contribution_preserve_history_and_attribution(tmp_path):
    store=ResearchStore(tmp_path/'events.sqlite3');knowledge=PriorityKnowledge(SEED,store)
    identifier=store.contribute('owner',{'headword':'測試說法','meaning':'測試義','attribution':'測試教師','license_status':'authorized'})
    assert not knowledge.search('測試說法')
    store.decide_contribution(identifier,'approved','經來源與署名覆核','reviewer')
    found=knowledge.search('測試說法')[0]
    assert found['attribution']=='測試教師' and found['version']==1
    store.revise(found['entry_id'],{**found,'meaning':'修訂義'},'active','更正釋義')
    assert knowledge.search('測試說法')[0]['meaning']=='修訂義'
    assert store.latest(found['entry_id'])['version']==2
    assert store.queue()['contributions'][0]['status']=='approved'

def test_unauthorized_oral_source_blocked_and_consent_revocation_is_complete(tmp_path):
    store=ResearchStore(tmp_path/'events.sqlite3')
    body={'headword':'測試口述','meaning':'測試義','source_level':'L3','supplement':True,'person_id':'elder-test'}
    with pytest.raises(ValueError,match='oral_permission'):store.revise('oral',body,'active','尚未授權')
    with pytest.raises(ValueError,match='oral_permission'):store.revise('oral',body,'disputed','尚未授權不能並列')
    body.update(license_status='authorized',consent_proof='consent-record-id',allowed_uses=['text_citation'])
    store.revise('oral',body,'active','文字引用已授權')
    store.revise('oral-pending',body,'pending','待覆核')
    assert store.revoke_consent('elder-test','本人撤回','curator')==2
    assert not store.supplement_entries() and store.latest('oral')['license_status']=='revoked'

async def test_generated_alignment_and_no_unsupported_dictionary_claim():
    class Knowledge:
        available=True
        def writing_terms(self,_):return PriorityKnowledge(SEED).search('火上加油')
    async def compose(_):return json.dumps({'text':'今天我很安靜。'}),[],[],{}
    calls=[]
    async def translate(text,dialect,include_pinyin=False):
        calls.append(include_pinyin)
        return Answer('今晡日𠊎恬恬。',adequate=True,pinyin={'text':'actual service reading','dialect':dialect,'verified':False,'system':'test'})
    result=await HakkaDraftGenerator(Knowledge(),compose,translate,overrides={}).generate('主題','火上加油',include_pinyin=True)
    assert calls==[True] and not result['citations'] and result['grounding_status']=='partial'
    assert result['alignment'][0]['zh']=='今天我很安靜。' and result['alignment'][0]['han']==result['text']
    assert not result['pinyin']['verified']

async def test_polish_diff_is_based_on_original_before_normalization():
    class Knowledge:
        available=True
        def writing_terms(self,_):return []
    count=0
    async def compose(_):
        nonlocal count
        count+=1
        return json.dumps({'text':'客庄故事。'} if count==1 else {'faithful':True,'reason':'一致'}),[],[],{}
    result=await WritingPolisher(Knowledge(),compose).polish('客莊故事。')
    assert result['normalizations'] and result['diff']['sentences'][0]['before']=='客莊故事。'

async def test_entire_interaction_log_keeps_order_and_no_full_draft(tmp_path):
    store=ResearchStore(tmp_path/'events.sqlite3')
    names=['query_submitted','candidate_shown','candidate_selected','draft_generated','draft_inserted','polish_previewed','polish_applied','polish_reverted','tts_played','normalization_applied']
    for event in names:store.event('visitor',event,{'draft':'private','mode':'append'},'session')
    result=json.loads(store.export())
    assert [row['event_type'] for row in result]==names
    assert all('draft' not in row['payload'] for row in result)

async def test_unready_dialect_is_not_silently_translated_as_sixian():
    async def forbidden(_):pytest.fail('Unready dialect must not reach external generation')
    result,trace=await LocalPipeline(PriorityKnowledge(SEED),translate=forbidden,search=forbidden).answer('請將「你好」翻譯成詔安客語並附拼音',stage)
    assert result.status=='clarification' and '建置中' in result.text and len(trace)==1

def test_fixed_evaluation_detects_deliberately_corrupted_source(tmp_path):
    import importlib.util
    import sqlite3
    root=SEED.parents[3]
    spec=importlib.util.spec_from_file_location('sovereignty_evaluation',root/'scripts/evaluate_sovereignty.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    fixture=root/'evaluation/sovereignty-120.json'
    clean=module.evaluate(SEED,fixture)
    assert not clean['failures'] and len(clean['dimensions'])==6
    assert clean['dimensions']['cultural_appropriateness']['accuracy'] is None
    copied=tmp_path/'corrupted.sqlite3';shutil.copyfile(SEED,copied)
    with sqlite3.connect(copied) as db:
        db.execute("UPDATE records SET meaning='故意破壞的測試資料' WHERE headword='火缽添油'")
    bad=module.evaluate(copied,fixture)
    assert bad['dimensions']['citation_fidelity']['accuracy'] < clean['dimensions']['citation_fidelity']['accuracy']

async def test_query_draft_polish_api_workflow_logs_real_transitions_and_omits_raw_audits(tmp_path,monkeypatch):
    import importlib.util
    import uuid
    spec=importlib.util.spec_from_file_location('roadmap_test_server',SEED.parents[3]/'scripts/serve_priority_knowledge.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    database=tmp_path/'priority.sqlite3';shutil.copyfile(SEED,database)
    async def compose(prompt):
        if '保守的文章校對者' in prompt:value={'faithful':True,'reason':'原意一致'}
        elif '繁體華語創作底稿' in prompt:value={'text':'客莊故事。毋好火缽添油。'}
        else:value={'text':'客庄故事。毋好火缽添油。'}
        return json.dumps(value,ensure_ascii=False),[],[],{}
    async def translate(text,dialect):return Answer(text,adequate=True,status='translated')
    app=module.create_app(database,compose=compose,translate_passage=translate,local_api_key='internal')
    monkeypatch.setenv('HAKKA_RESEARCH_EXPORT_TOKEN','export-test')
    monkeypatch.delenv('HAKKA_RESEARCH_MODE',raising=False)
    owner={'Authorization':'Bearer internal','X-Hakka-Owner':'visitor-test'}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://local') as client:
        token=(await client.post('/api/v2/auth/tokens',headers={**owner,'X-User-ID':'workflow-test'})).json()['token']
        auth={**owner,'Authorization':'Bearer '+token}
        session=(await client.post('/api/v2/assistant/sessions',headers=auth)).json()['session_id']
        response=await client.post('/api/v2/assistant/text/stream',headers=auth,json={'session_id':session,'request_id':str(uuid.uuid4()),'text':'形容火上加油的客語有哪些'})
        assert response.status_code==200 and '火缽添油' in response.text
        for name in ['candidate_shown','candidate_selected']:
            assert (await client.post('/research/event',headers=owner,json={'event_type':name,'session_id':session,'payload':{'word':'火缽添油'}})).status_code==200
        generated=await client.post('/writing/generate',headers=owner,json={'topic':'故事','keywords':'火上加油','length':150,'research_consent':True,'session_id':session})
        assert generated.status_code==200 and generated.json()['citations']
        await client.post('/research/event',headers=owner,json={'event_type':'draft_inserted','session_id':session,'payload':{'mode':'append'}})
        polished=await client.post('/writing/polish',headers=owner,json={'draft':'客莊故事。不好火上加油。','session_id':session})
        assert polished.status_code==200 and polished.json()['diff']['sentences'][0]['changed']
        await client.post('/research/event',headers=owner,json={'event_type':'polish_applied','session_id':session,'payload':{'chars':28}})
        rows=(await client.get('/research/export',headers={'Authorization':'Bearer export-test'})).json()
        names=[row['event_type'] for row in rows]
        expected=['query_submitted','candidate_shown','candidate_selected','draft_generated','draft_inserted','polish_previewed','polish_applied']
        assert [name for name in names if name!='normalization_applied']==expected
        assert 'normalization_applied' in names and len({row['user_id'] for row in rows})==1
        assert all('draft' not in row['payload'] and 'query' not in row['payload'] for row in rows)
        assert not (tmp_path/'ai-drafts').exists()
