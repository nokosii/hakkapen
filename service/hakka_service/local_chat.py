"""Loopback prototype adapter for the existing V2 browser client.

Uses a separate local SQLite chat store; never writes to the remote gateway.
"""
import asyncio
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import time
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .local_pipeline import LocalPipeline, finalize_answer


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.write('''CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,user TEXT,title TEXT,created TEXT,activity TEXT,deleted INTEGER DEFAULT 0)''')
        self.write('''CREATE TABLE IF NOT EXISTS tokens(hash TEXT PRIMARY KEY,user TEXT,expires REAL)''')
        self.write('''CREATE TABLE IF NOT EXISTS messages(seq INTEGER PRIMARY KEY AUTOINCREMENT,session TEXT,item TEXT)''')
        self.write('''CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY,session TEXT,user TEXT,input TEXT,seq INTEGER,status TEXT,reply TEXT,trace TEXT DEFAULT '[]')''')
        if 'result_json' not in {row['name'] for row in self.read('PRAGMA table_info(requests)')}:
            self.write("ALTER TABLE requests ADD COLUMN result_json TEXT DEFAULT '{}'")
        if 'log_owner' not in {row['name'] for row in self.read('PRAGMA table_info(requests)')}:
            self.write("ALTER TABLE requests ADD COLUMN log_owner TEXT DEFAULT ''")
        self.write('''CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT,request TEXT,event TEXT)''')
        self.write("UPDATE requests SET status='interrupted' WHERE status IN ('queued','running')")

    def read(self, sql, args=()):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, args)]

    def write(self, sql, args=()):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            db.execute(sql, args); db.commit()

    def message(self, session, item):
        self.write('INSERT INTO messages(session,item) VALUES(?,?)', (session, json.dumps(item, ensure_ascii=False)))


class Submission(BaseModel):
    session_id: str = Field(max_length=128)
    request_id: str = Field(max_length=128)
    text: str = Field(min_length=1, max_length=6000)
    research_consent: bool = False


