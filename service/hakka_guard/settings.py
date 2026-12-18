"""Guard configuration; read from the environment only, never an implicit .env."""
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .client_ip import ip_list


class GuardSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HAKKAGPT_GUARD_", extra="ignore")

    # The SQLite file (account, devices, passkeys, failure counts). Its directory is created mode 700.
    database: Path = Path("/var/lib/hakkagpt-v2/guard/guard.db")
    # The one HTTPS address passkeys work on (its host name is the WebAuthn RP ID). Opened on any other
    # address, the login offers TOTP only.
    origin: str = "https://localhost:25400"
    rp_name: str = "hakkaGPT V2 test site"
    # Socket addresses allowed to connect at all, and those whose X-Forwarded-For / -Proto are believed
    # (the front nginx). Unset: loopback only, so a misconfigured guard is reachable from nowhere.
    allowed_peers: str = "127.0.0.1, ::1"
    trusted_proxies: str = ""
    # The test front end's "a login ended" hook (its V2 users are revoked there) and its shared token.
    testui_hook_url: str = ""
    testui_hook_token: SecretStr = SecretStr("")
    cookie_name: str = "hakka_guard"
    max_failures: int = Field(default=5, ge=1)
    lock_seconds: int = Field(default=15 * 60, ge=1)
    second_step_seconds: int = Field(default=5 * 60, ge=10)
    session_absolute_seconds: int = Field(default=30 * 24 * 3600, ge=60)
    session_idle_seconds: int = Field(default=7 * 24 * 3600, ge=60)
    enroll_code_seconds: int = Field(default=10 * 60, ge=60)

    @field_validator("allowed_peers", "trusted_proxies")
    @classmethod
    def _ip_list(cls, value: str) -> str:
        ip_list(value)  # a malformed entry stops the start
        return value

    @field_validator("origin")
    @classmethod
    def _origin(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.hostname or parts.path not in ("", "/") or parts.query:
            raise ValueError("origin must be an https://host[:port] address")
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def rp_id(self) -> str:
        return urlsplit(self.origin).hostname or ""
