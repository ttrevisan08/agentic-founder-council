"""End-to-end dry-run orchestration, tools, factory, CLI, and API."""

from __future__ import annotations

import json
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from tests.conftest import FIXED_NOW, id_factory

from agents.base import SHARED_RULES, Agent, CouncilContext, build_agent, build_model
from agents.cfo import INSTRUCTIONS, REQUIRED_SOURCES, ROLE, draft_brief
from app.cron import main as cron_main
from app.main import app
from app.settings import Settings, get_settings
from lib.contracts import AgentBrief, AgentRole
from lib.cost_tracking import CostTracker
from lib.daily_brief_state import StateStore
from lib.handoff_inbox import HandoffInbox
from orchestrators.daily_brief import main, run_daily_brief
from tools.calendar_tool import CalendarTool, normalize_google_event
from tools.metrics_tool import MetricsTool, sqlite_location
from tools.notion_tool import NotionTool, extract_notion_title
from tools.sample_data import EXAMPLE_COMPANY, sample_metrics
from tools.slack_tool import SlackTool
from tools.types import SOURCE_METRICS, ToolBundle, ToolResult


def _stores(tmp_path, name: str) -> tuple[StateStore, HandoffInbox]:
    return StateStore(tmp_path / f"{name}-state.json"), HandoffInbox(tmp_path / f"{name}-handoffs.json")


def _run(tmp_path, settings: Settings, name: str = "run", **overrides):
    state, inbox = _stores(tmp_path, name)
    brief = run_daily_brief(
        dry_run=True,
        settings=settings,
        now=FIXED_NOW,
        state_store=state,
        inbox=inbox,
        id_factory=id_factory(),
        **overrides,
    )
    return brief, state, inbox


def test_dry_run_is_deterministic_and_offline(tmp_path, settings, monkeypatch) -> None:
    def blocked(*_args, **_kwargs):
        raise AssertionError("dry-run tried to use the network")

    monkeypatch.setattr(httpx.Client, "request", blocked)
    monkeypatch.setattr(httpx, "post", blocked)
    monkeypatch.setattr(httpx, "get", blocked)
    first, _, _ = _run(tmp_path, settings, "a")
    second, _, _ = _run(tmp_path, settings, "b")
    assert first.markdown == second.markdown
    assert first.mode == "dry_run"
    assert {brief.role for brief in first.agent_briefs} == set(AgentRole)
    assert EXAMPLE_COMPANY in first.markdown
    assert "hold net-new paid spend" in first.executive_summary
    assert first.cost.total_usd == 0
    assert len(first.cost.by_agent) == 5
    assert first.drift_signals == []
    assert first.gaps == []
    cfo_brief = next(brief for brief in first.agent_briefs if brief.role is AgentRole.CFO)
    assert cfo_brief.confidence.value == "high"
    assert any(metric.name == "runway_months" and metric.value == 8.2 for metric in cfo_brief.metrics)
    coo_handoff = next(
        item
        for item in first.handoffs
        if item.source_role is AgentRole.CFO and item.target_role is AgentRole.COO
    )
    assert coo_handoff.status.value == "pending"
    assert "runway" in coo_handoff.subject.casefold()
    ceo_handoff = next(item for item in first.handoffs if item.target_role is AgentRole.CEO_STRATEGY)
    assert ceo_handoff.status.value == "acknowledged"
    payload = json.loads(first.model_dump_json())
    assert payload["mode"] == "dry_run"
    assert "Executive summary" in first.markdown


def test_second_run_detects_drift_and_persists_state(tmp_path, settings) -> None:
    state, inbox = _stores(tmp_path, "memory")
    kwargs = {
        "dry_run": True,
        "settings": settings,
        "now": FIXED_NOW,
        "state_store": state,
        "inbox": inbox,
    }
    first = run_daily_brief(id_factory=id_factory(), **kwargs)
    second = run_daily_brief(id_factory=id_factory(), **kwargs)
    assert first.drift_signals == []
    kinds = {signal.kind for signal in second.drift_signals}
    assert "recurring_blocker" in kinds
    assert "unresolved_action" in kinds
    assert "priority_shift" not in kinds
    loaded = state.load()
    assert loaded.last_run_at == FIXED_NOW
    assert len(loaded.history) == 2
    assert loaded.unresolved_actions
    assert len(inbox.list()) == 2


