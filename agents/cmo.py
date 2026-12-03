"""CMO seat: acquisition, funnel conversion, and messaging experiments."""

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
from tools.types import SOURCE_METRICS

ROLE = AgentRole.CMO
NAME = "CMO"
DESCRIPTION = "Owns growth, funnel conversion, acquisition channels, and messaging experiments."
REQUIRED_SOURCES: tuple[str, ...] = (SOURCE_METRICS,)
GROWTH_METRICS = ("signup_to_activation", "paid_cac", "mrr")
INSTRUCTIONS = [
    "Cite funnel and acquisition metrics only when the metrics source is fresh.",
    "Prefer a messaging experiment over a paid-spend increase when activation is weak.",
    "State the channel assumption explicitly and keep it testable.",
    *SHARED_RULES,
]


def draft_brief(context: CouncilContext) -> AgentBrief:
    metrics = fresh_result(context, SOURCE_METRICS)
    activation = metric_value(metrics, "signup_to_activation")
    cac = metric_value(metrics, "paid_cac")
    if metrics is None:
        return AgentBrief(
            role=ROLE,
            summary="Growth metrics are unavailable, so no funnel or acquisition figure is reported.",
            priorities=["Restore the growth metrics source before changing spend"],
            confidence=ConfidenceLevel.LOW,
            generated_at=context.as_of,
        )
    taken = snapshots(metrics, GROWTH_METRICS, as_of=context.as_of)
    parts = ["Growth brief."]
    if activation is not None:
        parts.append(f"Signup-to-activation is {fmt_number(activation)}.")
    if cac is not None:
        parts.append(f"Paid CAC is {fmt_number(cac)}.")
    weak_activation = activation is not None and activation < 0.4
    if weak_activation:
        priorities = [
            "Test one message variant before increasing paid spend",
            "Hold net-new paid acquisition",
        ]
        actions = [
            ActionItem(
                title="Run one low-cost messaging experiment",
                owner_role=ROLE,
                priority=ActionPriority.HIGH,
                due_hint="this week",
                rationale="Activation is below 0.40, so more paid spend is not justified yet.",
            )
        ]
    else:
        priorities = ["Scale the best-performing acquisition channel within the finance guardrail"]
        actions = [
            ActionItem(
                title="Review channel mix against the finance guardrail",
                owner_role=ROLE,
                priority=ActionPriority.MEDIUM,
                due_hint="this week",
                rationale="Activation is healthy enough to consider measured spend.",
            )
        ]
    return AgentBrief(
        role=ROLE,
        summary=" ".join(parts),
        priorities=priorities,
        action_items=actions,
        metrics=taken,
        confidence=ConfidenceLevel.MEDIUM,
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
