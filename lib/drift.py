"""Detect scope and goal drift across consecutive daily briefs."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from lib.contracts import ActionItem, AgentBrief, AgentRole, RiskSeverity

_WHITESPACE = re.compile(r"\s+")
_BLOCKING_SEVERITIES = {RiskSeverity.MEDIUM, RiskSeverity.HIGH, RiskSeverity.CRITICAL}


class BriefSnapshot(BaseModel):
    """Compact view of one council run used for drift comparison."""

    model_config = ConfigDict(extra="ignore")

    run_id: str
    generated_at: datetime
    priorities_by_role: dict[str, list[str]]
    risk_titles: list[str]
    unresolved_actions: list[str]


class DriftSignal(BaseModel):
    """One detected change or a blocker that is still open."""

    model_config = ConfigDict(extra="ignore")

    kind: Literal["recurring_blocker", "priority_shift", "unresolved_action"]
    severity: RiskSeverity
    role: AgentRole | None = None
    description: str
    evidence: list[str] = Field(default_factory=list)


def normalize_label(value: str) -> str:
    return _WHITESPACE.sub(" ", value.strip().casefold())


def jaccard(left: set[str], right: set[str]) -> float:
    """Similarity of two sets. Two empty sets are treated as identical."""

    if not left and not right:
        return 1.0
    union = left | right
    if not union:
        return 1.0
    return len(left & right) / len(union)


def action_label(item: ActionItem) -> str:
    return f"{item.owner_role.value}: {item.title.strip()}"


def snapshot_from_briefs(
    run_id: str,
    generated_at: datetime,
    briefs: Sequence[AgentBrief],
    unresolved: Sequence[ActionItem],
) -> BriefSnapshot:
    priorities: dict[str, list[str]] = {role.value: [] for role in AgentRole}
    risks: list[str] = []
    seen_risks: set[str] = set()
    for brief in briefs:
        priorities[brief.role.value] = [item.strip() for item in brief.priorities if item.strip()]
        for risk in brief.risks:
            if risk.severity not in _BLOCKING_SEVERITIES:
                continue
            key = normalize_label(risk.title)
            if key in seen_risks:
                continue
            seen_risks.add(key)
            risks.append(risk.title.strip())
    actions: list[str] = []
    seen_actions: set[str] = set()
    for item in unresolved:
        label = action_label(item)
        key = normalize_label(label)
        if key in seen_actions:
            continue
        seen_actions.add(key)
        actions.append(label)
    return BriefSnapshot(
        run_id=run_id,
        generated_at=generated_at,
        priorities_by_role=priorities,
        risk_titles=risks,
        unresolved_actions=actions,
    )


def detect_drift(
    history: Sequence[BriefSnapshot],
    current: BriefSnapshot,
    *,
    window: int = 3,
    similarity_threshold: float = 0.5,
) -> list[DriftSignal]:
    """Compare the current brief with recent history.

    Recurring blockers are medium-or-higher risks that appear again.
    Priority shift fires when a role's priority set falls below the Jaccard threshold
    versus the most recent prior run. Unresolved actions are items still open from
    that same prior run.
    """

    if window < 1:
        raise ValueError("window must be >= 1")
    if not 0.0 <= similarity_threshold <= 1.0:
        raise ValueError("similarity_threshold must be between 0 and 1")
    prior = list(history)[-window:]
    if not prior:
        return []

    signals: list[DriftSignal] = []
    latest = prior[-1]
    historical_risks: dict[str, list[str]] = {}
    for snapshot in prior:
        for title in snapshot.risk_titles:
            historical_risks.setdefault(normalize_label(title), []).append(snapshot.run_id)

    for title in current.risk_titles:
        key = normalize_label(title)
        previous_runs = historical_risks.get(key, [])
        if not previous_runs:
            continue
        appearances = len(previous_runs) + 1
        signals.append(
            DriftSignal(
                kind="recurring_blocker",
                severity=RiskSeverity.HIGH if appearances >= 3 else RiskSeverity.MEDIUM,
                description=f"Blocker still open across {appearances} briefs: {title}",
                evidence=[title, *previous_runs, current.run_id],
            )
        )

    for role in AgentRole:
        previous = {
            normalize_label(item)
            for item in latest.priorities_by_role.get(role.value, [])
            if item.strip()
        }
        incoming = {
            normalize_label(item)
            for item in current.priorities_by_role.get(role.value, [])
            if item.strip()
        }
        score = jaccard(previous, incoming)
        if score >= similarity_threshold:
            continue
        signals.append(
            DriftSignal(
                kind="priority_shift",
                severity=RiskSeverity.MEDIUM,
                role=role,
                description=(
                    f"{role.value} priorities shifted "
                    f"(similarity {score:.2f}, threshold {similarity_threshold:.2f})"
                ),
                evidence=[
                    "previous: " + ", ".join(sorted(previous)),
                    "current: " + ", ".join(sorted(incoming)),
                ],
            )
        )

    previous_actions = {normalize_label(item) for item in latest.unresolved_actions}
    for label in current.unresolved_actions:
        if normalize_label(label) not in previous_actions:
            continue
        signals.append(
            DriftSignal(
                kind="unresolved_action",
                severity=RiskSeverity.MEDIUM,
                description=f"Action still unresolved: {label}",
                evidence=[label, latest.run_id, current.run_id],
            )
        )
    return signals
