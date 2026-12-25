"""Application settings, loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-only-secret-change-me"


class Settings(BaseSettings):
    """Typed settings. Each field maps to an env var with the GBA_ prefix (GBA_DEBUG, ...)."""

    model_config = SettingsConfigDict(
        env_prefix="GBA_",
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,  # "GBA_SECRET_KEY=" means not set, never an empty key
        extra="ignore",
    )

    app_name: str = "GlucoBalanceApp"
    environment: Literal["development", "test", "production"] = "development"
    debug: bool = False
    database_url: str = "postgresql+psycopg://glucobalance:change-me@localhost:5432/glucobalance"
    # Signs the login cookie. Set a long random value in production (GBA_SECRET_KEY).
    secret_key: str = DEV_SECRET_KEY
    # Reminders. The scheduler runs inside the web process; leave it on unless you run the
    # app in several processes (then enable it in exactly one). Unset means "on, except in
    # tests".
    scheduler_enabled: bool | None = None
    reminder_poll_seconds: int = Field(default=60, ge=5)
    # Web Push. Make a key pair with ``uv run python -m glucobalance.push``. Without a private
    # key reminders still appear in the app, but nothing is sent to phones.
    vapid_private_key: str | None = None
    vapid_public_key: str | None = None
    vapid_contact: str = "mailto:admin@example.com"
    # CGM import. The key encrypts the LibreLinkUp follower password in the database; make one
    # with ``uv run python -m glucobalance.cgm.crypto``. The job checks this often which CGM
    # connections are due (each has its own 1 to 5 minute interval).
    cgm_secret_key: str | None = None
    cgm_tick_seconds: int = Field(default=60, ge=15)

    # The assistant. "none" turns it off; "ollama" talks to a local Ollama server; "claude" uses
    # the Claude API and needs GBA_ANTHROPIC_API_KEY.
    llm_provider: Literal["none", "ollama", "claude"] = "none"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-haiku-5-5"

    # The glucose forecast (Stage 10). A model file made by ``python -m glucobalance.forecast``;
    # without one the "likely low soon" warning uses the linear trend baseline. The file is a
    # pickle, so only point this at a model you trained yourself.
    forecast_model_path: str | None = None

    # Public demo (Stage 11). On: the login page offers two one-click demo accounts with
    # synthetic data, those accounts are rebuilt at every start and cannot be deleted.
    demo_mode: bool = False
    # Behind a reverse proxy (Render, Fly, nginx) the caller's address is in X-Forwarded-For.
    # Turn this on only there; otherwise the header can be forged to dodge the rate limits.
    trust_proxy: bool = False
    # How many proxies in a row add to X-Forwarded-For (a CDN in front of the host makes 2).
    proxy_hops: int = Field(default=1, ge=1)

    @property
    def run_scheduler(self) -> bool:
        if self.scheduler_enabled is None:
            return self.environment != "test"
        return self.scheduler_enabled

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_private_key and self.vapid_public_key)

    @model_validator(mode="after")
    def _require_real_secret_in_production(self) -> "Settings":
        if self.environment == "production" and self.secret_key == DEV_SECRET_KEY:
            raise ValueError("GBA_SECRET_KEY must be set to a private value in production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the settings, built once and reused."""
    return Settings()
