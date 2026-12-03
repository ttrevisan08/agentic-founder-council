"""Shared fixtures. Tests stay offline and ignore ambient API keys."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from app.settings import Settings, get_settings

FIXED_NOW = datetime(2026, 6, 1, 15, 0, tzinfo=UTC)


@pytest.fixture
def settings(tmp_path) -> Settings:
    get_settings.cache_clear()
    return Settings(
        openai_api_key=None,
        anthropic_api_key=None,
        slack_bot_token=None,
        notion_api_key=None,
        database_url=None,
        state_dir=str(tmp_path),
        _env_file=None,
    )


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("STATE_DIR", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "")
    monkeypatch.setenv("NOTION_API_KEY", "")
    monkeypatch.setenv("DATABASE_URL", "")
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def id_factory() -> Callable[[], str]:
    counter = {"n": 0}

    def _next() -> str:
        counter["n"] += 1
        return f"id-{counter['n']}"

    return _next
