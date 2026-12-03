"""CPO seat: roadmap, feedback themes, shipping, activation, and retention."""

from __future__ import annotations

from typing import Any

from agents.base import SHARED_RULES, CouncilAgent, CouncilContext, build_agent
from agents.drafting import fmt_number, fresh_result, metric_value, snapshots
from app.settings import Settings
from lib.contracts import (
    ActionItem,
    ActionPriority,
    AgentBrief,
    AgentRole,
    ConfidenceLevel,
)
from lib.cost_tracking import CostTracker
from tools.types import SOURCE_METRICS, SOURCE_NOTION

ROLE = AgentRole.CPO
NAME = "CPO"
DESCRIPTION = "Owns the product roadmap, user feedback themes, shipping velocity, and retention."
REQUIRED_SOURCES: tuple[str, ...] = (SOURCE_NOTION, SOURCE_METRICS)
PRODUCT_METRICS = ("activation_rate", "d30_retention")
INSTRUCTIONS = [
    "Use feedback themes from the docs source and product metrics from the metrics source.",
    "Do not claim a ship date that the backlog does not state.",
    "Tie the top theme to one product action.",
    *SHARED_RULES,
]


def draft_brief(context: CouncilContext) -> AgentBrief:
    notion = fresh_result(context, SOURCE_NOTION)
    metrics = fresh_result(context, SOURCE_METRICS)
    themes: list[str] = []
    backlog: list[dict[str, Any]] = []
    if notion is not None:
        raw_themes = notion.payload.get("feedback_themes") or []
        if isinstance(raw_themes, list):
            themes = [str(theme) for theme in raw_themes if str(theme).strip()]
        raw_backlog = notion.payload.get("backlog") or []
        if isinstance(raw_backlog, list):
            backlog = [item for item in raw_backlog if isinstance(item, dict)]
    in_progress = sum(1 for item in backlog if str(item.get("status")) == "in_progress")
    activation = metric_value(metrics, "activation_rate")
    retention = metric_value(metrics, "d30_retention")
    if notion is None and metrics is None:
        summary = "Product sources are unavailable, so no roadmap or retention figure is reported."
        priorities = ["Restore product docs and product metrics"]
        actions: list[ActionItem] = []
        taken = []
        confidence = ConfidenceLevel.LOW
    else:
        taken = (
            snapshots(metrics, PRODUCT_METRICS, as_of=context.as_of) if metrics is not None else []
        )
        lead = themes[0] if themes else None
        parts = ["Product brief."]
        if lead:
            parts.append(f"Leading feedback theme: {lead}.")
        noun = "item" if in_progress == 1 else "items"
        verb = "is" if in_progress == 1 else "are"
        parts.append(f"{in_progress} backlog {noun} {verb} in progress.")
        if activation is not None:
            parts.append(f"Activation rate is {fmt_number(activation)}.")
        if retention is not None:
            parts.append(f"D30 retention is {fmt_number(retention)}.")
        summary = " ".join(parts)
        if lead:
            priorities = [f"Address the leading feedback theme: {lead}", "Protect shipping velocity"]
            actions = [
                ActionItem(
                    title=f"Scope a fix for {lead}",
                    owner_role=ROLE,
                    priority=ActionPriority.HIGH,
                    due_hint="this week",
                    rationale="It is the first theme in the feedback list.",
                )
            ]
        else:
            priorities = ["Protect shipping velocity"]
            actions = []
        confidence = ConfidenceLevel.MEDIUM if notion is not None else ConfidenceLevel.LOW
    return AgentBrief(
        role=ROLE,
        summary=summary,
        priorities=priorities,
        action_items=actions,
        metrics=taken,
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
