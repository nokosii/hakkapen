"""Agent Service configuration; read from the environment only, never an implicit .env."""
from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HAKKAGPT_SERVICE_", extra="ignore")

    # The V2 database, `postgresql+asyncpg://...`; the Coordinator uses the same
    # database through psycopg (coordinator_database_url).
    database_url: str
    redis_url: str
    # Shared with the gateway (and later the voice worker); empty fails closed.
    internal_service_token: SecretStr = Field(default=SecretStr(""),
                                              validation_alias="HAKKAGPT_INTERNAL_SERVICE_TOKEN")
    # Per-agent working directories of the native runtime. The assistant gets
    # none of the native file or shell tools (tool_surface.py).
    workspace_dir: str = "/var/lib/hakkagpt-v2/workspaces"
    openrouter_api_key: SecretStr = SecretStr("")
    openrouter_model: str = "google/gemini-3.7-flash"
    openrouter_base_url: str = OPENROUTER_BASE_URL
    # Production V1 runs the dialogue model at low reasoning effort.
    openrouter_reasoning_effort: str | None = "low"
    # Long-conversation compression (V1: 200k tokens, keep the 2 latest
    # messages). The summary is written by the dialogue model, which is the
    # production compression model (google/gemini-3.7-flash).
    compression_trigger_tokens: int = Field(default=200_000, ge=1)
    compression_keep_recent: int = Field(default=2, ge=1)
    # Hakka translation (gohakka Pro), shared names with V1 and Morari.
    gohakka_pro_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_SERVICE_GOHAKKA_PRO_API_KEY", "GOHAKKA_PRO_API_KEY"))
    hakka_translate_url: str = "https://api.gohakka.org/v3/pro/text/translations"
    hakka_translate_timeout_seconds: float = Field(default=80, gt=0)
    # One unit of a Hakka voice reply (#13): past this its unit is spoken in Mandarin.
    hakka_reply_translate_timeout_seconds: float = Field(default=10, gt=0)
    # search_web ranks SerpApi, Serpent, Tavily and SerpsBot by recent speed;
    # a provider without a key is skipped (Morari's search, ADR-0018).
    serpapi_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_SERVICE_SERPAPI_API_KEY", "SERPAPI_API_KEY"))
    serpent_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_SERVICE_SERPENT_API_KEY", "SERPENT_API_KEY"))
    tavily_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_SERVICE_TAVILY_API_KEY", "TAVILY_API_KEY"))
    serpsbot_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_SERVICE_SERPSBOT_API_KEY", "SEARCH_API_KEY", "SERPSBOT_API_KEY"))
    serpsbot_api_url: str = Field(default="https://api.serpsbot.com/v6/google/organic-search",
                                  validation_alias=AliasChoices("HAKKAGPT_SERVICE_SERPSBOT_API_URL",
                                                                "SEARCH_API_URL"))
    search_timeout_seconds: float = Field(default=15, gt=0)
    search_cooldown_seconds: float = Field(default=300, gt=0)
    # The RAGFlow knowledge base over MCP; optional (ADR-0002): unset or
    # unreachable means the assistant answers without it.
    ragflow_api_key: SecretStr = Field(default=SecretStr(""), validation_alias=AliasChoices(
        "HAKKAGPT_SERVICE_RAGFLOW_API_KEY", "RAGFLOW_API_KEY"))
    ragflow_mcp_url: str = Field(default="", validation_alias=AliasChoices(
        "HAKKAGPT_SERVICE_RAGFLOW_MCP_URL", "RAGFLOW_MCP_URL"))
    ragflow_connect_timeout_seconds: float = Field(default=5, gt=0)
    ragflow_call_timeout_seconds: float = Field(default=30, gt=0)
    # After a failed listing, the knowledge base is skipped this long.
    ragflow_retry_seconds: float = Field(default=60, gt=0)
    # Optional read-only index built from the user's five preferred original sources.
    priority_kb_path: str = ""
    pending_input_limit: int = Field(default=5, ge=1)
    # Utterances per session waiting for their text or queued; voice's own budget.
    voice_pending_limit: int = Field(default=5, ge=1)
    # Threads that run synchronous database work off the event loop; the
    # Coordinator's connection pool is sized from this.
    database_threads: int = Field(default=8, ge=1)

    @property
    def coordinator_database_url(self) -> str:
        return make_url(self.database_url).set(drivername="postgresql+psycopg").render_as_string(
            hide_password=False)