def test_stale_metrics_are_not_quoted(tmp_path, settings) -> None:
    stale = sample_metrics(FIXED_NOW).model_copy(
        update={"fetched_at": FIXED_NOW - timedelta(days=10)}
    )

    class FixedMetrics:
        def read_metrics(self) -> ToolResult:
            return stale

    bundle = ToolBundle(
        calendar=CalendarTool(dry_run=True, as_of=FIXED_NOW),
        notion=NotionTool(dry_run=True, as_of=FIXED_NOW),
        slack=SlackTool(dry_run=True),
        metrics=FixedMetrics(),
    )
    brief, _, _ = _run(tmp_path, settings, "stale", bundle=bundle)
    cfo_brief = next(item for item in brief.agent_briefs if item.role is AgentRole.CFO)
    assert cfo_brief.metrics == []
    assert "8.2" not in cfo_brief.summary
    assert any(gap.source == SOURCE_METRICS and gap.reason == "stale" for gap in brief.gaps)
    assert cfo_brief.confidence.value == "low"


def test_fallback_when_live_requested_without_keys(tmp_path, settings) -> None:
    state, inbox = _stores(tmp_path, "fallback")
    brief = run_daily_brief(
        dry_run=False,
        settings=settings,
        now=FIXED_NOW,
        state_store=state,
        inbox=inbox,
        id_factory=id_factory(),
    )
    assert brief.mode == "fallback"
    assert EXAMPLE_COMPANY in brief.executive_summary or EXAMPLE_COMPANY in brief.markdown


def test_publish_dry_run_does_not_deliver(tmp_path, settings) -> None:
    brief, _, _ = _run(tmp_path, settings, "publish", publish=True)
    assert brief.publish is not None
    assert brief.publish.delivered is False
    assert brief.publish.dry_run is True
    assert "not delivered" in brief.markdown


