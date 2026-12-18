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
from pydantic import BaseModel, Field
from typing import Literal
from fastapi import HTTPException, Request


class WritingRequest(BaseModel):
    draft: str = Field(min_length=1, max_length=8000)
    role: Literal['student', 'teacher', 'writer', 'researcher'] = 'student'


class DraftRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=150)
    keywords: str = Field(min_length=1, max_length=500)
    dialect: Literal['sixian', 'hailu'] = 'sixian'
    length: Literal[150, 250, 400] = 250
    role: Literal['student', 'teacher', 'writer', 'researcher'] = 'student'
    genre: Literal['prose', 'story', 'poetry'] = 'prose'
    audience: str = Field(default='', max_length=120)
    tone: str = Field(default='自然親切', max_length=80)


def create_app(path, *, translate=None, search=None, compose=None, translate_passage=None, local_api_key='local-prototype', assess_knowledge=None, search_with_context=None):
    knowledge = PriorityKnowledge(path)
    app = FastAPI(title='本機客語優先知識庫', docs_url=None, redoc_url=None)
    polisher = WritingPolisher(knowledge, compose)
    generator = HakkaDraftGenerator(knowledge, compose, translate_passage, audit_directory=Path(path).parent / 'ai-drafts')

    @app.post('/writing/generate')
    async def generate(body: DraftRequest):
        try:
            return await generator.generate(body.topic, body.keywords, body.dialect, body.length, body.role,
                                            genre=body.genre, audience=body.audience, tone=body.tone)
        except WritingUnavailable as error:
            return JSONResponse({'error': 'generation_unavailable', 'message': str(error)}, status_code=503)

    @app.post('/writing/polish')
    async def polish(body: WritingRequest):
        if not body.draft.strip():
            return JSONResponse({'error': 'invalid_draft', 'message': '請先寫下草稿。'}, status_code=400)
        try:
            return await polisher.polish(body.draft, body.role)
        except WritingUnavailable as error:
            return JSONResponse({'error': 'polish_unavailable', 'message': str(error)}, status_code=503)
    app.include_router(local_chat_router(LocalPipeline(knowledge, translate=translate, search=search, assess_knowledge=assess_knowledge, search_with_context=search_with_context),
                                        Path(path).parent / 'local-chat.sqlite3', api_key=local_api_key))

    @app.exception_handler(HTTPException)
    async def local_error(request: Request, error: HTTPException):
        detail = error.detail if isinstance(error.detail, dict) else {'error':'request_failed','message':str(error.detail)}
        return JSONResponse(detail, status_code=error.status_code)

    @app.get('/health')
    def health():
        return {'available': knowledge.available, 'sources': knowledge.sources(), 'chat_backend':'local_ordered',
                'dataVolumeMounted': data_volume_mounted(path)}

    @app.get('/search')
    def search(question: str = Query(min_length=1, max_length=1000), limit: int = Query(default=10, ge=1, le=20)):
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
    judge = KnowledgeEvidenceJudge(GeminiComposer(os.environ['GEMINI_API_KEY'], os.environ.get('GEMINI_MODEL', 'gemini-2.5-flash')).compose).assess if os.environ.get('GEMINI_API_KEY') else None
    uvicorn.run(create_app(args.database,translate=remote.translate,search=remote.search,compose=composer,
                          translate_passage=remote.translate_passage,local_api_key=os.environ.get('HAKKA_LOCAL_API_KEY','local-prototype'),assess_knowledge=judge,search_with_context=remote.search_with_context),
                host='127.0.0.1',port=args.port,access_log=False)
