"""The Hakka assistant's tools, built for each run and bound to its session.

The run's dialect is read once, when its tools are built, so a dialect change
(from the API or from ``set_dialect``) applies from the next turn (#10).
Morari's timer, quick-command, memory, sandbox and team tools are not carried
over (V2-EXTRAS); the native toolkit's own tools are removed by tool_surface.py.
"""
import asyncio
import inspect
import json

import httpx
from agentscope.permission import PermissionBehavior, PermissionDecision
from agentscope.tool import FunctionTool

from .ragflow import RagflowTools
from .search import GoogleSearch, SearchQueryRejected, SearchUnavailable, SerpApi, Serpent, SerpsBot, Tavily
from .search import UrlRefused
from .session_settings import DIALECT_LABELS, Dialect, SessionSettingsStore, unsupported_dialect
from .translation import HakkaTranslator, bounded_text
from .priority_knowledge import PriorityKnowledge
from .rag_first import RETRIEVAL_TOOL

TOOL_NAMES = frozenset({"hakka_translate", "hakka_to_chinese", "set_dialect", "search_web", "read_url"})
# Knowledge-base tools are named by the MCP server; they all carry this prefix.
RAGFLOW_PREFIX = "mcp__ragflow__"
ALLOW = PermissionDecision(behavior=PermissionBehavior.ALLOW, message="hakkaGPT assistant tool.")


def search_providers(settings):
    """search_web's base order, used for unmeasured providers and ties (Morari's order)."""
    timeout = settings.search_timeout_seconds
    return [
        SerpApi(api_key=settings.serpapi_api_key.get_secret_value(), timeout=timeout),
        Serpent(api_key=settings.serpent_api_key.get_secret_value(), timeout=timeout),
        Tavily(api_key=settings.tavily_api_key.get_secret_value(), timeout=timeout),
        SerpsBot(api_key=settings.serpsbot_api_key.get_secret_value(), api_url=settings.serpsbot_api_url,
                 timeout=timeout),
    ]


