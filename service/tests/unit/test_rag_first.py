from types import SimpleNamespace
import pytest
from hakka_service.rag_first import RagFirstMiddleware, RETRIEVAL_TOOL, TRANSLATION_TOOLS, WEB_TOOLS
from hakka_service.assistant_tools import AssistantTools
from hakka_service.assistant import DialectPromptMiddleware
from hakka_service.prompts import SYSTEM_PROMPT

ALL = {RETRIEVAL_TOOL, *TRANSLATION_TOOLS, *WEB_TOOLS}
async def act(middleware, name):
    async def handler(**kwargs):
        yield name
    return [x async for x in middleware.on_acting(None, {'tool_call':SimpleNamespace(name=name)}, handler)]

async def choice(middleware):
    async def handler(**kwargs):
        yield kwargs['tool_choice']
    return [x async for x in middleware.on_reasoning(None, {}, handler)][0]

async def test_idiom_question_uses_rag_then_translation_then_web():
    from agentscope.message import UserMsg
    middleware = RagFirstMiddleware()
    agent = SimpleNamespace(toolkit=SimpleNamespace(tool_groups=[SimpleNamespace(tools=[SimpleNamespace(name=n) for n in ALL])]))
    async def reply(**kwargs):
        assert kwargs['inputs'].get_text_content() == '眾庄人的籤筒是甚麼意思？'
        first = await choice(middleware)
        assert first.mode == RETRIEVAL_TOOL
        assert str((await act(middleware,'search_web'))[0].state) == 'denied'
        assert str((await act(middleware,'hakka_translate'))[0].state) == 'denied'
        await act(middleware,RETRIEVAL_TOOL)
        second = await choice(middleware)
        assert 'hakka_translate' in second.tools and 'search_web' not in second.tools
        assert str((await act(middleware,'search_web'))[0].state) == 'denied'
        await act(middleware,'hakka_translate')
        third = await choice(middleware)
        assert 'search_web' in third.tools
        assert await act(middleware,'search_web') == ['search_web']
        yield 'passed'
    assert [x async for x in middleware.on_reply(agent, {'inputs':UserMsg('user','眾庄人的籤筒是甚麼意思？')}, reply)] == ['passed']

async def test_missing_rag_still_requires_translation_before_web():
    m=RagFirstMiddleware()
    agent=SimpleNamespace(toolkit=SimpleNamespace(tool_groups=[SimpleNamespace(tools=[SimpleNamespace(name=n) for n in ALL if n != RETRIEVAL_TOOL])]))
    async def reply(**kwargs):
        assert m.retrieved
        assert 'search_web' not in (await choice(m)).tools
        assert '本輪客語資料庫工具未提供' in await m.on_system_prompt(None, SYSTEM_PROMPT)
        await act(m,'hakka_to_chinese')
        assert 'search_web' in (await choice(m)).tools
        yield 'passed'
    assert [x async for x in m.on_reply(agent,{},reply)] == ['passed']

async def test_no_tools_does_not_force_an_unknown_tool():
    m=RagFirstMiddleware()
    agent=SimpleNamespace(toolkit=SimpleNamespace(tool_groups=[]))
    async def reply(**kwargs):
        assert (await choice(m)).mode == 'none'
        yield 'unavailable'
    assert [x async for x in m.on_reply(agent,{},reply)] == ['unavailable']

def test_only_source_tools_are_exposed():
    tools=AssistantTools.__new__(AssistantTools)
    assert all(tools.allowed(n) for n in ALL)
    assert not tools.allowed('mcp__ragflow__delete_dataset')

async def test_existing_sessions_adopt_new_policy():
    prompt=await DialectPromptMiddleware('sixian').on_system_prompt(None,'舊規則直接搜尋網路')
    assert prompt.startswith(SYSTEM_PROMPT) and '舊規則' not in prompt

async def test_rag_result_can_end_without_forcing_fallback_tools():
    m=RagFirstMiddleware();m.available=ALL
    await act(m,RETRIEVAL_TOOL)
    assert (await choice(m)).mode == 'auto'
    assert not m.translated
