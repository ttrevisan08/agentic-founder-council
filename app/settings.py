"""Environment-backed configuration. Secrets stay in the environment, never in code."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDERS = {"your-key-here", "..."}


def _unset(value: object) -> object:
    if not isinstance(value, str):
        return value
    stripped = value.strip()
    if not stripped or stripped in _PLACEHOLDERS:
        return None
    return stripped


class Settings(BaseSettings):
    """Council configuration.

    The five integration variables match `.env.example`. Everything else has a
    safe default so a dry-run works with an empty environment.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    slack_bot_token: str | None = None
    notion_api_key: str | None = None
    database_url: str | None = None

    model_provider: Literal["openai", "anthropic"] = "openai"
    model_id: str = "gpt-4o-mini"
    slack_channel: str = "#founder-council"
    daily_budget_usd: float = Field(default=5.0, ge=0)
    state_dir: str = ".state"

    @field_validator(
        "openai_api_key",
        "anthropic_api_key",
        "slack_bot_token",
        "notion_api_key",
        "database_url",
        mode="before",
    )
    @classmethod
    def blank_placeholders_are_unset(cls, value: object) -> object:
        return _unset(value)

    @property
    def has_model_credentials(self) -> bool:
        if self.model_provider == "anthropic":
            return bool(self.anthropic_api_key)
        return bool(self.openai_api_key)

    @property
    def state_path(self) -> Path:
        return Path(self.state_dir) / "daily_briefs.json"

    @property
    def handoff_path(self) -> Path:
        return Path(self.state_dir) / "handoffs.json"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
