"""Deterministic example fixtures for dry-run mode.

These figures describe a fictional company and exist only so local runs and tests
have stable inputs. They are not live operating data.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from tools.types import SOURCE_CALENDAR, SOURCE_METRICS, SOURCE_NOTION, ToolResult

EXAMPLE_COMPANY = "Acme Corp"


def metrics_payload() -> dict[str, Any]:
    return {
        "company_name": EXAMPLE_COMPANY,
        "currency": "USD",
        "metrics": [
            {"name": "cash_balance", "value": 1_800_000, "unit": "USD"},
            {"name": "monthly_burn", "value": 220_000, "unit": "USD"},
            {"name": "runway_months", "value": 8.2, "unit": "months"},
            {"name": "mrr", "value": 85_000, "unit": "USD"},
            {"name": "net_revenue_retention", "value": 1.04, "unit": "ratio"},
            {"name": "signup_to_activation", "value": 0.27, "unit": "ratio"},
            {"name": "paid_cac", "value": 420, "unit": "USD"},
            {"name": "activation_rate", "value": 0.41, "unit": "ratio"},
            {"name": "d30_retention", "value": 0.22, "unit": "ratio"},
        ],
    }


def sample_metrics(as_of: datetime) -> ToolResult:
    return ToolResult(
        source=SOURCE_METRICS,
        ok=True,
        fetched_at=as_of,
        payload=metrics_payload(),
    )


def sample_calendar(as_of: datetime) -> ToolResult:
    def slot(hours: int, title: str, minutes: int, attendees: int) -> dict[str, Any]:
        start = as_of + timedelta(hours=hours)
        end = start + timedelta(minutes=minutes)
        return {
            "title": title,
            "start": start.isoformat(),
            "end": end.isoformat(),
            "attendees_count": attendees,
        }

    events = [
        slot(2, "Weekly operating review", 45, 6),
        slot(26, "Pipeline review", 30, 4),
        slot(50, "Customer onboarding workshop", 60, 5),
    ]
    return ToolResult(
        source=SOURCE_CALENDAR,
        ok=True,
        fetched_at=as_of,
        payload={"events": events},
    )


def sample_notion(as_of: datetime) -> ToolResult:
    return ToolResult(
        source=SOURCE_NOTION,
        ok=True,
        fetched_at=as_of,
        payload={
            "company_name": EXAMPLE_COMPANY,
            "backlog": [
                {"title": "Billing portal fixes", "status": "blocked", "age_days": 18},
                {"title": "Activation checklist v2", "status": "in_progress", "age_days": 4},
                {"title": "Export reliability", "status": "ready", "age_days": 2},
            ],
            "docs": [
                {"title": "Positioning notes", "status": "current"},
                {"title": "Onboarding script", "status": "current"},
            ],
            "feedback_themes": ["onboarding confusion", "export reliability"],
        },
    )
