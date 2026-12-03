"""CFO seat: runway, burn, unit economics, and revenue."""

from __future__ import annotations

from typing import Any

from agents.base import SHARED_RULES, CouncilAgent, CouncilContext, build_agent
from agents.drafting import company_name, fmt_number, fresh_result, metric_value, snapshots
from app.settings import Settings
from lib.contracts import (
    ActionItem,
    ActionPriority,
    AgentBrief,
    AgentRole,
    ConfidenceLevel,
    HandoffPriority,
    HandoffRequest,
    RiskFlag,
    RiskSeverity,
)
from lib.cost_tracking import CostTracker
from tools.types import SOURCE_METRICS

ROLE = AgentRole.CFO
NAME = "CFO"
DESCRIPTION = "Owns financial health, runway, burn, unit economics, and revenue tracking."
REQUIRED_SOURCES: tuple[str, ...] = (SOURCE_METRICS,)
FINANCE_METRICS = (
    "cash_balance",
    "monthly_burn",
    "runway_months",
    "mrr",
    "net_revenue_retention",
)
INSTRUCTIONS = [
    "Report cash, burn, runway, revenue, and retention only from the metrics source.",
    "When runway is under twelve months, flag it and hand the spend review to the COO and CEO Strategy.",
    "Do not recommend a growth spend increase that the runway figures cannot support.",
    *SHARED_RULES,
]


def draft_brief(context: CouncilContext) -> AgentBrief:
    metrics = fresh_result(context, SOURCE_METRICS)
    label = company_name(metrics)
    runway = metric_value(metrics, "runway_months")
    burn = metric_value(metrics, "monthly_burn")
    mrr = metric_value(metrics, "mrr")
    risks: list[RiskFlag] = []
    handoffs: list[HandoffRequest] = []
    actions: list[ActionItem] = []
    if metrics is None:
        summary = (
            f"Finance metrics for {label} are unavailable, so no runway or burn figure is reported."
        )
        priorities = ["Restore the finance metrics source before the next brief"]
        confidence = ConfidenceLevel.LOW
        taken = []
    else:
        taken = snapshots(metrics, FINANCE_METRICS, as_of=context.as_of)
        parts = [f"Finance brief for {label}."]
        if runway is not None:
            parts.append(f"Runway is {fmt_number(runway)} months.")
        if burn is not None:
            parts.append(f"Monthly burn is {fmt_number(burn)}.")
        if mrr is not None:
            parts.append(f"MRR is {fmt_number(mrr)}.")
        summary = " ".join(parts)
        if runway is not None and runway < 12:
            priorities = ["Protect runway", "Review discretionary operating spend"]
            risks.append(
                RiskFlag(
                    title="Runway inside twelve months",
                    severity=RiskSeverity.HIGH,
                    description=(
                        f"Runway is {fmt_number(runway)} months at the current burn. "
                        "The twelve-month guardrail is breached."
                    ),
                    suggested_mitigation=(
                        "Pause net-new discretionary spend and reforecast cash weekly."
                    ),
                )
            )
            actions.append(
                ActionItem(
                    title="Reforecast cash weekly",
                    owner_role=ROLE,
                    priority=ActionPriority.HIGH,
                    due_hint="this week",
                    rationale="Runway is inside the twelve-month guardrail.",
                )
            )
            handoff_body = (
                "Operating spend needs a review. Runway is below the twelve-month guardrail."
            )
            handoffs.append(
                HandoffRequest(
                    target_role=AgentRole.COO,
                    priority=HandoffPriority.HIGH,
                    subject="Cash runway below 12 months",
                    body=handoff_body,
                )
            )
            handoffs.append(
                HandoffRequest(
                    target_role=AgentRole.CEO_STRATEGY,
                    priority=HandoffPriority.HIGH,
                    subject="Cash runway below 12 months",
                    body=(
                        "Finance requests a strategic decision on growth spend versus runway."
                    ),
                )
            )
            confidence = ConfidenceLevel.HIGH
        else:
            priorities = ["Sustain efficient growth", "Keep monthly burn inside plan"]
            actions.append(
                ActionItem(
                    title="Confirm burn stays inside the operating plan",
                    owner_role=ROLE,
                    priority=ActionPriority.MEDIUM,
                    due_hint="this week",
                    rationale="Runway is outside the breach guardrail.",
                )
            )
            confidence = ConfidenceLevel.HIGH if taken else ConfidenceLevel.MEDIUM
    return AgentBrief(
        role=ROLE,
        summary=summary,
        priorities=priorities,
        action_items=actions,
        risks=risks,
        metrics=taken,
        confidence=confidence,
        handoff_requests=handoffs,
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
