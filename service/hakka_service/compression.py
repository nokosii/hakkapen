"""Long-conversation compression with V1's rule: past 200k tokens, summarise all but the 2 latest messages.

AgentScope 2 compresses by ratios of the model's context size; V1 (AgentScope 1)
compressed at a fixed token count and kept a fixed number of recent messages.
This middleware replaces the native compression step with V1's rule and V1's
summary fields (hakkagpt/memory/summary_schema.py). The summary is written by
the run's own model, which is the production compression model
(google/gemini-3.7-flash). If summarising fails, the old messages are dropped
with a note instead, as the native fallback does, so the conversation goes on.
"""
import asyncio
import logging
from copy import deepcopy
from datetime import UTC, datetime

from agentscope.message import SystemMsg, UserMsg
from agentscope.middleware import MiddlewareBase
from agentscope.model import FinishedReason
from pydantic import BaseModel, Field

logger = logging.getLogger("hakka.compression")
TRUNCATED = "<system-info>Some earlier messages were truncated for limited context.</system-info>"


class MemorySummary(BaseModel):
    task_overview: str = Field(max_length=300, description="使用者的核心需求與成功標準")
    current_state: str = Field(max_length=400, description="已完成的工作與重要結論")
    important_discoveries: str = Field(max_length=400, description="技術限制、決策、失敗嘗試")
    next_steps: str = Field(max_length=300, description="待辦事項與優先順序")
    context_to_preserve: str = Field(max_length=300, description="使用者偏好、人名等需保留的資訊")


class CompressionMiddleware(MiddlewareBase):
    def __init__(self, *, trigger_tokens: int, keep_recent: int):
        self.trigger_tokens, self.keep_recent = trigger_tokens, keep_recent

    async def on_compress_context(self, agent, input_kwargs, next_handler):
        # The native step is never called: its ratios would compress at another size.
        cfg = input_kwargs.get("context_config") or agent.context_config
        tokens = await agent.model.count_tokens(**await agent._prepare_model_input())
        if tokens < self.trigger_tokens:
            return
        context = agent.state.context
        split = len(context) - self.keep_recent
        if split <= 0:
            logger.warning("compression_skipped", extra={"tokens": tokens, "messages": len(context)})
            return
        older, recent = context[:split], context[split:]
        prompt = cfg.compression_prompt.replace("{current_time}", datetime.now(UTC).isoformat(timespec="seconds"))
        messages = [SystemMsg(name="system", content=await agent._get_system_prompt())]
        if agent.state.summary:
            messages.append(UserMsg("user", agent.state.summary))
        messages += [*older, UserMsg(name="user", content=prompt)]
        summary = None
        try:
            result = await agent.model.generate_structured_output(messages=messages, structured_model=MemorySummary)
        except Exception as error:  # noqa: BLE001 - fall back like the native step
            logger.warning("compression_summary_failed", extra={"exc_type": type(error).__name__})
        else:
            if result.finished_reason == FinishedReason.INTERRUPTED:
                raise asyncio.CancelledError()
            summary = cfg.summary_template.format(**result.content)
        agent.state.summary = summary or agent.state.summary or TRUNCATED
        agent.state.context = deepcopy(recent)
        logger.info("compression_done", extra={"tokens": tokens, "compressed": len(older),
                                               "kept": len(recent), "summarised": summary is not None})
