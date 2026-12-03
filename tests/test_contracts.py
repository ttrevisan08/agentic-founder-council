"""Contract parsing and validation."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from agents import ceo_strategy, cfo, cmo, coo, cpo
from agents.base import SHARED_RULES
from app.settings import Settings
from lib.contracts import (
    ActionItem,
    ActionPriority,
    AgentBrief,
    AgentRole,
    ConfidenceLevel,
    ContractError,
    MetricSnapshot,
    RiskFlag,
    RiskSeverity,
    parse_agent_brief,
    validate_agent_brief,
)

NOW = datetime(2026, 6, 1, tzinfo=UTC)


def _brief(**overrides) -> AgentBrief:
    payload = {
        "role": AgentRole.CFO,
        "summary": "Runway is inside the guardrail.",
        "priorities": ["Protect runway"],
        "action_items": [
            ActionItem(
                title="Reforecast cash weekly",
                owner_role=AgentRole.CFO,
                priority=ActionPriority.HIGH,
                rationale="Guardrail breached.",
            )
        ],
        "risks": [
            RiskFlag(
                title="Runway inside twelve months",
                severity=RiskSeverity.HIGH,
                description="Cash lasts under a year.",
            )
        ],
        "metrics": [
            MetricSnapshot(name="runway_months", value=8.2, unit="months", source="metrics")
        ],
        "confidence": ConfidenceLevel.HIGH,
        "generated_at": NOW,
    }
    payload.update(overrides)
    return AgentBrief.model_validate(payload)


def test_round_trip_and_confidence_enum() -> None:
    brief = _brief()
    restored = AgentBrief.model_validate_json(brief.model_dump_json())
    assert restored == brief
    assert restored.confidence is ConfidenceLevel.HIGH
    assert restored.metrics[0].value == 8.2


def test_validate_rejects_blank_summary_and_duplicate_priorities() -> None:
    blank = _brief(summary="   ", confidence=ConfidenceLevel.LOW)
    assert "summary must be non-empty" in validate_agent_brief(blank)
    duplicated = _brief(priorities=["Protect runway", " protect runway "])
    assert any(error.startswith("duplicate priority") for error in validate_agent_brief(duplicated))


def test_high_confidence_cannot_carry_data_gaps() -> None:
    brief = _brief(data_gaps=["metrics source is stale"])
    errors = validate_agent_brief(brief)
    assert "confidence cannot be high while data gaps are present" in errors
    with pytest.raises(ContractError) as caught:
        parse_agent_brief(brief.model_dump(mode="json"))
    assert caught.value.errors


def test_metric_without_value_needs_notes() -> None:
    brief = _brief(
        confidence=ConfidenceLevel.LOW,
        metrics=[MetricSnapshot(name="mrr", value=None, source="metrics")],
    )
    assert any("missing a value" in error for error in validate_agent_brief(brief))
    noted = _brief(
        confidence=ConfidenceLevel.LOW,
        metrics=[MetricSnapshot(name="mrr", value=None, source="metrics", notes="source empty")],
    )
    assert validate_agent_brief(noted) == []


def test_parse_rejects_invalid_json_and_bad_role() -> None:
    with pytest.raises(ContractError, match="not valid JSON"):
        parse_agent_brief("{")
    with pytest.raises(ContractError):
        parse_agent_brief({"role": "intern", "summary": "n/a", "generated_at": NOW.isoformat()})


def test_parse_accepts_a_json_string() -> None:
    brief = parse_agent_brief(_brief().model_dump_json())
    assert brief.role is AgentRole.CFO


def test_placeholder_secrets_are_unset(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "your-key-here")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "...")
    monkeypatch.setenv("DATABASE_URL", "...")
    settings = Settings(_env_file=None)
    assert settings.openai_api_key is None
    assert settings.anthropic_api_key is None
    assert settings.database_url is None
    assert settings.has_model_credentials is False


def test_every_seat_shares_the_no_invention_rule() -> None:
    phrase = SHARED_RULES[0]
    for module in (cfo, coo, cmo, cpo, ceo_strategy):
        assert phrase in module.INSTRUCTIONS
        assert module.ROLE in set(AgentRole)