def test_cli_dry_run_and_json(capsys, isolated_env) -> None:
    assert main(["--dry-run"]) == 0
    text = capsys.readouterr().out
    assert "Daily Council Brief" in text
    assert "CFO" in text
    assert main(["--dry-run", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "dry_run"
    assert cron_main(["--dry-run"]) == 0
    assert "Daily Council Brief" in capsys.readouterr().out


def test_api_health_brief_and_handoffs(isolated_env) -> None:
    client = TestClient(app)
    assert client.get("/health").json() == {"status": "ok"}
    response = client.post("/brief/run", params={"dry_run": True})
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "dry_run"
    assert len(body["agent_briefs"]) == 5
    handoffs = client.get("/handoffs").json()
    assert any(item["source_role"] == "cfo" and item["target_role"] == "coo" for item in handoffs)
    pending = client.get("/handoffs", params={"status": "pending", "target_role": "coo"}).json()
    assert pending and all(item["status"] == "pending" for item in pending)
    assert client.get("/handoffs", params={"status": "nope"}).status_code == 422


@pytest.mark.asyncio
async def test_async_brief_endpoint(isolated_env) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://council.test") as client:
        response = await client.post("/brief/run", params={"dry_run": "true"})
    assert response.status_code == 200
    assert response.json()["mode"] == "dry_run"


def test_factory_builds_an_agno_agent_and_falls_back(settings) -> None:
    tracker = CostTracker()
    agent = build_agent(
        name="CFO",
        role=ROLE,
        description="finance",
        instructions=list(INSTRUCTIONS),
        draft_brief=draft_brief,
        settings=settings,
        dry_run=True,
        tracker=tracker,
    )
    assert isinstance(agent.agno, Agent)
    assert agent.agno.output_schema is AgentBrief
    assert agent.agno.telemetry is False
    assert agent.agno.model is None
    assert agent.agno.post_hooks
    context = CouncilContext(role=ROLE, as_of=FIXED_NOW, tool_results={})
    brief = agent.run(context)
    assert brief.role is ROLE
    assert brief.metrics == []
    assert tracker.summary().total_usd == 0
    assert build_model(settings) is None
    assert REQUIRED_SOURCES == (SOURCE_METRICS,)
    assert SHARED_RULES[0] in INSTRUCTIONS


def test_factory_wires_a_live_model_without_calling_it(monkeypatch, settings) -> None:
    captured: dict = {}

    class FakeAgent:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)
            self.model = kwargs.get("model")
            self.output_schema = kwargs.get("output_schema")
            self.post_hooks = kwargs.get("post_hooks")
            self.telemetry = kwargs.get("telemetry")

        def run(self, prompt: str, **_kwargs):
            captured["prompt"] = prompt
            content = draft_brief(
                CouncilContext(
                    role=ROLE,
                    as_of=FIXED_NOW,
                    tool_results={
                        SOURCE_METRICS: sample_metrics(FIXED_NOW),
                    },
                )
            )
            return type(
                "Output",
                (),
                {
                    "content": content,
                    "run_id": "live-1",
                    "model": "gpt-4o-mini",
                    "metrics": type("Metrics", (), {"input_tokens": 120, "output_tokens": 30})(),
                },
            )()

    monkeypatch.setattr("agents.base.Agent", FakeAgent)
    monkeypatch.setattr("agents.base.build_model", lambda _settings: "sentinel-model")
    live_settings = settings.model_copy(update={"openai_api_key": "test-key"})
    tracker = CostTracker()
    agent = build_agent(
        name="CFO",
        role=ROLE,
        description="finance",
        instructions=list(INSTRUCTIONS),
        draft_brief=draft_brief,
        settings=live_settings,
        dry_run=False,
        tracker=tracker,
        tools=[lambda: "ok"],
    )
    assert captured["model"] == "sentinel-model"
    assert captured["output_schema"] is AgentBrief
    assert captured["telemetry"] is False
    assert captured["tools"]
    brief = agent.run(
        CouncilContext(
            role=ROLE,
            as_of=FIXED_NOW,
            tool_results={SOURCE_METRICS: sample_metrics(FIXED_NOW)},
        )
    )
    assert brief.role is AgentRole.CFO
    assert "tool_results" in captured["prompt"]
    assert len(tracker.records) == 1
    assert tracker.records[0].input_tokens == 120
    assert tracker.records[0].output_tokens == 30
    assert tracker.records[0].usd is not None


def test_missing_provider_package_is_explicit(monkeypatch, settings) -> None:
    import builtins

    real_import = builtins.__import__

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):  # noqa: A002
        if name == "agno.models.openai" or name.startswith("openai"):
            raise ImportError("blocked for the test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    live_settings = settings.model_copy(update={"openai_api_key": "test-key", "model_provider": "openai"})
    with pytest.raises(RuntimeError, match="openai"):
        build_model(live_settings)


def test_google_calendar_shape_and_notion_title() -> None:
    event = normalize_google_event(
        {
            "summary": "Pipeline review",
            "start": {"dateTime": "2026-06-01T15:00:00Z"},
            "end": {"dateTime": "2026-06-01T15:30:00Z"},
            "attendees": [{"email": "finance@example.com"}, {"email": "ops@example.com"}],
        }
    )
    assert event == {
        "title": "Pipeline review",
        "start": "2026-06-01T15:00:00Z",
        "end": "2026-06-01T15:30:00Z",
        "attendees_count": 2,
    }
    title = extract_notion_title(
        {"properties": {"Name": {"type": "title", "title": [{"plain_text": "Activation checklist"}]}}}
    )
    assert title == "Activation checklist"


def test_sqlite_metrics_reader(tmp_path) -> None:
    database = tmp_path / "metrics.db"
    import sqlite3

    connection = sqlite3.connect(database)
    connection.execute(
        "CREATE TABLE metrics (name TEXT PRIMARY KEY, value REAL, unit TEXT, source TEXT)"
    )
    connection.execute(
        "INSERT INTO metrics (name, value, unit, source) VALUES (?, ?, ?, ?)",
        ("mrr", 10, "USD", "metrics"),
    )
    connection.commit()
    connection.close()
    url = f"sqlite:///{database}"
    assert sqlite_location(url) == str(database)
    result = MetricsTool(database_url=url, dry_run=False, as_of=FIXED_NOW).read_metrics()
    assert result.ok is True
    assert result.payload["metrics"][0]["name"] == "mrr"
    assert result.payload["metrics"][0]["value"] == 10


def test_slack_live_uses_injected_client() -> None:
    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, bool]:
            return {"ok": True}

    class FakeClient:
        def __init__(self) -> None:
            self.calls = 0

        def post(self, *_args, **_kwargs) -> FakeResponse:
            self.calls += 1
            return FakeResponse()

    client = FakeClient()
    result = SlackTool(token="test-token", channel="#founder-council", client=client).publish(
        "Daily Council Brief"
    )
    assert client.calls == 1
    assert result.delivered is True
    assert result.dry_run is False


def test_unconfigured_tools_do_not_invent_payloads() -> None:
    metrics = MetricsTool(dry_run=False, as_of=FIXED_NOW).read_metrics()
    calendar = CalendarTool(dry_run=False, as_of=FIXED_NOW).read_schedule()
    notion = NotionTool(api_key=None, dry_run=False, as_of=FIXED_NOW).read_workspace()
    assert metrics.ok is False
    assert metrics.source == SOURCE_METRICS
    assert calendar.ok is False
    assert "not configured" in (calendar.error or "")
    assert notion.ok is False
    assert "NOTION_API_KEY" in (notion.error or "")


def test_settings_cache_clears(isolated_env) -> None:
    get_settings.cache_clear()
    settings = get_settings()
    assert settings.openai_api_key is None
    assert settings.state_dir == str(isolated_env)
