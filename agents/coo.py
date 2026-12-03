"""COO seat: execution, bottlenecks, cadence, and process health."""

from __future__ import annotations

from typing import Any

from agents.base import SHARED_RULES, CouncilAgent, CouncilContext, build_agent
from agents.drafting import fresh_result
from app.settings import Settings
from lib.contracts import (
    ActionItem,
    ActionPriority,
    AgentBrief,
    AgentRole,
    ConfidenceLevel,
)
from lib.cost_tracking import CostTracker
from tools.types import SOURCE_CALENDAR, SOURCE_NOTION

ROLE = AgentRole.COO
NAME = "COO"
DESCRIPTION = "Owns operations, execution bottlenecks, process health, and team cadence."
REQUIRED_SOURCES: tuple[str, ...] = (SOURCE_CALENDAR, SOURCE_NOTION)
INSTRUCTIONS = [
    "Report blocked work and the operating calendar only from Notion and calendar context.",
    "Name the oldest blocked item when the backlog provides one.",
    "Do not invent SLA figures that the tools did not return.",
    *SHARED_RULES,
]


def _count(amount: int, singular: str) -> str:
    noun = singular if amount == 1 else f"{singular}s"
    return f"{amount} {noun}"


def _items(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    raw = payload.get(key) or []
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def draft_brief(context: CouncilContext) -> AgentBrief:
    calendar = fresh_result(context, SOURCE_CALENDAR)
    notion = fresh_result(context, SOURCE_NOTION)
    events = _items(calendar.payload, "events") if calendar else []
    backlog = _items(notion.payload, "backlog") if notion else []
    blocked = [item for item in backlog if str(item.get("status")) == "blocked"]
    blocked.sort(key=lambda item: int(item.get("age_days") or 0), reverse=True)
    titles = [str(item.get("title")) for item in events if item.get("title")]
    missing = []
    if calendar is None:
        missing.append("calendar")
    if notion is None:
        missing.append("notion")
    if missing:
        summary = (
            "Operations sources are incomplete (" + ", ".join(missing) + "), "
            "so no bottleneck count is reported."
        )
        priorities = ["Restore the missing operations sources"]
        actions: list[ActionItem] = []
        confidence = ConfidenceLevel.LOW
    else:
        oldest = str(blocked[0].get("title")) if blocked else None
        summary = (
            f"{_count(len(blocked), 'blocked work item')} and "
            f"{_count(len(events), 'scheduled session')}. "
            + (
                f"Oldest blocked item: {oldest}."
                if oldest
                else "No blocked backlog items are listed."
            )
            + (" Upcoming sessions: " + ", ".join(titles) + "." if titles else "")
        )
        priorities = ["Keep the operating cadence inside the calendar"]
        actions = []
        if oldest:
            priorities.insert(0, "Clear the oldest blocked work item")
            actions.append(
                ActionItem(
                    title=f"Unblock {oldest}",
                    owner_role=ROLE,
                    priority=ActionPriority.HIGH,
                    due_hint="this week",
                    rationale="The item is the oldest blocked entry in the backlog.",
                )
            )
        confidence = ConfidenceLevel.MEDIUM
    return AgentBrief(
        role=ROLE,
        summary=summary,
        priorities=priorities,
        action_items=actions,
        confidence=confidence,
        generated_at=context.as_of,
    )


def build(
    *,
    settings: Settings,
    dry_run: bool,
    tracker: CostTracker | None = None,
    tools: list[Any] | None = None,
) -> CouncilAgent:
    return build_agent(
        name=NAME,
        role=ROLE,
        description=DESCRIPTION,
        instructions=INSTRUCTIONS,
        draft_brief=draft_brief,
        settings=settings,
        dry_run=dry_run,
        tracker=tracker,
        tools=tools,
    )
