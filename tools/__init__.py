"""Pluggable readers and the Slack publisher used by the council."""

from tools.calendar_tool import CalendarTool
from tools.metrics_tool import MetricsTool
from tools.notion_tool import NotionTool
from tools.slack_tool import SlackTool
from tools.types import (
    SOURCE_CALENDAR,
    SOURCE_METRICS,
    SOURCE_NOTION,
    SOURCE_SLACK,
    PublishResult,
    ToolBundle,
    ToolResult,
)

__all__ = [
    "SOURCE_CALENDAR",
    "SOURCE_METRICS",
    "SOURCE_NOTION",
    "SOURCE_SLACK",
    "CalendarTool",
    "MetricsTool",
    "NotionTool",
    "PublishResult",
    "SlackTool",
    "ToolBundle",
    "ToolResult",
]


def tool_callables(bundle: ToolBundle) -> list:
    """Plain functions an Agno agent can call. They return JSON tool results."""

    def read_calendar() -> str:
        """Read upcoming calendar events. Returns JSON."""

        return bundle.calendar.read_schedule().model_dump_json()

    def read_notion() -> str:
        """Read backlog items, docs, and feedback themes. Returns JSON."""

        return bundle.notion.read_workspace().model_dump_json()

    def read_metrics() -> str:
        """Read warehouse or SaaS metrics. Returns JSON, including an error when unconfigured."""

        return bundle.metrics.read_metrics().model_dump_json()

    return [read_calendar, read_notion, read_metrics]
