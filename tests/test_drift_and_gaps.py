"""Drift signals and missing or stale source detection."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from lib.contracts import (
    ActionItem,
    ActionPriority,
    AgentBrief,
    AgentRole,
    ConfidenceLevel,
    MetricSnapshot,
    RiskFlag,
    RiskSeverity,
)
from lib.drift import BriefSnapshot, detect_drift, jaccard, snapshot_from_briefs
from lib.gaps import DataGap, detect_gaps, is_source_stale, suppress_untrusted_metrics
from tools.types import ToolResult

NOW = datetime(2026, 6, 1, 12, tzinfo=UTC)


def _brief(role: AgentRole, priorities: list[str], risk: str | None = None) -> AgentBrief:
    risks = []
    if risk:
        risks.append(RiskFlag(title=risk, severity=RiskSeverity.HIGH, description="Still blocking."))
    return AgentBrief(
        role=role,
        summary=f"{role.value} brief",
        priorities=priorities,
        risks=risks,
        confidence=ConfidenceLevel.MEDIUM,
        generated_at=NOW,
    )


def _snapshot(run_id: str, priorities: dict[str, list[str]], risks: list[str], actions: list[str]) -> BriefSnapshot:
    return BriefSnapshot(
        run_id=run_id,
        generated_at=NOW,
        priorities_by_role={role.value: priorities.get(role.value, []) for role in AgentRole},
        risk_titles=risks,
        unresolved_actions=actions,
    )


def test_jaccard_and_invalid_window() -> None:
    assert jaccard(set(), set()) == 1.0
    assert jaccard({"a"}, {"a", "b"}) == 0.5
    with pytest.raises(ValueError):
        detect_drift([], _snapshot("now", {}, [], []), window=0)
    with pytest.raises(ValueError):
        detect_drift([], _snapshot("now", {}, [], []), similarity_threshold=1.5)


def test_no_drift_without_history() -> None:
    current = _snapshot("run-1", {AgentRole.CFO.value: ["Protect runway"]}, ["Runway"], ["cfo: Reforecast"])
    assert detect_drift([], current) == []


def test_recurring_blocker_priority_shift_and_unresolved_action() -> None:
    previous = _snapshot(
        "run-1",
        {AgentRole.CMO.value: ["Scale paid acquisition", "Refresh the homepage"]},
        ["Runway inside twelve months"],
        ["cfo: Reforecast cash weekly"],
    )
    current = _snapshot(
        "run-2",
        {AgentRole.CMO.value: ["Pause paid acquisition"]},
        ["Runway inside twelve months"],
        ["cfo: Reforecast cash weekly", "coo: Unblock billing"],
    )
    signals = detect_drift([previous], current)
    kinds = {signal.kind for signal in signals}
    assert kinds == {"recurring_blocker", "priority_shift", "unresolved_action"}
    shift = next(signal for signal in signals if signal.kind == "priority_shift")
    assert shift.role is AgentRole.CMO
    assert "run-1" in next(signal.evidence for signal in signals if signal.kind == "recurring_blocker")


def test_stable_priorities_do_not_shift() -> None:
    priorities = {AgentRole.CFO.value: ["Protect runway", "Review discretionary operating spend"]}
    previous = _snapshot("run-1", priorities, [], [])
    current = _snapshot("run-2", priorities, [], [])
    assert detect_drift([previous], current) == []


def test_snapshot_from_briefs_ignores_low_severity_risks() -> None:
    brief = _brief(AgentRole.CFO, ["Protect runway"], risk="Runway inside twelve months")
    brief.risks.append(RiskFlag(title="Minor variance", severity=RiskSeverity.LOW, description="Immaterial."))
    action = ActionItem(title="Reforecast cash weekly", owner_role=AgentRole.CFO, priority=ActionPriority.HIGH)
    snapshot = snapshot_from_briefs("run-1", NOW, [brief], [action])
    assert snapshot.risk_titles == ["Runway inside twelve months"]
    assert snapshot.unresolved_actions == ["cfo: Reforecast cash weekly"]


def test_missing_and_stale_sources_open_gaps() -> None:
    fresh = ToolResult(source="metrics", ok=True, fetched_at=NOW, payload={"metrics": []})
    stale = ToolResult(
        source="metrics",
        ok=True,
        fetched_at=NOW - timedelta(days=5),
        stale_after_hours=36,
        payload={"metrics": [{"name": "mrr", "value": 10, "unit": "USD"}]},
    )
    failed = ToolResult(source="notion", ok=False, error="NOTION_API_KEY is not configured.")
    assert detect_gaps(AgentRole.CFO, {"calendar": fresh}, ("metrics",), now=NOW)[0].reason == "missing"
    assert detect_gaps(AgentRole.CFO, {"metrics": fresh}, ("metrics",), now=NOW) == []
    stale_gaps = detect_gaps(AgentRole.CMO, {"metrics": stale}, ("metrics",), now=NOW)
    assert stale_gaps[0].reason == "stale"
    assert stale_gaps[0].blocks_metrics is True
    error_gaps = detect_gaps(AgentRole.COO, {"notion": failed}, ("notion",), now=NOW)
    assert error_gaps[0].reason == "error"
    assert is_source_stale(None, 36, NOW, ok=True) is True
    assert is_source_stale(NOW, 36, NOW, ok=False) is False


def test_untrusted_metrics_are_suppressed() -> None:
    brief = AgentBrief(
        role=AgentRole.CFO,
        summary="Runway looks fine.",
        metrics=[
            MetricSnapshot(name="runway_months", value=8.2, unit="months", source="metrics"),
            MetricSnapshot(name="open_roles", value=3, unit="count", source="notion"),
        ],
        confidence=ConfidenceLevel.HIGH,
        generated_at=NOW,
    )
    gaps = [
        DataGap(
            role=AgentRole.CFO,
            source="metrics",
            reason="stale",
            detail="metrics data is stale for cfo.",
        )
    ]
    cleaned = suppress_untrusted_metrics(brief, gaps)
    assert [metric.name for metric in cleaned.metrics] == ["open_roles"]
    assert cleaned.confidence is ConfidenceLevel.LOW
    assert any("Suppressed metrics" in gap for gap in cleaned.data_gaps)
    assert any("stale" in gap for gap in cleaned.data_gaps)


@pytest.mark.asyncio
async def test_gap_detection_is_safe_inside_an_event_loop() -> None:
    gaps = detect_gaps(AgentRole.CPO, {}, ("notion", "metrics"), now=NOW)
    assert [gap.source for gap in gaps] == ["notion", "metrics"]
