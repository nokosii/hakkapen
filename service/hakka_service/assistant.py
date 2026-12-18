"""The Hakka assistant of each run: its middlewares and its tools.

The native runtime asks two factories per run: middlewares first, then tools.
The session's dialect is read once in the first and handed to the second, so
the prompt and the translation tools of one run always agree. A Hakka voice
turn uses the dialect its speech was recognised in instead, which its reply is
also translated and spoken in (#13). The Coordinator
runs one turn per session at a time, so the session id keys the hand-off.
"""
from agentscope.app._execution import current_run
from agentscope.middleware import MiddlewareBase

from .assistant_tools import AssistantTools
from .compression import CompressionMiddleware
from .prompts import SYSTEM_PROMPT, dialect_section
from .tool_surface import ToolSurfaceMiddleware
from .rag_first import RagFirstMiddleware


class DialectPromptMiddleware(MiddlewareBase):
    def __init__(self, dialect: str):
        self.dialect = dialect

    async def on_system_prompt(self, agent, current_prompt):
        # Existing sessions must adopt the current retrieval policy too.
        return SYSTEM_PROMPT + "\n\n" + dialect_section(self.dialect)


class HakkaAssistant:
    def __init__(self, settings, engine, run_db, *, turn_voice=None, translate_transport=None):
        """``turn_voice(request_id)`` gives a voice turn's (language, dialect)."""
        self.settings, self.turn_voice = settings, turn_voice
        self.tools_factory = AssistantTools(settings, engine, run_db, translate_transport=translate_transport)
        self._run_dialects: dict[str, str] = {}

    async def middlewares(self, user_id, agent_id, session_id, *_args):
        tools = self.tools_factory
        ref = current_run.get()
        dialect = None
        if ref is not None and self.turn_voice is not None:
            language, voice_dialect = await tools.run_db(self.turn_voice, ref.request_id)
            dialect = voice_dialect if language == "hak" else None
        if dialect is None:
            dialect = await tools.run_db(tools.dialects.dialect, session_id)
        self._run_dialects[session_id] = dialect
        return [
            ToolSurfaceMiddleware(allowed=tools.allowed),
            DialectPromptMiddleware(dialect),
            RagFirstMiddleware(),
            CompressionMiddleware(trigger_tokens=self.settings.compression_trigger_tokens,
                                  keep_recent=self.settings.compression_keep_recent),
        ]

    def run_dialect(self, session_id: str) -> str:
        """The dialect this session's run being assembled read in `middlewares` (the reply translation's too)."""
        return self._run_dialects[session_id]

    async def tools(self, user_id, agent_id, session_id, *_args):
        # Absent only if this factory is called without the other; then read again.
        # An entry left by a run whose setup failed before this step is
        # overwritten by the session's next run, so it is never used.
        dialect = self._run_dialects.pop(session_id, None)
        return await self.tools_factory.build(user_id, session_id, dialect)