class AssistantTools:
    """Builds one run's tools; shared state (cooldowns, knowledge base) lives for the process."""

    def __init__(self, settings, engine, run_db, *, translate_transport=None):
        """``run_db(fn, *args)`` runs synchronous database work off the event loop."""
        self.settings, self.run_db = settings, run_db
        self.dialects = SessionSettingsStore(engine)
        self.priority = PriorityKnowledge(settings.priority_kb_path)
        self.translator = HakkaTranslator(
            api_key=settings.gohakka_pro_api_key.get_secret_value(), url=settings.hakka_translate_url,
            timeout=settings.hakka_translate_timeout_seconds, transport=translate_transport)
        self.ragflow = RagflowTools(
            url=settings.ragflow_mcp_url, api_key=settings.ragflow_api_key.get_secret_value(),
            connect_timeout=settings.ragflow_connect_timeout_seconds,
            call_timeout=settings.ragflow_call_timeout_seconds, retry_seconds=settings.ragflow_retry_seconds)

    def allowed(self, name: str) -> bool:
        return name in {"hakka_translate", "hakka_to_chinese", "search_web", "read_url"} or name == "mcp__ragflow__ragflow_retrieval"

    def search(self) -> GoogleSearch:
        return GoogleSearch(providers=search_providers(self.settings),
                            cooldown_seconds=self.settings.search_cooldown_seconds)

    async def build(self, user_id: str, session_id: str, dialect: str | None = None) -> list:
        """``dialect`` is the one the run's prompt shows; read here when not given."""
        translator, dialects, search, db = self.translator, self.dialects, self.search, self.run_db
        # Read once: a change made during this run applies from the next one.
        if dialect is None:
            dialect = await db(dialects.dialect, session_id)

        async def hakka_translate(text: str, include_pinyin: bool = False) -> str:
            """將華文翻譯成這段對話設定腔調的客語，預設只回傳客語漢字、不附拼音。

            Args:
                text: 要翻譯的華文文字，不可超過 300 字。
                include_pinyin: 是否一併回傳拼音，預設 False（不附拼音）；只有使用者明確要求拼音、羅馬字、讀音，或問「怎麼念／怎麼唸」「怎麼發音」等發音資訊，或已設定持續附拼音時才設為 True；問「怎麼講」「怎麼說」或只要求翻譯都不算，維持 False。
            """
            return await translator.to_hakka(text, dialect, include_pinyin)

        async def hakka_to_chinese(text: str, include_pinyin: bool = False) -> str:
            """將這段對話設定腔調的客語翻譯成華語，預設只回傳華語文字、不附拼音。

            Args:
                text: 要翻譯的客語文字，不可超過 300 字。
                include_pinyin: 是否一併回傳客語原文的拼音，預設 False（不附拼音）；只有使用者明確要求拼音、羅馬字、讀音，或問「怎麼念／怎麼唸」「怎麼發音」等發音資訊，或已設定持續附拼音時才設為 True；問「怎麼講」「怎麼說」或只要求翻譯都不算，維持 False。
            """
            return await translator.to_chinese(text, dialect, include_pinyin)

        async def set_dialect(dialect: Dialect) -> str:
            """把這段對話之後使用的客語腔調設為四縣或海陸，從使用者的下一則訊息開始生效。

            Args:
                dialect: sixian（四縣）或 hailu（海陸）。
            """
            if dialect not in DIALECT_LABELS:
                return unsupported_dialect(dialect)
            await db(dialects.set_dialect, session_id, user_id, dialect)
            return f"已設定為{DIALECT_LABELS[dialect]}腔，從下一則訊息開始生效。"

        async def search_web(query: str, limit: int = 5) -> str:
            """搜尋網路上的最新資訊。

            Args:
                query: 搜尋關鍵字，1~3 個詞即可。
                limit: 最多回傳幾筆結果，預設 5 筆。
            """
            client = search()
            try:
                results = await client.search(query=query, limit=max(1, min(limit, 10)))
            except SearchQueryRejected:
                return "搜尋服務拒絕了這組關鍵字，請換一組關鍵字。"
            except SearchUnavailable:
                return "目前所有搜尋服務都無法使用，請稍後再試。"
            finally:
                await client.close()
            if not results:
                return f"搜尋「{query}」沒有找到結果。"
            return bounded_text(json.dumps(results, ensure_ascii=False))

        async def read_url(url: str, max_chars: int = 12000) -> str:
            """讀取網頁的可見文字。

            Args:
                url: 要讀取的網頁網址（http 或 https）。
                max_chars: 最多回傳幾個字元，預設 12000 個。
            """
            client = search()
            try:
                text = await client.read_url(url=url, max_chars=max(1, min(max_chars, 20000)))
            except UrlRefused as error:
                return f"無法讀取這個網址：{error}"
            except httpx.HTTPStatusError as error:
                return f"讀取網頁失敗：HTTP {error.response.status_code}"
            except httpx.HTTPError:
                return "讀取網頁失敗：連線錯誤或逾時。"
            finally:
                await client.close()
            return bounded_text(text) if text else "這個網頁沒有可讀取的文字。"

        tools = [FunctionTool(func, is_read_only=func is not set_dialect,
                              is_concurrency_safe=func is not set_dialect, permission=ALLOW)
                 for func in (hakka_translate, hakka_to_chinese, set_dialect, search_web, read_url)]
        for tool in tools:
            # Unknown arguments (for example a forged dialect) are refused by the schema.
            tool.input_schema["additionalProperties"] = False
        if self.priority.available:
            async def priority_retrieval(question: str, page_size: int = 10) -> str:
                """先查指定優先資料的詞目、華語釋義及例句；未命中才查其他客語資料庫。

                Args:
                    question: 要查詢的詞彙、華語詞義或問題。
                    page_size: 最多回傳幾筆，預設10。
                """
                chunks = await asyncio.to_thread(self.priority.search, question, page_size)
                if chunks:
                    return json.dumps({'code': 0, 'backend': 'local_priority', 'data': {'chunks': chunks}}, ensure_ascii=False)
                remote = next((tool for tool in await self.ragflow.tools() if tool.name == RETRIEVAL_TOOL), None)
                if remote is None:
                    return json.dumps({'code': 0, 'data': {'chunks': []}, 'message': '指定優先資料查無足夠結果，其他客語資料庫未提供或暫時無法連線。'}, ensure_ascii=False)
                properties = remote.input_schema.get('properties', {})
                field = 'question' if 'question' in properties else 'query'
                kwargs = {field: question}
                if 'page_size' in properties:
                    kwargs['page_size'] = max(1, min(page_size, 20))
                # Preserve the existing dataset when the remote schema requires it.
                if 'dataset_id' in properties:
                    kwargs['dataset_id'] = '8ef714782e8011f1b01677abf4d4d3da'
                if 'dataset_ids' in properties:
                    kwargs['dataset_ids'] = ['8ef714782e8011f1b01677abf4d4d3da']
                result = await remote(**kwargs)
                responses = []
                if inspect.isasyncgen(result):
                    async for chunk in result:
                        responses.extend(chunk.content)
                else:
                    responses.extend(result.content)
                return json.dumps({'data': [json.loads(block.text) if block.text.strip().startswith(('{','[')) else {'text': block.text}
                    for block in responses if hasattr(block, 'text')]}, ensure_ascii=False)

            priority_retrieval.__name__ = RETRIEVAL_TOOL
            retrieval = FunctionTool(priority_retrieval, is_read_only=True, is_concurrency_safe=True, permission=ALLOW)
            return [tool for tool in [*tools, retrieval] if self.allowed(tool.name)]
        return [tool for tool in [*tools, *await self.ragflow.tools()] if self.allowed(tool.name)]
