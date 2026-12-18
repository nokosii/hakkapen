"""A scripted model: the real native model is built, but this middleware answers instead.

Each reply is `回覆：<last user text>`, streamed in pieces, so tests can see
deltas, tell users apart and count model calls per request. A test that needs a
turn to stay running registers its text in ``holds``: the model call then waits
until the test sets that event. Directives at the start of the user text steer one call:

- `[wait:NAME]` streams the first piece, then waits until the test releases
  `NAME` (`gates.release[NAME].set()`); `gates.reached[NAME]` is set on arrival.
- `[slowstop:NAME]` makes a stop wait, after the cancellation arrives, until
  `NAME` is released: the run stays `stopping` meanwhile.
- `[flood:N]` streams N extra one-character pieces first.
- `[slow:SECONDS]` sleeps that long between pieces (used across processes).
"""
import asyncio
import re
from collections import defaultdict

from agentscope.app._execution import current_run
from agentscope.message import TextBlock
from agentscope.middleware import MiddlewareBase
from agentscope.model import ChatResponse

DIRECTIVE = re.compile(r"\[(wait|slowstop|flood|slow):([^\]]+)\]")


class Gates:
    def __init__(self):
        self.release = defaultdict(asyncio.Event)
        self.reached = defaultdict(asyncio.Event)
        # session ID -> gate name: hold that session's next run while it is prepared.
        self.preparing: dict[str, str] = {}


class ScriptedModel(MiddlewareBase):
    def __init__(self, log, gates: Gates | None = None, holds=None):
        self.log = log
        self.gates = gates or Gates()
        self.holds: dict[str, asyncio.Event] = holds if holds is not None else {}

    async def on_model_call(self, agent, input_kwargs, next_handler):
        ref = current_run.get()
        messages = input_kwargs["messages"]
        user_texts = [message.get_text_content() for message in messages if message.role == "user"]
        self.log.append({"request_id": ref.request_id, "user_id": ref.user_id, "session_id": ref.session_id,
                         "user_texts": user_texts, "tools": list(input_kwargs.get("tools") or []),
                         "system": "\n".join(message.get_text_content() or "" for message in messages
                                              if message.role == "system")})
        if (hold := self.holds.get(user_texts[-1])) is not None:
            await asyncio.wait_for(hold.wait(), timeout=30)
        last = user_texts[-1] or ""
        directives = dict(DIRECTIVE.findall(last))
        reply = "回覆：" + last
        middle = len(reply) // 2
        pieces = ["~"] * int(directives.get("flood", 0)) + [reply[:middle], reply[middle:]]
        delay = float(directives.get("slow", 0))
        gates = self.gates

        async def stream():
            text = ""
            try:
                for index, piece in enumerate(pieces):
                    text += piece
                    # Streamed pieces are deltas; the last response holds the whole text.
                    yield ChatResponse(content=[TextBlock(text=piece)], is_last=False)
                    if delay:
                        await asyncio.sleep(delay)
                    if index == len(pieces) - 2 and "wait" in directives:
                        gates.reached[directives["wait"]].set()
                        await gates.release[directives["wait"]].wait()
            except asyncio.CancelledError:
                if "slowstop" in directives:
                    await gates.release[directives["slowstop"]].wait()
                raise
            yield ChatResponse(content=[TextBlock(text=text)], is_last=True)
        return stream()
