"""CEO Strategy seat: synthesis, tradeoffs, and the weekly focus."""

from __future__ import annotations

from typing import Any

from agents.base import SHARED_RULES, CouncilAgent, CouncilContext, build_agent
from app.settings import Settings
from lib.contracts import (
    ActionItem,
    ActionPriority,
    AgentBrief,
    AgentRole,
    ConfidenceLevel,
)
from lib.cost_tracking import CostTracker
from lib.handoffs import HandoffStatus

ROLE = AgentRole.CEO_STRATEGY
NAME = "CEO Strategy"
DESCRIPTION = "Synthesizes the council, resolves conflicting recommendations, and sets weekly focus."
REQUIRED_SOURCES: tuple[str, ...] = ()
INSTRUCTIONS = [
    "Read every peer brief and open handoff before choosing the weekly focus.",
    "When finance and growth disagree on spend, protect runway and keep one cheap experiment.",
    "Acknowledge handoffs you are resolving by id.",
    "Do not introduce metrics the other briefs did not already cite from tools.",
    *SHARED_RULES,
]


def _blob(brief: AgentBrief) -> str:
    parts = [brief.summary, *brief.priorities]
    parts.extend(f"{risk.title} {risk.description}" for risk in brief.risks)
    return " ".join(parts).casefold()


def _by_role(briefs: list[AgentBrief]) -> dict[AgentRole, AgentBrief]:
    return {brief.role: brief for brief in briefs}


def draft_brief(context: CouncilContext) -> AgentBrief:
    peers = _by_role(context.peer_briefs)
    cfo = peers.get(AgentRole.CFO)
    cmo = peers.get(AgentRole.CMO)
    coo = peers.get(AgentRole.COO)
    cpo = peers.get(AgentRole.CPO)
    conflict = False
    if cfo is not None and cmo is not None:
        finance = _blob(cfo)
        growth = _blob(cmo)
        conflict = any(token in finance for token in ("runway", "burn", "spend")) and any(
            token in growth for token in ("paid", "acquisition", "cac")
        )
    focus: list[str] = []
    if conflict:
        summary = (
            "Weekly focus: protect runway, unblock the oldest operational bottleneck, "
            "and run one low-cost messaging test. Growth and finance disagree on paid "
            "acquisition; hold net-new paid spend until runway is back above twelve months."
        )
        focus = [
            "Protect runway before new paid acquisition",
            "Unblock the oldest operational item",
            "Run one low-cost messaging experiment",
        ]
    else:
        summary = (
            "Weekly focus follows the functional briefs. No spend conflict was detected "
            "between finance and growth."
        )
        for brief in (cfo, coo, cmo, cpo):
            if brief and brief.priorities:
                focus.append(brief.priorities[0])
        if not focus:
            focus = ["Wait for functional briefs before setting a weekly priority"]
    acks: list[str] = []
    for message in context.inbox:
        if message.status not in {HandoffStatus.PENDING, HandoffStatus.ACKNOWLEDGED}:
            continue
        subject = message.subject.casefold()
        if message.target_role is ROLE and any(
            token in subject for token in ("runway", "burn", "cash", "spend")
        ):
            acks.append(message.id)
    gap_sources = sorted({gap.source for gap in context.gaps})
    data_gaps = []
    confidence = ConfidenceLevel.MEDIUM
    if gap_sources:
        data_gaps.append("Upstream data gaps: " + ", ".join(gap_sources))
        confidence = ConfidenceLevel.LOW
    return AgentBrief(
        role=ROLE,
        summary=summary,
        priorities=focus,
        action_items=[
            ActionItem(
                title="Publish the weekly focus to the council",
                owner_role=ROLE,
                priority=ActionPriority.HIGH,
                due_hint="today",
                rationale="The other seats need one decision when their recommendations conflict.",
            )
        ],
        confidence=confidence,
        data_gaps=data_gaps,
        acknowledged_handoff_ids=acks,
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
