"""V1's compression rule on AgentScope 2: past the token threshold, summarise all but the latest messages."""
from types import SimpleNamespace

import pytest
from agentscope.agent import ContextConfig
from agentscope.message import AssistantMsg, UserMsg
from agentscope.model import FinishedReason
from agentscope.state import AgentState

from hakka_service.compression import TRUNCATED, CompressionMiddleware, MemorySummary

SUMMARY = {"task_overview": "問客語", "current_state": "已回答", "important_discoveries": "無",
           "next_steps": "無", "context_to_preserve": "使用者要拼音"}


class FakeModel:
    def __init__(self, tokens, result=None, error=None):
        self.tokens, self.result, self.error, self.calls = tokens, result, error, []

    async def count_tokens(self, messages, tools=None):
        return self.tokens

    async def generate_structured_output(self, messages, structured_model):
        self.calls.append((messages, structured_model))
        if self.error:
            raise self.error
        return self.result


def agent_with(model, turns=3, summary=""):
    state = AgentState()
    for index in range(turns):
        state.context.append(UserMsg("user", f"問題{index}"))
        state.context.append(AssistantMsg("hakkaGPT", f"回答{index}"))
    state.summary = summary

    async def prepare():
        return {"messages": [], "tools": []}

    async def system_prompt():
        return "系統提示"
    return SimpleNamespace(model=model, state=state, context_config=ContextConfig(),
                           _prepare_model_input=prepare, _get_system_prompt=system_prompt)


async def compress(agent, trigger=200_000, keep=2):
    async def native(**_kwargs):
        raise AssertionError("the native ratio-based compression must not run")
    await CompressionMiddleware(trigger_tokens=trigger, keep_recent=keep).on_compress_context(
        agent, {"context_config": None, "instructions": None}, native)


async def test_below_the_threshold_nothing_changes():
    agent = agent_with(FakeModel(tokens=199_999))
    await compress(agent)
    assert len(agent.state.context) == 6 and agent.model.calls == []


async def test_at_the_threshold_all_but_the_two_latest_messages_are_summarised():
    model = FakeModel(tokens=200_000, result=SimpleNamespace(content=SUMMARY, finished_reason=FinishedReason.COMPLETED))
    agent = agent_with(model)
    await compress(agent)
    assert [msg.get_text_content() for msg in agent.state.context] == ["問題2", "回答2"]
    assert "使用者要拼音" in agent.state.summary and "問客語" in agent.state.summary
    messages, schema = model.calls[0]
    assert schema is MemorySummary
    texts = [msg.get_text_content() for msg in messages]
    assert texts[0] == "系統提示" and texts[1:5] == ["問題0", "回答0", "問題1", "回答1"]
    assert "{current_time}" not in texts[-1]


async def test_an_earlier_summary_is_carried_into_the_next_one():
    model = FakeModel(tokens=300_000, result=SimpleNamespace(content=SUMMARY, finished_reason=FinishedReason.COMPLETED))
    agent = agent_with(model, summary="舊摘要")
    await compress(agent)
    assert model.calls[0][0][1].get_text_content() == "舊摘要"


async def test_a_failed_summary_drops_old_messages_so_the_conversation_goes_on():
    agent = agent_with(FakeModel(tokens=250_000, error=RuntimeError("provider down")))
    await compress(agent)
    assert len(agent.state.context) == 2 and agent.state.summary == TRUNCATED


async def test_too_few_messages_are_left_alone():
    agent = agent_with(FakeModel(tokens=250_000), turns=1)
    await compress(agent)
    assert len(agent.state.context) == 2 and agent.model.calls == []


async def test_an_interrupted_summary_cancels_without_changing_the_context():
    import asyncio
    model = FakeModel(tokens=250_000, result=SimpleNamespace(content={}, finished_reason=FinishedReason.INTERRUPTED))
    agent = agent_with(model)
    with pytest.raises(asyncio.CancelledError):
        await compress(agent)
    assert len(agent.state.context) == 6
