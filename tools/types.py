"""Shared tool result types. Payloads stay generic so any company can plug in."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lib.gaps import is_source_stale

SOURCE_CALENDAR = "calendar"
SOURCE_NOTION = "notion"
SOURCE_METRICS = "metrics"
SOURCE_SLACK = "slack"


class ToolResult(BaseModel):
    """Outcome of one read. `ok` is false when the source is not configured or the call failed."""

    model_config = ConfigDict(extra="ignore")

    source: str
    ok: bool
    fetched_at: datetime | None = None
    stale_after_hours: float = 36.0
    payload: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None

    def is_stale(self, now: datetime) -> bool:
        return is_source_stale(self.fetched_at, self.stale_after_hours, now, ok=self.ok)


class PublishResult(BaseModel):
    """Result of attempting to deliver a brief to a channel."""

    model_config = ConfigDict(extra="ignore")

    channel: str
    delivered: bool
    dry_run: bool
    preview: str
    detail: str | None = None


class ToolBundle:
    """Holds the four council tools. Defined as a plain class to avoid an import cycle."""

    def __init__(
        self,
        *,
        calendar: Any,
        notion: Any,
        slack: Any,
        metrics: Any,
    ) -> None:
        self.calendar = calendar
        self.notion = notion
        self.slack = slack
        self.metrics = metrics
