"""Gateway configuration; read from the environment only, never an implicit .env."""
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class GatewaySettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HAKKAGPT_GATEWAY_", extra="ignore")

    # The V2 database, `postgresql+asyncpg://...`; the gateway reads only its own tables.
    database_url: str
    # The Agent Service's internal origin, never published.
    agent_service_url: str = "http://127.0.0.1:8030"
    internal_service_token: SecretStr = Field(default=SecretStr(""),
                                              validation_alias="HAKKAGPT_INTERNAL_SERVICE_TOKEN")
    # Transport deadlines toward the Agent Service. A stream has no whole-turn
    # deadline: the Service sends a keepalive at least every second.
    connect_timeout_seconds: float = Field(default=5, gt=0)
    read_timeout_seconds: float = Field(default=30, gt=0)
    # Each open stream holds one connection to the Agent Service for its whole
    # length; this caps concurrent streams plus other calls of one gateway process.
    max_service_connections: int = Field(default=512, ge=1)
    # Lifetime of a short-lived user token (default 15 minutes).
    token_ttl_seconds: int = Field(default=900, ge=60, le=86400)
    # How often open streams are re-checked for revocation; they end within
    # about this long (the requirement is 5 seconds). At most 2, well inside the
    # watch's 4-second fail-closed limit, so one slow check does not end streams.
    revocation_interval_seconds: float = Field(default=1.0, gt=0, le=2)
    # --- voice (#12) ---
    # LiveKit server API (rooms are removed through it) and the URL browsers join.
    # Voice passes are refused (503) while the key or secret is unset.
    livekit_url: str = "http://127.0.0.1:7880"
    livekit_public_url: str = "ws://127.0.0.1:7880"
    livekit_api_key: str = ""
    livekit_api_secret: SecretStr = SecretStr("")
    # A pass must be used to join within this long (Spec #7: 10 minutes).
    voice_pass_ttl_seconds: int = Field(default=600, ge=30, le=600)
    # Besides reacting to each revocation, all voice rooms are re-checked this often,
    # which also catches revocations made while no gateway ran.
    voice_reconcile_seconds: float = Field(default=30, gt=0)
    # The voice worker's health listener (LiveKit Agents, `HAKKAGPT_VOICE_HEALTH_PORT`), e.g.
    # `http://voice:8081/`. Set, `/health` is degraded while it does not answer 200; unset, not checked.
    voice_worker_health_url: str = ""
