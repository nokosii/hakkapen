"""Loopback knowledge/chat prototype; external fallbacks use the supplied HakkaGPT API."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'service'))
from fastapi import FastAPI, Query
from fastapi.responses import JSONResponse
import uvicorn
from hakka_service.priority_knowledge import PriorityKnowledge
from hakka_service.local_pipeline import LocalPipeline
from hakka_service.hakkagpt_fallbacks import HakkaGPTFallbacks
from hakka_service.local_chat import local_chat_router
from hakka_service.writing import WritingPolisher, WritingUnavailable
from hakka_service.draft_generation import HakkaDraftGenerator
from hakka_service.gemini import GeminiComposer
from hakka_service.storage_health import data_volume_mounted
from hakka_service.knowledge_evidence import KnowledgeEvidenceJudge
from hakka_service.research_store import ResearchStore
from hakka_service.sovereignty_api import sovereignty_router
from hakka_service.infra_translation import InfraTranslation
from hakka_service.remote_ragflow import RemoteRagflow
from hakka_service.remote_knowledge import RemoteKnowledge
from hakka_service.profile_ragflow import ProfileRagflow
import json
from pydantic import BaseModel, Field
from typing import Literal
from fastapi import HTTPException, Request


class WritingRequest(BaseModel):
    draft: str = Field(min_length=1, max_length=8000)
    role: Literal['student', 'teacher', 'writer', 'researcher'] = 'student'
    research_consent: bool = False
    session_id: str = Field(default='',max_length=128)


class DraftRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=150)
    keywords: str = Field(min_length=1, max_length=500)
    dialect: Literal['sixian', 'hailu'] = 'sixian'
    length: Literal[150, 250, 400] = 250
    role: Literal['student', 'teacher', 'writer', 'researcher'] = 'student'
    genre: Literal['prose', 'story', 'poetry'] = 'prose'
    audience: str = Field(default='', max_length=120)
    tone: str = Field(default='自然親切', max_length=80)
    include_pinyin: bool = False
    research_consent: bool = False
    session_id: str = Field(default='',max_length=128)


def create_app(path, *, translate=None, search=None, compose=None, translate_passage=None, local_api_key='local-prototype', assess_knowledge=None, search_with_context=None, translation_candidates_enabled=False, remote_knowledge=None):
    store = ResearchStore(Path(path).parent / 'sovereignty.sqlite3')
    knowledge = PriorityKnowledge(path, governance=store)
    if remote_knowledge:remote_knowledge.governance=store
    knowledge.remote_knowledge=remote_knowledge
    app = FastAPI(title='本機客語優先知識庫', docs_url=None, redoc_url=None)
    polisher = WritingPolisher(remote_knowledge or knowledge, compose)
    import os
    app.include_router(sovereignty_router(store, knowledge, local_api_key,data_volume_mounted(path)))

    @app.post('/writing/generate')
    async def generate(body: DraftRequest, request: Request):
        try:
            audit_directory = Path(path).parent / 'ai-drafts' if body.research_consent and os.environ.get('HAKKA_RESEARCH_MODE') == '1' and os.environ.get('HAKKA_RESEARCH_RECORD_TEXT') == '1' else None
            generator = HakkaDraftGenerator(remote_knowledge or knowledge, compose, translate_passage, audit_directory=audit_directory)
            result = await generator.generate(body.topic, body.keywords, body.dialect, body.length, body.role,
                                            genre=body.genre, audience=body.audience, tone=body.tone, include_pinyin=body.include_pinyin)
            owner = request.headers.get('x-hakka-owner','local')
            store.event(owner,'draft_generated',{'role':body.role,'dialect':body.dialect,'genre':body.genre,'chars':len(result['text']),'draft':result['text'],'consent':body.research_consent},body.session_id)
            for change in result.get('normalizations',[]): store.event(owner,'normalization_applied',{'scope':'draft','normalizations':[change]},body.session_id)
            return result
        except WritingUnavailable as error:
            return JSONResponse({'error': 'generation_unavailable', 'message': str(error)}, status_code=503)

    @app.post('/writing/polish')
    async def polish(body: WritingRequest, request: Request):
        if not body.draft.strip():
            return JSONResponse({'error': 'invalid_draft', 'message': '請先寫下草稿。'}, status_code=400)
        try:
            result = await polisher.polish(body.draft, body.role)
            owner = request.headers.get('x-hakka-owner','local')
            store.event(owner,'polish_previewed',{'role':body.role,'change_count':sum(row['changed'] for row in result['diff']['sentences']),'draft':body.draft,'consent':body.research_consent},body.session_id)
            for change in result.get('normalizations',[]): store.event(owner,'normalization_applied',{'scope':'polish','normalizations':[change]},body.session_id)
            return result
        except WritingUnavailable as error:
            return JSONResponse({'error': 'polish_unavailable', 'message': str(error)}, status_code=503)
    app.include_router(local_chat_router(LocalPipeline(knowledge, translate=translate, search=search, assess_knowledge=assess_knowledge, search_with_context=search_with_context,remote_knowledge=remote_knowledge),
                                        Path(path).parent / 'local-chat.sqlite3', api_key=local_api_key, research=store))

    @app.exception_handler(HTTPException)
    async def local_error(request: Request, error: HTTPException):
        detail = error.detail if isinstance(error.detail, dict) else {'error':'request_failed','message':str(error.detail)}
        return JSONResponse(detail, status_code=error.status_code)

    @app.get('/health')
    def health():
        return {'available': knowledge.available, 'sources': knowledge.sources(), 'chat_backend':'local_ordered','translationCandidatesEnabled':translation_candidates_enabled,
                'knowledge_backend':'remote_ragflow' if remote_knowledge else 'local_priority','remote_profile_id':remote_knowledge.manifest.get('profile_id') if remote_knowledge else None,
                'dataVolumeMounted': data_volume_mounted(path)}

    @app.get('/search')
    async def search(question: str = Query(min_length=1, max_length=1000), limit: int = Query(default=10, ge=1, le=20)):
        if remote_knowledge:
            try:
                _,_,rows=await remote_knowledge.chunks(question,True)
                target=remote_knowledge.manifest['priority_dictionary']
                return {'question':question,'backend':'remote_ragflow','chunks':rows[:limit],'sources':[{'source_name':target['document_name'],'source_rows':next(doc['chunk_count'] for group in remote_knowledge.manifest['collections'] for doc in group['documents'] if doc['id']==target['document_id']),'chunks':len(rows),'priority':1}]}
            except Exception:return JSONResponse({'error':'remote_knowledge_unavailable'},status_code=503)
        if not knowledge.available:
            return JSONResponse({'error': 'knowledge_unavailable'}, status_code=503)
        return {'question': question, 'backend': 'local_priority', 'chunks': knowledge.search(question, limit), 'sources': knowledge.sources()}

    return app


if __name__ == '__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--database',type=Path,required=True);parser.add_argument('--port',type=int,default=8051)
    parser.add_argument('--fallback-env',type=Path,help='Explicit file containing the HakkaGPT API URL/key; never printed')
    args=parser.parse_args()
    if not args.database.is_file():raise SystemExit('Build the knowledge database first.')
    if args.fallback_env:
        from dotenv import load_dotenv
        load_dotenv(args.fallback_env)
        import os
    import os
    remote = HakkaGPTFallbacks(os.environ.get('HAKKA_TESTUI_GATEWAY_URL','https://hakkagpt.ouob.net'),
                              os.environ.get('HAKKA_TESTUI_API_KEY',''))
    composer = GeminiComposer(os.environ['GEMINI_API_KEY'], os.environ.get('GEMINI_MODEL', 'gemini-2.5-flash'), fallback=remote.compose).compose if os.environ.get('GEMINI_API_KEY') else remote.compose
    remote.pronoun_reviewer = composer
    translation=InfraTranslation(os.environ.get('GOHAKKA_TRANSLATE_URL','https://gi.ouob.net'),os.environ.get('GOHAKKA_TRANSLATE_TOKEN',''),remote,pronoun_reviewer=composer)
    judge = KnowledgeEvidenceJudge(GeminiComposer(os.environ['GEMINI_API_KEY'], os.environ.get('GEMINI_MODEL', 'gemini-2.5-flash')).compose).assess if os.environ.get('GEMINI_API_KEY') else None
    manifest_path=Path(os.environ.get('HAKKA_REMOTE_RAG_MANIFEST',Path(__file__).resolve().parents[1]/'deploy/render/ragflow/collections.json'))
    remote_knowledge=None
    if os.environ.get('HAKKA_KNOWLEDGE_MODE')=='remote':
        if not os.environ.get('RAGFLOW_API_KEY') or not manifest_path.is_file():raise SystemExit('Remote RAG requires RAGFLOW_API_KEY and an audited collection manifest.')
        manifest=json.loads(manifest_path.read_text(encoding='utf-8-sig'))
        if not manifest.get('profile_id') or not manifest.get('priority_dictionary'):raise SystemExit('Remote RAG manifest requires a verified priority dictionary and profile.')
        profile_retriever=ProfileRagflow(remote,manifest['profile_id']) if os.environ.get('HAKKA_RAG_PROFILE_FALLBACK','1')!='0' else None
        remote_knowledge=RemoteKnowledge(RemoteRagflow(os.environ.get('RAGFLOW_API_URL','https://ragflow.ouob.net'),os.environ['RAGFLOW_API_KEY']),manifest,remote,profile_retriever=profile_retriever)
    uvicorn.run(create_app(args.database,translate=translation.translate,search=remote.search,compose=composer,
                          translate_passage=remote.translate_passage,local_api_key=os.environ.get('HAKKA_LOCAL_API_KEY','local-prototype'),assess_knowledge=judge,search_with_context=remote.search_with_context,translation_candidates_enabled=bool(translation.token),remote_knowledge=remote_knowledge),
                host='127.0.0.1',port=args.port,access_log=False)
