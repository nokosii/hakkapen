"""Console server configuration; read from the environment only, never an implicit .env."""
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConsoleSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HAKKAGPT_CONSOLE_", extra="ignore")

    # The gateway's origin, e.g. http://127.0.0.1:8040 (an internal address; never shown to a browser).
    gateway_url: str = "http://127.0.0.1:8040"
    # An administrator API key (`hakka_gateway.cli issue --name console --admin`). It stays in this
    # process: no response, page or log ever contains it.
    admin_key: SecretStr = SecretStr("")
    # The built console (`console/build`).
    static_dir: Path
    connect_timeout_seconds: float = Field(default=5, gt=0)
    read_timeout_seconds: float = Field(default=30, gt=0)
