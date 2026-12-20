"""Short explicit translations via GoHakka infra; never a dictionary evidence source."""
import hashlib
import math
import re

import httpx

from .local_pipeline import Answer
from .pronoun_rules import review_pronouns
from .retrieval_queries import literal_translation_request, request_material, scenario_task
from .sovereignty import dialect_for, empty_pinyin, normalize, pinyin_requested


def translation_input(question):
    material=request_material(question)
    if scenario_task(question): return material
    quoted=re.search(r'[「『"“](.+?)[」』"”]',material,re.S)
    if quoted:return quoted[1].strip()
    text=re.sub(r'^(?:請)?(?:幫我)?(?:把|將)?\s*','',material)
    text=re.sub(r'^(?:翻譯|華語轉客語|客語轉華語)[：:]\s*','',text)
    text=re.sub(r'[，,\s]*(?:翻(?:譯)?(?:成|為)|譯成)(?:四縣|海陸)?(?:腔)?(?:客語|客家話|華語).*$','',text,flags=re.S)
    return text.strip()


class InfraTranslation:
    def __init__(self,base_url,token,legacy,*,transport=None,pronoun_reviewer=None):
        self.base=base_url.rstrip('/')
        self.token=token
        self.legacy=legacy
        self.transport=transport
        self.pronoun_reviewer=pronoun_reviewer

    async def translate(self,question):
        source=translation_input(question)
        # Full drafts and poetry have their own single-translation path. Cultural
        # questions continue to obtain context before web search, not model answers.
        if not self.token or not literal_translation_request(question) or not source or len(source)>180 or '\n' in source or '\r' in source or re.search(r'新詩|全文|整篇|長文',question):
            return await self.legacy.translate(question)
        result=await self._short(source,question)
        if result.status=='clarification':return result
        if not result.adequate:
            fallback=await self.legacy.translate(question)
            fallback.evidence={**fallback.evidence,'candidate_translation':result.evidence}
            if fallback.adequate:fallback.translation_notice='目前僅取得備援的單一譯文，未提供多候選；請先核對內容。'
            return fallback
        if pinyin_requested(question):
            # Infra does not return pinyin. Request the established service, but
            # never pair a different translation's reading with these candidates.
            reading=await self.legacy.translate(question)
            if reading.status=='clarification':return reading
            for row in result.candidates:
                if normalize(reading.text,result.pinyin['dialect'])[0]==row['word'] and reading.pinyin.get('text'):
                    row['pinyin']={**reading.pinyin,'verified':False}
            if result.candidates[0]['pinyin'].get('text'):result.pinyin=result.candidates[0]['pinyin']
            else:result.pinyin['system']='新版翻譯未附拼音；已請求既有服務，未取得相同譯文的可對照讀音'
            result.evidence['pinyin_service_status']=reading.status
        return result

    async def _short(self,source,question):
        dialect=dialect_for(question)
        to_zh=bool(re.search(r'客語轉華語|翻(?:譯)?成華語',question))
        direction='hakka' if to_zh else 'mandarin'
        target='mandarin' if to_zh else 'hakka'
        payload={'text':source,'source':direction,'dialect_id':dialect,'top_k':'3'}
        evidence={'provider':'gohakka_infra','top_k':3}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(120,connect=15),transport=self.transport) as client:
                response=await client.post(self.base+'/v1/translate',headers={'Authorization':'Bearer '+self.token},data=payload)
                response.raise_for_status()
                body=response.json()
            rows=body.get('candidates')
            if body.get('object')!='translation' or body.get('source')!=direction or body.get('target')!=target or (not to_zh and body.get('dialect_id')!=dialect):raise ValueError('invalid_translation_metadata')
            if not isinstance(rows,list) or not 1<=len(rows)<=3:raise ValueError('missing_translation_candidates')
            if any(not isinstance(row,dict) or not isinstance(row.get('text'),str) or not row['text'].strip() or type(row.get('probability')) not in {int,float} or not math.isfinite(row['probability']) or not 0<=row['probability']<=1 for row in rows):raise ValueError('invalid_translation_candidates')
            if body.get('text')!=rows[0]['text'] or abs(sum(row['probability'] for row in rows)-1)>.02 or any(a['probability']<b['probability'] for a,b in zip(rows,rows[1:])):raise ValueError('invalid_candidate_ranking')
            candidates=[];normalizations=[]
            for index,row in enumerate(rows):
                word=row['text'].strip().replace('*','');probability=row['probability']
                if not word:raise ValueError('empty_candidate')
                if not to_zh:
                    word,review=await review_pronouns(source,word,self.pronoun_reviewer,'海陸' if dialect=='hailu' else '四縣')
                    if review.get('status')=='needs_context':
                        return Answer('這裡的「我們」包含聽話者嗎？包含時用「𫣆／𫣆兜」；不包含時用「𠊎兜」。',adequate=True,status='clarification',evidence=evidence)
                    if review.get('changed'):probability=None
                word,changes=normalize(word,dialect)
                normalizations+=changes
                identifier='mt-'+hashlib.sha256((str(body.get('request_id',''))+'|'+str(index)+'|'+row['text']).encode()).hexdigest()[:24]
                candidates.append({'id':identifier,'source_id':identifier,'word':word,'entry':word,'meaning':source,'gloss':source,
                    'source_name':'GoHakka 新版翻譯 API','source_type':'machine_translation','source_level':'MT',
                    'dialect':dialect,'language':'zh' if to_zh else 'hak','region':'未標示','license_status':'機器生成',
                    'review_status':'未經覆核','pinyin':empty_pinyin(dialect,pinyin_requested(question)),
                    'context':'原文：'+source,'difference':'機器翻譯候選，沒有原典詞目支持；請依語境比較，未經人工覆核。',
                    'rank_reason':'按模型候選原始次序排列，相對機率不是正確率。','probability':probability,'model_id':body.get('model_id','')})
            evidence.update(request_id=body.get('request_id'),model_id=body.get('model_id'),candidate_count=len(candidates))
            text=candidates[0]['word']
            return Answer(text,adequate=True,status='translated',candidates=candidates,pinyin=empty_pinyin(dialect,pinyin_requested(question)),normalizations=normalizations,
                          units=[{'index':0,'language':'zh' if to_zh else 'hak','dialect':dialect,'text':text}],evidence=evidence)
        except (httpx.HTTPError,ValueError,TypeError,KeyError,AttributeError) as error:
            status=getattr(getattr(error,'response',None),'status_code',None)
            kind='unauthorized' if status in {401,403} else 'rate_limited' if status==429 else 'invalid_response' if isinstance(error,(ValueError,TypeError,KeyError,AttributeError)) else 'unavailable'
            return Answer('',status=kind,evidence={**evidence,'http_status':status,'error':kind})
