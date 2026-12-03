"""Structured handoff messages passed between council roles."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from lib.contracts import AgentRole, HandoffPriority, HandoffStatus

PRIORITY_RANK: dict[HandoffPriority, int] = {
    HandoffPriority.URGENT: 0,
    HandoffPriority.HIGH: 1,
    HandoffPriority.NORMAL: 2,
    HandoffPriority.LOW: 3,
}

_ALLOWED_TRANSITIONS: dict[HandoffStatus, set[HandoffStatus]] = {
    HandoffStatus.PENDING: {
        HandoffStatus.ACKNOWLEDGED,
        HandoffStatus.RESOLVED,
        HandoffStatus.DECLINED,
    },
    HandoffStatus.ACKNOWLEDGED: {HandoffStatus.RESOLVED, HandoffStatus.DECLINED},
    HandoffStatus.RESOLVED: set(),
    HandoffStatus.DECLINED: set(),
}


class HandoffMessage(BaseModel):
    """One unit of work transferred from a source role to a target role."""

    model_config = ConfigDict(extra="ignore")

    id: str = Field(default_factory=lambda: uuid4().hex)
    source_role: AgentRole
    target_role: AgentRole
    priority: HandoffPriority = HandoffPriority.NORMAL
    subject: str
    body: str = ""
    status: HandoffStatus = HandoffStatus.PENDING
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    context: dict[str, str] = Field(default_factory=dict)


def validate_handoff(message: HandoffMessage) -> list[str]:
    """Return structural problems with a handoff. An empty list means it can be stored."""

    errors: list[str] = []
    if message.source_role is message.target_role:
        errors.append("source and target roles must differ")
    if not message.subject.strip():
        errors.append("subject must be non-empty")
    if not message.body.strip():
        errors.append("body must be non-empty")
    return errors


def can_transition(current: HandoffStatus, nxt: HandoffStatus) -> bool:
    """Return whether a status change is allowed."""

    if current is nxt:
        return True
    return nxt in _ALLOWED_TRANSITIONS[current]
