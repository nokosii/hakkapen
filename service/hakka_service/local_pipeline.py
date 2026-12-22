"""Local prototype orchestration: knowledge -> translation -> web, with auditable stops."""
import asyncio
from dataclasses import dataclass, field

from .priority_knowledge import PriorityKnowledge
from .answer_text import direct_answer
from .retrieval_queries import needs_explanatory_evidence, literal_translation_request
from .sovereignty import contract, dialect_for, pinyin_requested, normalize


@dataclass
class Answer:
    text: str
    sources: list[dict] = field(default_factory=list)
    adequate: bool = False
    status: str = 'unavailable'
    units: list[dict] = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    citations: list[dict] = field(default_factory=list)
    grounding_status: str = 'no_hit'
    pinyin: dict = field(default_factory=dict)
    candidates: list[dict] = field(default_factory=list)
    grounding_message: str = ''
    prompt_version: str = 'sovereignty-1'
    normalizations: list[dict] = field(default_factory=list)
    translation_notice: str = ''


def finalize_answer(question, answer, retrieved=0):
    machine_candidates=[row for row in answer.candidates if row.get('source_type')=='machine_translation']
    metadata = contract(answer.text, answer.sources, dialect_for(question), pinyin_requested(question), answer.pinyin or None, retrieved)
    for key, value in metadata.items(): setattr(answer, key, value)
    if machine_candidates:answer.candidates=machine_candidates
    if not any(row['source_type'] == 'knowledge' for row in metadata['citations']) and answer.status not in {'translated','matched','clarification'}:
        import re
        answer.text = re.sub(r'(?:根據|依據|參照|依照)(?:本機|優先|上述|這部|該|此)?(?:客語)?(?:熟語典|辭典|字典|知識庫)', '以下內容未附可核對的辭典筆目', answer.text)
        if not metadata['citations']: answer.text = answer.text.replace('有依據', '仍待查證')
    answer.text, changes = normalize(answer.text, dialect_for(question))
    answer.normalizations += changes
    for unit in answer.units: unit['text'], _ = normalize(unit['text'], dialect_for(question))
    return answer


class LocalPipeline:
    def __init__(self, knowledge: PriorityKnowledge, *, translate=None, search=None, assess_knowledge=None, search_with_context=None, remote_knowledge=None):
        self.knowledge = knowledge
        self.translate = translate
        self.search = search
        self.assess_knowledge = assess_knowledge
        self.search_with_context = search_with_context
        self.remote_knowledge=remote_knowledge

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
            retrieved_count = len(chunks)
            if needs_explanatory_evidence(question) or any(chunk.get('match_kind') == 'partial' for chunk in chunks):
                if self.assess_knowledge:
                    chunks, review = await self.assess_knowledge(question, chunks)
                else:
                    chunks, review = [], {'status': 'not_configured'}
                if not chunks:
                    return Answer('知識庫片段不足以回答這個問題與情境。', status='insufficient', evidence={'relevance_review': review,'retrieved_count':retrieved_count})
            seen = set(); units = []
            for chunk in chunks:
                key = chunk.get('entry_id',chunk['chunk_id'])
                if key in seen: continue
                seen.add(key)
                is_hakka = chunk['document_name'] in ('徐兆泉客語熟語典', '客家諺語第一輯')
                units.append({'language': 'hak' if is_hakka else 'zh', 'text': '客語詞彙：' + (chunk['headword'] or '原始資料') + '\n'})
                units.append({'language': 'zh', 'text': '解釋：' + direct_answer(chunk['meaning']) + '\n\n'})
            for index, unit in enumerate(units): unit['index'] = index
            return Answer(''.join(unit['text'] for unit in units).strip(), chunks, True, 'matched', units,
                          {'relevance_review': review} if review else {})

        if self.remote_knowledge:
            result=await run('ragflow_dictionary',lambda:self.remote_knowledge.answer(question,True))
            if not result.adequate and result.status!='order_violation':
                result=await run('ragflow_collections',lambda:self.remote_knowledge.answer(question,False))
            if result.status=='order_violation':return Answer('知識查詢服務未能依指定流程完成，請稍後重試。',status='service_unavailable'),trace
        else:
            result = await run('mcp__ragflow__ragflow_retrieval', retrieve)
        import re
        unsupported = re.search(r'大埔|饒平|詔安|南四縣', question)
        if unsupported and (literal_translation_request(question) or pinyin_requested(question)):
            return finalize_answer(question, Answer(f'{unsupported[0]}腔的全文翻譯與拼音仍在建置中，尚未通過語料與專家評測門檻。目前可使用四縣、海陸；也可繼續查詢該地區的文化與文史資料。',adequate=True,status='clarification')), trace
        if result.adequate: return finalize_answer(question, result), trace

        async def translate():
            if self.translate is None: return Answer('翻譯服務尚未設定。', status='not_configured')
            result = await self.translate(question)
            if result.adequate and not literal_translation_request(question):
                result.adequate = False
                result.status = 'translated_context'
            return result
        translated = await run('hakka_translate', translate)
        if translated.status == 'order_violation': return Answer('備援服務暫時無法依指定順序處理，請稍後重試。', status='insufficient'), trace
        if translated.adequate: return finalize_answer(question, translated), trace

        async def search():
            if self.search_with_context is not None:
                hint = translated.text if translated.status in {'translated', 'translated_context'} else ''
                return await self.search_with_context(question, hint)
            if self.search is None: return Answer('網路搜尋服務尚未設定。', status='not_configured')
            return await self.search(question)
        web = await run('search_web', search)
        if web.adequate: return finalize_answer(question, web, trace[0].get('evidence',{}).get('retrieved_count',0)), trace
        if web.status in {'unauthorized', 'unavailable', 'timeout', 'rate_limited', 'invalid_response', 'not_configured'}:
            return Answer('知識庫目前沒有對應資料，網路備援服務連線或授權失敗，暫時無法完成回答。請稍後重試。', status='service_unavailable'), trace
        if web.status == 'order_violation':
            return Answer('備援服務未能依指定的查詢流程完成，請稍後重試。', status='service_unavailable'), trace
        # Do not claim a source was queried successfully just because it was attempted.
        return Answer('目前查不到足夠資料，暫時無法可靠回答這個問題。請換個說法或補充細節。', status='insufficient'), trace

