"""Automatic session titles, by V1's rules, written into the AgentScope session name.

V1 rules (ADR-0012): after a session's first successful reply, a title is
generated from the session's first user message only; it is written only
while the session has none (the first writer wins) and is never changed
afterwards. A failed generation leaves the session untitled, so the next
successful reply tries again. The prompt and the length rules are V1's
(`hakkagpt/titles/core.py`).

The title lives in the native session name (`payload.config.name`); an
untitled session has an empty name. The write takes the native session lock,
so it can never interleave with a run's own read-modify-write of the session.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Protocol

from agentscope.app.message_bus import MessageBusKeys
from agentscope.credential import OpenAICredential
from agentscope.message import TextBlock, UserMsg
from agentscope.model import OpenAIChatModel
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from hakka_common.logs import detached_task

from .models import Request
from .storage import nul_safe_json, without_nul

logger = logging.getLogger(__name__)

UNTITLED = ""
TITLE_TIMEOUT_SECONDS = 30
# The native session lock is held only for one UPDATE.
TITLE_LOCK_TTL_SECONDS = 60


def build_title_prompt(first_user_text: str) -> str:
    return f"""Generate one short conversation title from the first user message below.

Rules:
- Use the main language and script of the user message: Traditional Chinese, English,
  Japanese, or another clearly identifiable language.
- For mixed-language input, use the language carrying the main intent.
- Hakka written in Han characters may keep Hakka wording; when uncertain, use
  Traditional Chinese.
- Do not infer unsupported facts, names, intent, or context that is not in the message.
- Do not add a language prefix such as 'zh-TW:' or 'English:'.
- An English title has at most six words.
- Any other title, including Chinese, Hakka, emoji, or mixed-language titles, has at
  most 16 Unicode code points.
- Return only the title, with no explanation, markdown heading, or list marker.

<first_user_message>
{first_user_text}
</first_user_message>"""


_WRAPPERS = (("\"", "\""), ("'", "'"), ("“", "”"), ("‘", "’"),
             ("「", "」"), ("『", "』"), ("`", "`"), ("**", "**"),
             ("__", "__"))
_TRAILING_PUNCTUATION = "。．.!！?？:：;；"
_ENGLISH_TITLE = re.compile(r"^[A-Za-z0-9'’_\-\s]+$")


def _remove_one_wrapper(value: str) -> str:
    for opening, closing in _WRAPPERS:
        if value.startswith(opening) and value.endswith(closing) and len(value) >= len(opening) + len(closing):
            return value[len(opening):-len(closing)].strip()
    return value


def normalize_title(raw_title) -> str | None:
    """V1's title rules: strip wrappers and trailing punctuation; refuse empty or too long."""
    if not isinstance(raw_title, str):
        return None
    value = raw_title.strip()
    while True:
        previous = value
        value = _remove_one_wrapper(value).rstrip(_TRAILING_PUNCTUATION).strip()
        if value == previous:
            break
    if not value:
        return None
    if _ENGLISH_TITLE.fullmatch(value):
        return value if len(value.split()) <= 6 else None
    return value if len(value) <= 16 else None


class TitleModel(Protocol):
    async def generate(self, prompt: str) -> str: ...


class OpenRouterTitleModel:
    """One non-streaming call to the Service's OpenRouter model."""

    def __init__(self, settings):
        self.model = OpenAIChatModel(
            credential=OpenAICredential(api_key=settings.openrouter_api_key.get_secret_value(),
                                        base_url=settings.openrouter_base_url),
            model=settings.openrouter_model, stream=False, max_retries=1)

    async def generate(self, prompt: str) -> str:
        response = await self.model([UserMsg(name="user", content=prompt)])
        return "".join(block.text for block in response.content if isinstance(block, TextBlock))


class SessionTitles:
    """Titles each session once, after a completed reply, in the background."""

    def __init__(self, engine, run_db, message_bus, model: TitleModel, *, completed):
        """``completed(request_id)`` runs on a database thread: whether that request completed."""
        self.engine, self.run_db, self.message_bus, self.model = engine, run_db, message_bus, model
        self.completed = completed
        self._tasks: dict[str, asyncio.Task] = {}

    def after_terminal(self, session_id: str, request_id: str) -> None:
        """Title the session if this request completed, unless a titling of it is already running."""
        if session_id in self._tasks:
            return
        task = detached_task(self._title(session_id, request_id), name=f"title:{session_id}")
        self._tasks[session_id] = task
        task.add_done_callback(lambda done: self._finished(session_id, done))

    def _finished(self, session_id, task):
        self._tasks.pop(session_id, None)
        if not task.cancelled() and (error := task.exception()) is not None:
            logger.warning("session_title_failed", exc_info=error, extra={"session_id": session_id})

    async def close(self):
        tasks = list(self._tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _title(self, session_id: str, request_id: str) -> None:
        if not await self.run_db(self.completed, request_id):
            return
        first = await self.run_db(self._untitled_first_text, session_id)
        if first is None:
            return
        try:
            async with asyncio.timeout(TITLE_TIMEOUT_SECONDS):
                raw = await self.model.generate(build_title_prompt(first))
        except Exception as error:
            # The next completed reply tries again; nothing reaches the user.
            logger.warning("session_title_generation_failed", exc_info=error, extra={"session_id": session_id})
            return
        title = normalize_title(raw)
        if title is None:
            logger.info("session_title_rejected", extra={"session_id": session_id})
            return
        async with self.message_bus.acquire_lock(MessageBusKeys.session_lock(session_id),
                                                  ttl_secs=TITLE_LOCK_TTL_SECONDS):
            await self.run_db(self._write, session_id, title)

    def _untitled_first_text(self, session_id: str) -> str | None:
        """The session's first user message while it has no title; None once titled."""
        with Session(self.engine) as db:
            # Rows stored with NULs before #44 stay readable.
            payload = nul_safe_json("payload")
            name = db.execute(text(f"SELECT {payload}->'config'->>'name' FROM sessions WHERE id=:id"),
                              {"id": session_id}).scalar()
            if name is None or name != UNTITLED:
                return None
            return db.scalar(select(Request.text).where(Request.session_id == session_id, Request.text != "")
                             .order_by(Request.accepted_seq).limit(1))

    def _write(self, session_id: str, title: str) -> None:
        # The first writer wins; a set title is never replaced.
        with self.engine.begin() as db:
            # An old row holding NULs is written back without them, as every write now is (#44).
            payload = nul_safe_json("payload")
            db.execute(text(f"""
                UPDATE sessions
                SET payload = jsonb_set({payload}::jsonb, '{{config,name}}', to_jsonb(CAST(:title AS text)))::json
                WHERE id = :id AND {payload}->'config'->>'name' = ''
            """), {"id": session_id, "title": without_nul(title)})
