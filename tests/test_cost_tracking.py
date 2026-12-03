"""Token accounting, pricing, and the budget ceiling."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from lib.contracts import AgentRole
from lib.cost_tracking import DEFAULT_PRICING, CostTracker, ModelPrice, quote_usd


def test_quote_matches_list_price_for_a_million_tokens() -> None:
    price = DEFAULT_PRICING["gpt-4o-mini"]
    assert quote_usd(price, 1_000_000, 1_000_000) == 0.75


def test_per_agent_totals_and_session_summary() -> None:
    tracker = CostTracker(budget_usd=5)
    tracker.record(
        role=AgentRole.CFO,
        model="gpt-4o-mini",
        input_tokens=1_000_000,
        output_tokens=0,
        run_id="cfo-1",
    )
    tracker.record(
        role=AgentRole.CMO,
        model="gpt-4o-mini",
        input_tokens=0,
        output_tokens=1_000_000,
        run_id="cmo-1",
    )
    summary = tracker.summary()
    assert summary.total_input_tokens == 1_000_000
    assert summary.total_output_tokens == 1_000_000
    assert summary.total_usd == 0.75
    assert {item.role for item in summary.by_agent} == {AgentRole.CFO, AgentRole.CMO}
    assert summary.within_budget is True
    assert summary.warnings == []


def test_duplicate_run_id_is_counted_once() -> None:
    tracker = CostTracker()
    output = SimpleNamespace(
        run_id="live-1",
        model="gpt-4o-mini",
        metrics=SimpleNamespace(input_tokens=1000, output_tokens=1000),
    )
    first = tracker.record_run_output(output, role=AgentRole.COO, model="gpt-4o-mini")
    second = tracker.record_run_output(output, role=AgentRole.COO, model="gpt-4o-mini")
    assert first is second or first == second
    assert len(tracker.records) == 1
    hook = tracker.as_post_hook(role=AgentRole.COO, model="gpt-4o-mini")
    hook(run_output=output)
    assert len(tracker.records) == 1


def test_unknown_model_warns_and_does_not_invent_a_price() -> None:
    tracker = CostTracker(pricing={"local": ModelPrice(input_per_million=1, output_per_million=2)})
    record = tracker.record(
        role=AgentRole.CPO,
        model="custom-model",
        input_tokens=10,
        output_tokens=10,
        run_id="custom-1",
    )
    assert record.usd is None
    summary = tracker.summary()
    assert summary.total_usd == 0
    assert summary.unpriced_models == ["custom-model"]
    assert any("custom-model" in warning for warning in summary.warnings)


def test_budget_ceiling_warns_when_the_session_reaches_it() -> None:
    tracker = CostTracker(budget_usd=0.75)
    tracker.record(
        role=AgentRole.CFO,
        model="gpt-4o-mini",
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        run_id="budget-1",
    )
    summary = tracker.summary()
    assert summary.within_budget is False
    assert summary.total_usd == 0.75
    assert any(warning.startswith("Session cost") for warning in summary.warnings)


def test_negative_tokens_are_rejected() -> None:
    tracker = CostTracker()
    with pytest.raises(ValueError):
        tracker.record(
            role=AgentRole.CFO,
            model="dry-run",
            input_tokens=-1,
            output_tokens=0,
        )


def test_dry_run_price_is_zero() -> None:
    tracker = CostTracker(budget_usd=0)
    tracker.record(role=AgentRole.CEO_STRATEGY, model="dry-run", input_tokens=0, output_tokens=0, run_id="dry")
    summary = tracker.summary()
    assert summary.total_usd == 0
    assert summary.within_budget is True
    assert summary.warnings == []
