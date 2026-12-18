"""Ordered source policy: RAG first, translation next, web last."""
from agentscope.message import TextBlock
from agentscope.middleware import MiddlewareBase
from agentscope.tool import ToolChoice, ToolResponse

RETRIEVAL_TOOL = "mcp__ragflow__ragflow_retrieval"
TRANSLATION_TOOLS = {"hakka_translate", "hakka_to_chinese"}
WEB_TOOLS = {"search_web", "read_url"}


class RagFirstMiddleware(MiddlewareBase):
    def __init__(self):
        self.retrieved = False
        self.translated = False
        self.available = set()

    async def on_reply(self, agent, input_kwargs, next_handler):
        self.available = {tool.name for group in agent.toolkit.tool_groups for tool in group.tools}
        # A missing source is explicitly unavailable, not an excuse to silently
        # jump to web when a translator is still available.
        self.retrieved = RETRIEVAL_TOOL not in self.available
        self.translated = not bool(TRANSLATION_TOOLS & self.available)
        async for event in next_handler(**input_kwargs):
            yield event

    async def on_system_prompt(self, agent, current_prompt):
        unavailable = []
        if RETRIEVAL_TOOL not in self.available:
            unavailable.append("本輪客語資料庫工具未提供；請明示無法檢索，再評估翻譯。")
        if not TRANSLATION_TOOLS & self.available:
            unavailable.append("本輪翻譯工具未提供；前序來源不足時才評估網路搜尋。")
        return current_prompt + ("\n" + "\n".join(unavailable) if unavailable else "")

    async def on_reasoning(self, agent, input_kwargs, next_handler):
        if not self.retrieved:
            choice = ToolChoice(mode=RETRIEVAL_TOOL)
        else:
            allowed = {RETRIEVAL_TOOL, *TRANSLATION_TOOLS}
            if self.translated:
                allowed |= WEB_TOOLS
            names = sorted(allowed & self.available)
            choice = ToolChoice(mode="auto", tools=names) if names else ToolChoice(mode="none")
        async for event in next_handler(**{**input_kwargs, "tool_choice": choice}):
            yield event

    async def on_acting(self, agent, input_kwargs, next_handler):
        call = input_kwargs.get("tool_call")
        name = call.get("name") if isinstance(call, dict) else getattr(call, "name", None)
        permitted = name == RETRIEVAL_TOOL or (
            self.retrieved and (name in TRANSLATION_TOOLS or self.translated and name in WEB_TOOLS)
        )
        if not permitted:
            yield ToolResponse(state="denied", content=[TextBlock(text="請依序查客語資料庫、翻譯，最後才評估網路搜尋；前序已有充分資料時直接列出候選。")])
            return
        try:
            async for event in next_handler(**input_kwargs):
                yield event
        finally:
            if name == RETRIEVAL_TOOL:
                self.retrieved = True
            elif name in TRANSLATION_TOOLS:
                self.translated = True
