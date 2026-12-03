"""Typed output contracts shared by every council agent."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class AgentRole(str, Enum):
    """Executive seat on the council."""

    CFO = "cfo"
    COO = "coo"
    CMO = "cmo"
    CPO = "cpo"
    CEO_STRATEGY = "ceo_strategy"


class ConfidenceLevel(str, Enum):
    """How strongly an agent stands behind its brief."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ActionPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class RiskSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class HandoffPriority(str, Enum):
    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class HandoffStatus(str, Enum):
    PENDING = "pending"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    DECLINED = "declined"


class ContractError(ValueError):
    """Raised when an agent payload does not satisfy the council contract."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors) if errors else "contract validation failed")


class ActionItem(BaseModel):
    """A concrete next step owned by one role."""

    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1)
    owner_role: AgentRole
    priority: ActionPriority = ActionPriority.MEDIUM
    due_hint: str | None = None
    rationale: str = ""


class RiskFlag(BaseModel):
    """A risk the council should see, with an optional mitigation."""

    model_config = ConfigDict(extra="ignore")

    title: str = Field(min_length=1)
    severity: RiskSeverity
    description: str = ""
    suggested_mitigation: str | None = None


class MetricSnapshot(BaseModel):
    """One observed metric. A null value is allowed only when notes explain the gap."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)
    value: float | None = None
    unit: str = ""
    as_of: datetime | None = None
    source: str = Field(min_length=1)
    notes: str | None = None


class HandoffRequest(BaseModel):
    """Ask another role to take the next action. The orchestrator assigns identity and status."""

    model_config = ConfigDict(extra="ignore")

    target_role: AgentRole
    priority: HandoffPriority = HandoffPriority.NORMAL
    subject: str = Field(min_length=1)
    body: str = ""


class AgentBrief(BaseModel):
    """Structured daily output from one council agent."""

    model_config = ConfigDict(extra="ignore")

    role: AgentRole
    summary: str = Field(min_length=1)
    priorities: list[str] = Field(default_factory=list)
    action_items: list[ActionItem] = Field(default_factory=list)
    risks: list[RiskFlag] = Field(default_factory=list)
    metrics: list[MetricSnapshot] = Field(default_factory=list)
    confidence: ConfidenceLevel = ConfidenceLevel.MEDIUM
    data_gaps: list[str] = Field(default_factory=list)
    handoff_requests: list[HandoffRequest] = Field(default_factory=list)
    acknowledged_handoff_ids: list[str] = Field(default_factory=list)
    generated_at: datetime


def validate_agent_brief(brief: AgentBrief) -> list[str]:
    """Return business-rule violations. An empty list means the brief is acceptable."""

    errors: list[str] = []
    if not brief.summary.strip():
        errors.append("summary must be non-empty")
    if brief.confidence is ConfidenceLevel.HIGH and brief.data_gaps:
        errors.append("confidence cannot be high while data gaps are present")
    for metric in brief.metrics:
        if not metric.source.strip():
            errors.append(f"metric {metric.name} is missing a source")
        if metric.value is None and not (metric.notes and metric.notes.strip()):
            errors.append(f"metric {metric.name} is missing a value and notes")
    for item in brief.action_items:
        if not item.title.strip():
            errors.append("action item title must be non-empty")
    seen_priorities: set[str] = set()
    for priority in brief.priorities:
        key = priority.strip().casefold()
        if not key:
            errors.append("priorities cannot contain a blank entry")
        elif key in seen_priorities:
            errors.append(f"duplicate priority: {priority}")
        seen_priorities.add(key)
    return errors


def parse_agent_brief(payload: str | Mapping[str, Any]) -> AgentBrief:
    """Parse JSON or a mapping and enforce the brief contract."""

    if isinstance(payload, str):
        try:
            data: Any = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise ContractError([f"brief is not valid JSON: {exc}"]) from exc
    else:
        data = payload
    try:
        brief = AgentBrief.model_validate(data)
    except ValidationError as exc:
        raise ContractError([err["msg"] for err in exc.errors()]) from exc
    errors = validate_agent_brief(brief)
    if errors:
        raise ContractError(errors)
    return brief
