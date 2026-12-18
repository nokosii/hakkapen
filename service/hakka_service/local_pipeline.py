"""Local prototype orchestration: knowledge -> translation -> web, with auditable stops."""
import asyncio
from dataclasses import dataclass, field

from .priority_knowledge import PriorityKnowledge
from .answer_text import direct_answer
from .retrieval_queries import needs_explanatory_evidence, literal_translation_request


@dataclass
class Answer:
    text: str
    sources: list[dict] = field(default_factory=list)
    adequate: bool = False
    status: str = 'unavailable'
    units: list[dict] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)


class LocalPipeline:
    def __init__(self, knowledge: PriorityKnowledge, *, translate=None, search=None, assess_knowledge=None, search_with_context=None):
        self.knowledge = knowledge
        self.translate = translate
        self.search = search
        self.assess_knowledge = assess_knowledge
        self.search_with_context = search_with_context

    async def answer(self, question: str, stage):
        trace = []
        async def run(name, operation):
            await stage(name, 'start', None)
            result = await operation()
            trace.append({'stage': name, 'status': result.status, 'adequate': result.adequate, **({'evidence': result.evidence} if result.evidence else {})})
            await stage(name, 'result', result)
            return result

        async def retrieve():
            if not self.knowledge.available:
                return Answer('本機優先知識庫尚未載入。')
            chunks = await asyncio.to_thread(self.knowledge.search, question)
            if not chunks:
                return Answer('本機優先知識庫沒有足夠相關資料。', status='no_match')
            review = {}
            if needs_explanatory_evidence(question) or any(chunk.get('match_kind') == 'partial' for chunk in chunks):
                if self.assess_knowledge:
                    chunks, review = await self.assess_knowledge(question, chunks)
                else:
                    chunks, review = [], {'status': 'not_configured'}
                if not chunks:
                    return Answer('知識庫片段不足以回答這個問題與情境。', status='insufficient', evidence={'relevance_review': review})
            seen = set(); units = []
            for chunk in chunks:
                key = chunk['headword'] or chunk['chunk_id']
                if key in seen: continue
                seen.add(key)
                is_hakka = chunk['document_name'] in ('徐兆泉客語熟語典', '客家諺語第一輯')
                units.append({'language': 'hak' if is_hakka else 'zh', 'text': '客語詞彙：' + (chunk['headword'] or '原始資料') + '\n'})
                units.append({'language': 'zh', 'text': '解釋：' + direct_answer(chunk['meaning']) + '\n\n'})
            for index, unit in enumerate(units): unit['index'] = index
            return Answer(''.join(unit['text'] for unit in units).strip(), chunks, True, 'matched', units,
                          {'relevance_review': review} if review else {})

        result = await run('mcp__ragflow__ragflow_retrieval', retrieve)
        if result.adequate: return result, trace

        async def translate():
            if self.translate is None: return Answer('翻譯服務尚未設定。', status='not_configured')
            result = await self.translate(question)
            if result.adequate and not literal_translation_request(question):
                result.adequate = False
                result.status = 'translated_context'
            return result
        translated = await run('hakka_translate', translate)
        if translated.status == 'order_violation': return Answer('備援服務暫時無法依指定順序處理，請稍後重試。', status='insufficient'), trace
        if translated.adequate: return translated, trace

        async def search():
            if self.search_with_context is not None:
                hint = translated.text if translated.status in {'translated', 'translated_context'} else ''
                return await self.search_with_context(question, hint)
            if self.search is None: return Answer('網路搜尋服務尚未設定。', status='not_configured')
            return await self.search(question)
        web = await run('search_web', search)
        if web.adequate: return web, trace
        if web.status in {'unauthorized', 'unavailable', 'timeout', 'rate_limited', 'invalid_response', 'not_configured'}:
            return Answer('知識庫目前沒有對應資料，網路備援服務連線或授權失敗，暫時無法完成回答。請稍後重試。', status='service_unavailable'), trace
        if web.status == 'order_violation':
            return Answer('備援服務未能依指定的查詢流程完成，請稍後重試。', status='service_unavailable'), trace
        # Do not claim a source was queried successfully just because it was attempted.
        return Answer('目前查不到足夠資料，暫時無法可靠回答這個問題。請換個說法或補充細節。', status='insufficient'), trace

