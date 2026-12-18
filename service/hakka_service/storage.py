"""Native SQL storage plus the per-user model credential the assistant runs on."""
import asyncio
import json
from uuid import NAMESPACE_URL, uuid5

from agentscope.app.storage import AsyncSQLAlchemyStorage, ChatModelConfig
from agentscope.credential import OpenAICredential
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def without_nul(value):
    """``value`` with U+0000 removed from every string in it, keys included; nothing else changes.

    PostgreSQL keeps a ``json`` value's ``\\u0000`` but cannot read it as text,
    so one stored NUL (a fetched binary file in a tool output) fails every
    ``payload->>'...'`` read of that row (#44).
    """
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {without_nul(key): without_nul(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [without_nul(item) for item in value]
    return value


def stored_json(value) -> str:
    return json.dumps(without_nul(value))


def nul_safe_json(column: str) -> str:
    """SQL for a stored ``json`` column (a fixed column name, never input) that ``->>`` can read even with ``\\u0000``.

    PostgreSQL refuses to turn a ``\\u0000`` escape into text, so before #44 one
    such row failed every read of it, a whole list included. Only rows holding that escape are rewritten,
    for the read alone: the unescaped ones go (an escaped backslash before
    ``u0000`` is ordinary text and stays), and the result is parsed again.
    """
    return (rf"(CASE WHEN strpos({column}::text, '\u0000') = 0 THEN {column} "
            rf"ELSE regexp_replace({column}::text, '(?<!\\)((\\\\)*)\\u0000', '\1', 'g')::json END)")


def storage_engine(url: str) -> AsyncEngine:
    """The native store's engine: every JSON value it writes (session state, messages) loses its NULs."""
    return create_async_engine(url, pool_pre_ping=True, json_serializer=stored_json)


class ServiceStorage(AsyncSQLAlchemyStorage):
    """AgentScope storage; never creates or migrates tables (Alembic owns the schema)."""

    def __init__(self, url, *, settings, engine):
        super().__init__(url, create_tables=False, auto_migrate=False, engine=engine)
        self.settings = settings
        self._ready: set[str] = set()
        self._lock = asyncio.Lock()

    @staticmethod
    def credential_id(user_id: str) -> str:
        # Credential ids are global keys; the user id keeps them per tenant.
        return str(uuid5(NAMESPACE_URL, json.dumps(["hakkagpt-v2-model", "openrouter", user_id])))

    async def chat_model(self, user_id: str) -> ChatModelConfig:
        """The OpenRouter model config for one of the user's sessions."""
        await self._ensure_credential(user_id)
        return ChatModelConfig(type="openai_credential", credential_id=self.credential_id(user_id),
                               model=self.settings.openrouter_model, parameters=self.model_parameters())

    def model_parameters(self) -> dict:
        effort = self.settings.openrouter_reasoning_effort
        return {"reasoning_effort": effort} if effort else {}

    async def _ensure_credential(self, user_id: str) -> None:
        # Settings are fixed for the process, so each user's row is written
        # once per start; a restart picks up a rotated key.
        if user_id in self._ready:
            return
        async with self._lock:
            if user_id in self._ready:
                return
            credential = OpenAICredential(
                id=self.credential_id(user_id), name="hakkaGPT OpenRouter model",
                api_key=self.settings.openrouter_api_key.get_secret_value(),
                base_url=self.settings.openrouter_base_url)
            try:
                await self.upsert_credential(user_id, credential)
            except IntegrityError:
                # Another Service process inserted the same row first.
                await self.upsert_credential(user_id, credential)
            self._ready.add(user_id)
