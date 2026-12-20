"""Loopback-only events and governed source operations, with separate administrator credentials."""
from datetime import datetime, timezone
import os
import secrets
import uuid

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import Response


def sovereignty_router(store, knowledge, api_key, persistent_storage=None):
    router = APIRouter()

    def internal(authorization):
        if not secrets.compare_digest(authorization, 'Bearer ' + api_key): raise HTTPException(401, 'unauthorized')

    def admin(authorization):
        token = os.environ.get('HAKKA_GOVERNANCE_TOKEN') or os.environ.get('HAKKA_RESEARCH_EXPORT_TOKEN', '')
        if not token or not secrets.compare_digest(authorization, 'Bearer ' + token): raise HTTPException(401, 'admin_token_required')

    @router.post('/research/event')
    async def event(request: Request, authorization: str = Header(default=''), x_hakka_owner: str = Header(default='')):
        internal(authorization)
        body = await request.json()
        try: identifier = store.event(x_hakka_owner, body.get('event_type'), body.get('payload'), body.get('session_id', ''))
        except (ValueError, TypeError): raise HTTPException(400, 'invalid_event')
        return {'event_id': identifier}

    @router.get('/research/export')
    def export(format: str = 'json', authorization: str = Header(default='')):
        token = os.environ.get('HAKKA_RESEARCH_EXPORT_TOKEN', '')
        if not token or not secrets.compare_digest(authorization, 'Bearer ' + token): raise HTTPException(401, 'export_token_required')
        if format not in {'json','csv'}: raise HTTPException(400, 'invalid_format')
        return Response(store.export(format), media_type='application/json' if format == 'json' else 'text/csv',
                        headers={'Content-Disposition': f'attachment; filename="hakkagpt-events.{format}"', 'Cache-Control':'no-store'})

    @router.post('/governance/reports')
    async def report(request: Request, authorization: str = Header(default=''), x_hakka_owner: str = Header(default='')):
        internal(authorization); body = await request.json()
        try: identifier = store.report(x_hakka_owner, body.get('category'), str(body.get('source_id','')), str(body.get('description','')))
        except (ValueError, TypeError): raise HTTPException(400, 'invalid_report')
        return {'id': identifier, 'status':'pending'}

    @router.get('/governance/my-reports')
    def my_reports(authorization: str = Header(default=''), x_hakka_owner: str = Header(default='')):
        internal(authorization); return {'items':store.reports(x_hakka_owner)}

    @router.post('/governance/contributions')
    async def contribution(request: Request, authorization: str = Header(default=''), x_hakka_owner: str = Header(default='')):
        internal(authorization)
        try: identifier = store.contribute(x_hakka_owner, await request.json())
        except (ValueError, TypeError): raise HTTPException(400, 'invalid_contribution')
        return {'id':identifier,'status':'pending','message':'資料將於授權與內容覆核後才公開引用。'}

    @router.get('/governance/queue')
    def queue(authorization: str = Header(default='')):
        admin(authorization); return store.queue()

    @router.post('/governance/revise')
    async def revise(request: Request, authorization: str = Header(default='')):
        admin(authorization); body = await request.json()
        identifier = str(body.get('entry_id') or 'community-' + str(uuid.uuid4()))
        prior = knowledge.get_entry(identifier) or {}
        data = {**prior, **body.get('changes', {})}
        if prior and data.get('headword') != prior.get('headword') and 'pinyin_by_dialect' not in body.get('changes', {}):
            data['pinyin_by_dialect'] = {}; data['pinyin_verified'] = False
        if not data.get('headword') or not data.get('meaning'): raise HTTPException(400, 'entry_and_meaning_required')
        data.setdefault('source_level','L4'); data.setdefault('document_name','社群貢獻（覆核資料）')
        data.setdefault('supplement', not bool(prior))
        data.setdefault('region','未標示'); data.setdefault('license_status','unknown')
        data.setdefault('review_status','管理者覆核版本')
        if data.get('supplement') and body.get('status','active') in {'active','disputed'} and data.get('license_status') != 'authorized':
            raise HTTPException(400, 'source_permission_required')
        try: result = store.revise(identifier, data, body.get('status','active'), str(body.get('reason','')), str(body.get('actor','token-admin')))
        except ValueError as error: raise HTTPException(400, str(error))
        return result

    @router.post('/governance/resolve')
    async def resolve(request: Request, authorization: str = Header(default='')):
        admin(authorization); body = await request.json()
        try: store.resolve_report(str(body.get('id','')), body.get('status'), str(body.get('resolution','')))
        except ValueError: raise HTTPException(400, 'invalid_status')
        return {'ok':True}

    @router.post('/governance/decide')
    async def decide(request: Request, authorization: str = Header(default='')):
        admin(authorization); body=await request.json()
        try: store.decide_contribution(str(body.get('id','')),body.get('decision'),str(body.get('reason','')),str(body.get('actor','token-admin')))
        except ValueError as error: raise HTTPException(400,str(error))
        return {'ok':True}

    @router.post('/governance/revoke-consent')
    async def revoke(request: Request, authorization: str = Header(default='')):
        admin(authorization); body=await request.json()
        try: count=store.revoke_consent(str(body.get('person_id','')),str(body.get('reason','')),str(body.get('actor','token-admin')))
        except ValueError as error: raise HTTPException(400,str(error))
        return {'withdrawn':count}

    @router.get('/governance/history/{identifier}')
    def history(identifier: str):
        with store.db() as db:
            rows = db.execute('SELECT version,status,reason,created_at FROM entry_versions WHERE entry_id=? ORDER BY version', (identifier,)).fetchall()
        return {'entry_id':identifier,'versions':[{'version':row[0],'status':row[1],'reason':row[2],'created_at':row[3]} for row in rows]}

    @router.get('/sovereignty/capabilities')
    def capabilities():
        counts = knowledge.dialect_coverage()
        return {'prompt_version':'sovereignty-1','persistent_storage_confirmed':persistent_storage,'research_mode':os.environ.get('HAKKA_RESEARCH_MODE') == '1',
                'research_text_recording':os.environ.get('HAKKA_RESEARCH_RECORD_TEXT') == '1',
                'dialects':[{ 'code':code, 'name':name, **counts.get(code,{}),
                  'status':'available' if code in {'sixian','hailu'} else 'building',
                  'reason':'' if code in {'sixian','hailu'} else '尚缺授權語料、核定拼音及專家評測，未開放生成或翻譯。' }
                 for code,name in [('sixian','四縣'),('hailu','海陸'),('dapu','大埔'),('raoping','饒平'),('zhaoan','詔安'),('nansixian','南四縣')]],
                'gates':{'minimum_entries':100,'pinyin_coverage':0.8,'expert_evaluation':0.85,'status':'研究團隊可依計畫調整；新腔調須有實際評測報告才可啟用'},
                'voice_input':{'status':'disabled_by_user'},'pronunciation_scoring':{'status':'building','reason':'未接入經驗證的音節對齊與評分服務，不提供模擬分數'},
                'elder_voice':{'status':'disabled','reason':'須有書面授權、用途與撤回紀錄；目前無授權聲音資產'},
                'local_data_priority':True,'governance_policy_version':'community-1'}

    return router
