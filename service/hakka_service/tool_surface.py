"""Keep the assistant's tools to the ones hakkaGPT provides.

The native toolkit adds workspace file and shell tools, planning, schedule and
team tools on every turn. None of them belong to the Hakka assistant, so each
run removes every tool that is not hakkaGPT's own before the model sees it.
"""
from collections.abc import Callable, Iterable

from agentscope.middleware import MiddlewareBase


class ToolSurfaceMiddleware(MiddlewareBase):
    def __init__(self, allowed: Iterable[str] | Callable[[str], bool]):
        """``allowed`` is a set of tool names or a predicate on a tool name."""
        self.allowed = allowed if callable(allowed) else set(allowed).__contains__

    async def on_reply(self, agent, input_kwargs, next_handler):
        toolkit = agent.toolkit
        names = {tool.name for group in toolkit.tool_groups for tool in group.tools}
        await toolkit.remove_tool([name for name in names if not self.allowed(name)])
        # Group declarations (for example the schedule group's reset tool) go too.
        toolkit.tool_groups = [group for group in toolkit.tool_groups if group.name == "basic"]
        async for event in next_handler(**input_kwargs):
            yield event
