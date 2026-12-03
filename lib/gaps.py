"""Detect missing or stale tool sources so agents cannot treat them as facts."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from lib.contracts import AgentBrief, AgentRole, ConfidenceLevel, MetricSnapshot


class DataGap(BaseModel):
    """A required source that cannot support a factual claim."""

    model_config = ConfigDict(extra="ignore")

    role: AgentRole
    source: str
    reason: Literal["missing", "stale", "error"]
    detail: str
    blocks_metrics: bool = True


def is_source_stale(
    fetched_at: datetime | None,
    stale_after_hours: float,
    now: datetime,
    *,
    ok: bool,
) -> bool:
    """A failed read is not stale; it is missing or an error. A successful read without a timestamp is stale."""

    if not ok:
        return False
    if fetched_at is None:
        return True
    if fetched_at.tzinfo is None:
        fetched_at = fetched_at.replace(tzinfo=UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    return (now - fetched_at) > timedelta(hours=stale_after_hours)


def detect_gaps(
    role: AgentRole,
    observations: Mapping[str, Any],
    required: Sequence[str],
    *,
    now: datetime,
) -> list[DataGap]:
    """Return gaps for the sources a role must have before it cites numbers."""

    gaps: list[DataGap] = []
    for source in required:
        observation = observations.get(source)
        if observation is None:
            gaps.append(
                DataGap(
                    role=role,
                    source=source,
                    reason="missing",
                    detail=f"{source} source was not collected for {role.value}.",
                )
            )
            continue
        ok = bool(getattr(observation, "ok", False))
        error = getattr(observation, "error", None)
        fetched_at = getattr(observation, "fetched_at", None)
        stale_after = float(getattr(observation, "stale_after_hours", 36.0))
        if not ok:
            gaps.append(
                DataGap(
                    role=role,
                    source=source,
                    reason="error" if error else "missing",
                    detail=str(error or f"{source} source is unavailable for {role.value}."),
                )
            )
            continue
        if is_source_stale(fetched_at, stale_after, now, ok=True):
            gaps.append(
                DataGap(
                    role=role,
                    source=source,
                    reason="stale",
                    detail=(
                        f"{source} data is stale for {role.value} "
                        f"(older than {stale_after:g} hours)."
                    ),
                )
            )
    return gaps


def suppress_untrusted_metrics(brief: AgentBrief, gaps: Sequence[DataGap]) -> AgentBrief:
    """Drop metric snapshots whose source is blocked for this role and lower confidence."""

    blocked = {gap.source for gap in gaps if gap.role is brief.role and gap.blocks_metrics}
    if not blocked:
        return _merge_gap_notes(brief, gaps)
    kept: list[MetricSnapshot] = []
    dropped: list[str] = []
    for metric in brief.metrics:
        if metric.source in blocked:
            dropped.append(metric.name)
        else:
            kept.append(metric)
    update: dict[str, object] = {}
    if dropped:
        note = "Suppressed metrics from unavailable sources: " + ", ".join(dropped)
        data_gaps = list(brief.data_gaps)
        if note not in data_gaps:
            data_gaps.append(note)
        update["metrics"] = kept
        update["data_gaps"] = data_gaps
        update["confidence"] = ConfidenceLevel.LOW
        brief = brief.model_copy(update=update)
    return _merge_gap_notes(brief, gaps)


def _merge_gap_notes(brief: AgentBrief, gaps: Sequence[DataGap]) -> AgentBrief:
    details = [gap.detail for gap in gaps if gap.role is brief.role]
    if not details:
        return brief
    merged = list(brief.data_gaps)
    changed = False
    for detail in details:
        if detail not in merged:
            merged.append(detail)
            changed = True
    confidence = brief.confidence
    if confidence is ConfidenceLevel.HIGH:
        confidence = ConfidenceLevel.LOW
        changed = True
    if not changed:
        return brief
    return brief.model_copy(update={"data_gaps": merged, "confidence": confidence})
