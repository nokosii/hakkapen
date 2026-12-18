"""The RAGFlow Hakka knowledge base over MCP, optional (ADR-0002).

V1 connected once per conversation and went on without the knowledge base when
the connection failed or timed out. V2 builds tools for every run, so the tool
list is kept for the process: listed on first use, listed again after
``LIST_TTL_SECONDS``, and after a failed listing the knowledge base is skipped
for ``retry_seconds`` so an unreachable server cannot slow every turn.
Each call opens its own short MCP session (stateless HTTP).
"""
import asyncio
import logging
import time

from agentscope.mcp import HttpMCPConfig, MCPClient
from agentscope.message import TextBlock
from agentscope.tool import ToolBase, ToolMiddlewareBase

from .translation import bounded_text
from .retrieval_queries import retrieval_queries

logger = logging.getLogger("hakka.ragflow")
LIST_TTL_SECONDS = 600.0


class MeaningRetrieval(ToolMiddlewareBase):
    """Search meanings as well as headwords without changing dataset/filter settings."""

    async def on_tool_call(self, tool, input_kwargs, next_handler):
        field = next((key for key in ('question', 'query') if isinstance(input_kwargs.get(key), str)), None)
        queries = retrieval_queries(input_kwargs[field]) if field else [None]
        # Each search retains its original source objects in a separate text block.
        # Do not concatenate multiple JSON results into one invalid JSON document.
        content = []
        last = None
        for query in queries:
            kwargs = {**input_kwargs, field: query} if field else input_kwargs
            async for chunk in next_handler(**kwargs):
                content.extend(chunk.content)
                last = chunk
        if last is not None:
            yield last.model_copy(update={"content": content, "is_last": True})


class BoundedToolText(ToolMiddlewareBase):
    """Cap each text block of a knowledge-base result, as V1 did."""

    async def on_tool_call(self, tool, input_kwargs, next_handler):
        async for chunk in next_handler(**input_kwargs):
            chunk.content = [TextBlock(text=bounded_text(block.text)) if isinstance(block, TextBlock) else block
                             for block in chunk.content]
            yield chunk


class RagflowTools:
    def __init__(self, *, url: str, api_key: str, connect_timeout: float, call_timeout: float,
                 retry_seconds: float, clock=time.monotonic):
        self.configured = bool(url and api_key)
        self.connect_timeout, self.retry_seconds, self.clock = connect_timeout, retry_seconds, clock
        self.client = MCPClient(
            name="ragflow", is_stateful=False, execution_timeout=call_timeout,
            mcp_config=HttpMCPConfig(url=url or "http://unconfigured.invalid/mcp",
                                     headers={"api_key": api_key}, timeout=call_timeout),
        ) if self.configured else None
        self._tools: list[ToolBase] = []
        self._next_list = 0.0
        self._lock = asyncio.Lock()

    async def tools(self) -> list[ToolBase]:
        """The knowledge-base tools, or none while RAGFlow is unset or unreachable."""
        if self.client is None:
            return []
        async with self._lock:
            if self.clock() >= self._next_list:
                await self._list()
            return list(self._tools)

    async def _list(self) -> None:
        try:
            async with asyncio.timeout(self.connect_timeout):
                tools = await self.client.list_tools()
        except Exception as error:  # noqa: BLE001 - any failure means "answer without it"
            self._tools = []
            self._next_list = self.clock() + self.retry_seconds
            logger.warning("ragflow_unavailable", extra={"exc_type": type(error).__name__,
                                                         "retry_seconds": self.retry_seconds})
            return
        for tool in tools:
            # Retrieval only reads; the native default would ask the user first.
            tool.is_read_only = True
            tool._middlewares.append(BoundedToolText())
            if tool.name == "mcp__ragflow__ragflow_retrieval":
                tool._middlewares.append(MeaningRetrieval())
        if not self._tools:
            logger.info("ragflow_tools_listed", extra={"tools": [tool.name for tool in tools]})
        self._tools = tools
        self._next_list = self.clock() + LIST_TTL_SECONDS