def local_chat_router(pipeline: LocalPipeline, path, *, api_key='local-prototype', research=None):
    store = Store(path)
    router = APIRouter(prefix='/api/v2')
    tasks = {}; locks = {}

    def fail(status, code, message):
        raise HTTPException(status_code=status, detail={'error': code, 'message': message})

    def user(authorization: str = Header(default='')):
        token = authorization.removeprefix('Bearer ')
        rows = store.read('SELECT user FROM tokens WHERE hash=? AND expires>?', (hashlib.sha256(token.encode()).hexdigest(), time.time()))
        if not rows: fail(401, 'invalid_token', '請重新連線。')
        return rows[0]['user']

    def own(session, owner):
        rows = store.read('SELECT * FROM sessions WHERE id=? AND user=? AND deleted=0', (session, owner))
        if not rows: fail(404, 'session_not_found', '找不到這個本機對話。')
        return rows[0]

    def request_row(request_id, owner):
        rows = store.read('SELECT * FROM requests WHERE id=? AND user=?', (request_id, owner))
        if not rows: fail(404, 'request_not_found', '找不到這次請求。')
        own(rows[0]['session'], owner)
        return rows[0]

    def state(row):
        return {'request_id': row['id'], 'session_id': row['session'], 'accepted_seq': row['seq'],
                'run_id': row['id'], 'status': row['status'], 'reply': row['reply'], 'active_run_id': None,
                'source_trace': json.loads(row['trace']), **json.loads(row.get('result_json') or '{}')}

    @router.post('/auth/tokens', status_code=201)
    def token(authorization: str = Header(default=''), x_user_id: str = Header(default='')):
        if authorization != 'Bearer ' + api_key or not x_user_id or len(x_user_id) > 128:
            fail(401, 'invalid_key', '本機連線設定無效。')
        value = secrets.token_urlsafe(32); expires = time.time() + 900
        store.write('INSERT INTO tokens VALUES(?,?,?)', (hashlib.sha256(value.encode()).hexdigest(), x_user_id, expires))
        return {'token': value, 'expires_at': datetime.fromtimestamp(expires, timezone.utc).isoformat(), 'user_id': x_user_id}

    @router.post('/auth/users/revoke')
    def revoke(authorization: str = Header(default=''), x_user_id: str = Header(default='')):
        if authorization != 'Bearer ' + api_key: fail(401, 'invalid_key', '本機連線設定無效。')
        store.write('DELETE FROM tokens WHERE user=?', (x_user_id,))
        return {'revoked': True}

    @router.get('/assistant/sessions')
    def sessions(owner=Depends(user)):
        return [{'session_id': row['id'], 'title': row['title'], 'created_at': row['created'], 'activity_at': row['activity']}
                for row in store.read('SELECT * FROM sessions WHERE user=? AND deleted=0 ORDER BY activity DESC', (owner,))]

    @router.post('/assistant/sessions', status_code=201)
    def create_session(owner=Depends(user)):
        session = str(uuid.uuid4()); timestamp = now()
        store.write('INSERT INTO sessions(id,user,title,created,activity) VALUES(?,?,?,?,?)', (session, owner, None, timestamp, timestamp))
        return {'session_id': session, 'dialect': 'sixian'}

    @router.delete('/assistant/sessions/{session}')
    async def delete_session(session, owner=Depends(user)):
        own(session, owner)
        for row in store.read("SELECT id FROM requests WHERE session=? AND status IN ('queued','running')", (session,)):
            if row['id'] in tasks: tasks[row['id']].cancel()
        store.write('UPDATE sessions SET deleted=1 WHERE id=?', (session,))
        return Response(status_code=204)

    @router.get('/assistant/sessions/{session}/messages')
    def history(session, cursor: int | None = None, limit: int = Query(default=50, ge=1, le=100), owner=Depends(user)):
        own(session, owner)
        before = cursor if cursor is not None else 2**63-1
        rows = store.read('SELECT * FROM messages WHERE session=? AND seq<? ORDER BY seq DESC LIMIT ?', (session, before, limit+1))
        page = rows[:limit]
        return {'items': [json.loads(row['item']) for row in reversed(page)], 'has_more': len(rows)>limit,
                'next_cursor': str(page[-1]['seq']) if page and len(rows)>limit else None}

    @router.get('/assistant/sessions/{session}/pending')
    def pending(session, owner=Depends(user)):
        own(session, owner)
        rows = store.read("SELECT * FROM requests WHERE session=? AND status IN ('queued','running') ORDER BY seq", (session,))
        active = next((row['id'] for row in rows if row['status']=='running'), None)
        return {'requests': [{'request_id': row['id'], 'accepted_seq': row['seq'], 'text': row['input'], 'status': row['status'], 'run_id': row['id']} for row in rows], 'active_run_id': active}

    def emit(request_id, event):
        event = {**event, 'id': str(uuid.uuid4())}
        store.write('INSERT INTO events(request,event) VALUES(?,?)', (request_id, json.dumps(event, ensure_ascii=False)))

    async def execute(request_id):
        row = store.read('SELECT * FROM requests WHERE id=?', (request_id,))[0]
        blocks = []; call_ids = {}
        async def stage(name, phase, result):
            if phase == 'start':
                identifier = str(uuid.uuid4()); call_ids[name] = identifier
                args = json.dumps({'question': row['input']}, ensure_ascii=False)
                blocks.append({'type':'tool_call','id':identifier,'name':name,'input':args})
                for kind, extra in [('TOOL_CALL_START',{}),('TOOL_CALL_DELTA',{'delta':args}),('TOOL_CALL_END',{})]:
                    emit(request_id, {'type':kind,'tool_call_id':identifier,'tool_call_name':name,**extra})
            else:
                identifier = call_ids[name]
                output = {'code':0,'data':{'chunks':result.sources},'status':result.status,'text':result.text}
                blocks.append({'type':'tool_result','name':name,'output':output})
                for kind, extra in [('TOOL_RESULT_START',{}),('TOOL_RESULT_TEXT_DELTA',{'delta':json.dumps(output,ensure_ascii=False)}),('TOOL_RESULT_END',{'state':'success'})]:
                    emit(request_id, {'type':kind,'tool_call_id':identifier,'tool_call_name':name,**extra})
                await asyncio.sleep(0)
        try:
            async with locks.setdefault(row['session'], asyncio.Lock()):
                store.write("UPDATE requests SET status='running' WHERE id=?", (request_id,))
                result, trace = await pipeline.answer(row['input'], stage)
                if not result.pinyin: result = finalize_answer(row['input'], result)
                metadata = {name: getattr(result, name) for name in ('citations','grounding_status','grounding_message','pinyin','candidates','prompt_version','normalizations','translation_notice')}
                if research:
                    for change in result.normalizations: research.event(row.get('log_owner') or row['user'],'normalization_applied',{'scope':'answer','normalizations':[change]},row['session'])
                units = result.units or [{'index':0,'language':'zh','text':result.text}]
                languages={'hak' if unit.get('language')=='hak' and not unit.get('label') else 'zh' for unit in units if unit.get('text','').strip()}
                metadata['content_language']='hak' if languages=={'hak'} else 'mixed' if 'hak' in languages else 'zh'
                accepted=next((item for item in reversed(trace) if item['adequate'] and item['status'] in {'matched','translated','found'}),None)
                if accepted:
                    metadata['answer_source']='translation' if accepted['stage']=='hakka_translate' else 'web' if accepted['stage']=='search_web' else 'rag'
                for unit in units:
                    emit(request_id, {'type':'TEXT_BLOCK_DELTA','reply_id':request_id,'block_id':f"text-{unit['index']}",'delta':unit['text'],'unit':unit})
                    blocks.append({'type':'text','text':unit['text']})
                item = {'id':request_id,'role':'assistant','created_at':now(),'content':blocks,'units':units,
                        'finished_reason':'completed','source_trace':trace,'backend':'local_ordered', **metadata}
                store.message(row['session'], item)
                store.write("UPDATE requests SET status='completed',reply=?,trace=?,result_json=? WHERE id=?", (result.text,json.dumps(trace),json.dumps(metadata,ensure_ascii=False),request_id))
                store.write('UPDATE sessions SET title=coalesce(title,?),activity=? WHERE id=?', (row['input'][:28],now(),row['session']))
        except asyncio.CancelledError:
            store.write("UPDATE requests SET status='cancelled' WHERE id=?", (request_id,))
        except Exception:
            store.write("UPDATE requests SET status='failed',reply=? WHERE id=?", ('本機查詢失敗，請重試。',request_id))
        finally:
            tasks.pop(request_id, None)

    def frame(kind, data):
        return 'event: '+kind+'\ndata: '+json.dumps(data,ensure_ascii=False)+'\n\n'

    async def stream(request_id, owner):
        row = request_row(request_id, owner)
        yield frame('accepted',state(row)); cursor = 0; last_write = time.monotonic()
        while True:
            events = store.read('SELECT * FROM events WHERE request=? AND seq>? ORDER BY seq', (request_id,cursor))
            for event in events:
                cursor = event['seq']
                yield frame('event', {'request_id':request_id,'session_id':row['session'],'run_id':request_id,'event':json.loads(event['event'])})
                last_write = time.monotonic()
            row = request_row(request_id, owner)
            if row['status'] not in ('queued','running'):
                # A task can finish between the event read and status read.
                if store.read('SELECT seq FROM events WHERE request=? AND seq>? LIMIT 1', (request_id,cursor)):
                    continue
                yield frame('final',state(row)); break
            if time.monotonic() - last_write >= 3:
                yield ': keepalive\n\n'; last_write = time.monotonic()
            await asyncio.sleep(0.05)

    @router.post('/assistant/text/stream')
    async def submit(body: Submission, request: Request, owner=Depends(user)):
        own(body.session_id, owner)
        existing = store.read('SELECT * FROM requests WHERE id=?', (body.request_id,))
        if existing:
            row = existing[0]
            if (row['user'],row['session'],row['input']) != (owner,body.session_id,body.text):
                fail(409,'request_id_conflict','請求識別碼已使用。')
        else:
            sequence = store.read('SELECT count(*) AS n FROM requests WHERE session=?',(body.session_id,))[0]['n']+1
            store.write('INSERT INTO requests(id,session,user,input,seq,status) VALUES(?,?,?,?,?,?)',(body.request_id,body.session_id,owner,body.text,sequence,'queued'))
            store.message(body.session_id, {'id':'user-'+body.request_id,'role':'user','content':body.text,'created_at':now()})
            store.write('UPDATE requests SET log_owner=? WHERE id=?',(request.headers.get('x-hakka-owner',owner),body.request_id))
            if research: research.event(request.headers.get('x-hakka-owner',owner),'query_submitted',{'chars':len(body.text),'query':body.text,'consent':body.research_consent},body.session_id)
            tasks[body.request_id] = asyncio.create_task(execute(body.request_id))
        return StreamingResponse(stream(body.request_id,owner),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})

    @router.get('/assistant/sessions/{session}/requests/{request_id}')
    def status(session, request_id, owner=Depends(user)):
        row=request_row(request_id,owner)
        if row['session'] != session: fail(404,'request_not_found','找不到這次請求。')
        return state(row)

    @router.get('/assistant/sessions/{session}/requests/{request_id}/stream')
    def follow(session, request_id, owner=Depends(user)):
        row=request_row(request_id,owner)
        if row['session'] != session: fail(404,'request_not_found','找不到這次請求。')
        return StreamingResponse(stream(request_id,owner),media_type='text/event-stream')

    @router.post('/assistant/text/cancel')
    async def cancel(body: dict, owner=Depends(user)):
        session=body.get('session_id');own(session,owner)
        active=store.read("SELECT * FROM requests WHERE session=? AND status='running' LIMIT 1",(session,))
        if not active:return {'status':'already_ended'}
        if body.get('expected_run_id') != active[0]['id']:return {'status':'stale'}
        task=tasks.get(active[0]['id'])
        if task:task.cancel();await task
        return {'status':'accepted'}

    @router.post('/assistant/text/promote')
    def promotion_unavailable(owner=Depends(user)):
        fail(503,'promotion_unavailable','本機試作依送出順序處理訊息，暫未提供插隊。')

    @router.post('/assistant/voice/pass')
    def voice_unavailable(owner=Depends(user)):
        fail(503,'voice_unavailable','本機知識庫對話試作尚未提供語音通話。')

    return router
