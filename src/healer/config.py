"""Application configuration.

Settings are loaded from environment variables (prefix ``HEALER_``) and an
optional ``.env`` file. Keeping all configuration here means the rest of the
codebase never reads ``os.environ`` directly, which makes the system easy to
test and to reconfigure for different deployments (e.g. swap SQLite for
Postgres by changing a single URL).
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Strongly-typed, validated application settings."""

    model_config = SettingsConfigDict(
        env_prefix="HEALER_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- Core / state store ----
    db_url: str = Field(
        default="sqlite+aiosqlite:///./healer.db",
        description="Async SQLAlchemy URL for the event-sourced state store.",
    )

    # ---- Event bus ----
    event_bus_maxsize: int = Field(
        default=1000,
        ge=1,
        description="Bounded queue capacity per subscriber (backpressure).",
    )

    # ---- Healing policy ----
    max_heal_attempts: int = Field(
        default=3,
        ge=1,
        description="Circuit-breaker cap on heal attempts per run.",
    )

    # ---- LLM provider (bring your own model) ----
    llm_provider: str = Field(default="ollama")
    llm_model: str = Field(default="llama3.1")
    llm_api_key: str | None = Field(default=None)
    llm_base_url: str | None = Field(default=None)

    # ---- Observability ----
    otel_exporter: str = Field(default="console")
    otel_endpoint: str | None = Field(default=None)

    # ---- Notifications (Slack / Teams / generic incoming webhook) ----
    notify_webhook: str | None = Field(
        default=None,
        description="Incoming webhook URL for heal alerts (Slack/Teams/generic).",
    )
    notify_min_level: str = Field(
        default="warning",
        description="Minimum level to send: info | warning | critical.",
    )

    # ---- Predictive healing ----
    predictive_healing: bool = Field(
        default=True,
        description="Act on degradation signals (rising latency/errors) pre-emptively.",
    )


@lru_cache
def get_settings() -> Settings:
    """Return a cached :class:`Settings` instance.

    Cached so the whole process shares one configuration object. Tests can call
    ``get_settings.cache_clear()`` to force a reload.
    """

    return Settings()
