"""Handoff protocol and the JSON inbox."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from lib.contracts import AgentRole, HandoffPriority, HandoffStatus
from lib.handoff_inbox import HandoffInbox
from lib.handoffs import HandoffMessage, can_transition, validate_handoff


def _message(**overrides) -> HandoffMessage:
    payload = {
        "id": "h-1",
        "source_role": AgentRole.CFO,
        "target_role": AgentRole.COO,
        "priority": HandoffPriority.HIGH,
        "subject": "Cash runway below 12 months",
        "body": "Review operating spend with finance.",
        "created_at": datetime(2026, 6, 1, tzinfo=UTC),
    }
    payload.update(overrides)
    return HandoffMessage.model_validate(payload)


def test_self_handoff_is_rejected(tmp_path) -> None:
    inbox = HandoffInbox(tmp_path / "handoffs.json")
    message = _message(target_role=AgentRole.CFO)
    assert validate_handoff(message)
    with pytest.raises(ValueError, match="must differ"):
        inbox.add(message)


def test_inbox_round_trip_filter_and_priority_order(tmp_path) -> None:
    path = tmp_path / "handoffs.json"
    inbox = HandoffInbox(path)
    later = datetime(2026, 6, 2, tzinfo=UTC)
    inbox.add(
        _message(
            id="low",
            target_role=AgentRole.CPO,
            priority=HandoffPriority.LOW,
            subject="Note a documentation tweak",
            body="File the doc change after the operating review.",
            created_at=later,
        )
    )
    inbox.add(_message())
    inbox.add(
        _message(
            id="urgent",
            target_role=AgentRole.CEO_STRATEGY,
            priority=HandoffPriority.URGENT,
            subject="Payroll date is at risk",
            body="Confirm the payroll date today.",
            created_at=later,
        )
    )
    reloaded = HandoffInbox(path)
    ordered = reloaded.list()
    assert [item.id for item in ordered] == ["urgent", "h-1", "low"]
    pending = reloaded.list(status=HandoffStatus.PENDING, target_role=AgentRole.COO)
    assert [item.id for item in pending] == ["h-1"]
    assert path.read_text(encoding="utf-8").strip().startswith("{")


def test_status_transitions_and_terminal_state(tmp_path) -> None:
    inbox = HandoffInbox(tmp_path / "handoffs.json")
    inbox.add(_message())
    updated = inbox.update_status("h-1", HandoffStatus.ACKNOWLEDGED)
    assert updated.status is HandoffStatus.ACKNOWLEDGED
    inbox.update_status("h-1", HandoffStatus.RESOLVED)
    with pytest.raises(ValueError, match="cannot move"):
        inbox.update_status("h-1", HandoffStatus.PENDING)
    assert can_transition(HandoffStatus.PENDING, HandoffStatus.DECLINED)
    assert not can_transition(HandoffStatus.DECLINED, HandoffStatus.RESOLVED)


def test_open_duplicate_is_reused_until_resolved(tmp_path) -> None:
    inbox = HandoffInbox(tmp_path / "handoffs.json")
    first = inbox.add(_message())
    second = inbox.add(_message(id="h-2", created_at=datetime(2026, 6, 3, tzinfo=UTC)))
    assert second.id == first.id
    assert len(inbox.list()) == 1
    inbox.update_status(first.id, HandoffStatus.RESOLVED)
    third = inbox.add(
        _message(id="h-3", created_at=datetime(2026, 6, 4, tzinfo=UTC) + timedelta(hours=1))
    )
    assert third.id == "h-3"
    assert len(inbox.list()) == 2


def test_corrupt_inbox_raises(tmp_path) -> None:
    path = tmp_path / "handoffs.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(ValidationError):
        HandoffInbox(path).load()
