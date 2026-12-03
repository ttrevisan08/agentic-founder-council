"""Coordinate the five council seats into one daily brief.

The run prefetches tools, executes CFO, COO, CMO, and CPO, posts their handoffs,
then asks CEO Strategy to resolve conflicts. Drift, gap suppression, and cost
totals are applied before the Markdown and JSON brief is returned.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from agents import ceo_strategy, cfo, cmo, coo, cpo
from agents.base import CouncilContext
from app.settings import Settings, get_settings
from lib.contracts import (
    ActionItem,
    AgentBrief,
    AgentRole,
    HandoffPriority,
    HandoffRequest,
    HandoffStatus,
)
from lib.cost_tracking import CostSummary, CostTracker
from lib.daily_brief_state import HistoricalBrief, StateStore
from lib.drift import DriftSignal, detect_drift, snapshot_from_briefs
from lib.gaps import DataGap, detect_gaps, suppress_untrusted_metrics
from lib.handoff_inbox import HandoffInbox
from lib.handoffs import HandoffMessage, validate_handoff
from tools import tool_callables
from tools.calendar_tool import CalendarTool
from tools.metrics_tool import MetricsTool
from tools.notion_tool import NotionTool
from tools.slack_tool import SlackTool
from tools.types import (
    SOURCE_CALENDAR,
    SOURCE_METRICS,
    SOURCE_NOTION,
    PublishResult,
    ToolBundle,
    ToolResult,
)

FUNCTIONAL_AGENTS = (cfo, coo, cmo, cpo)
_MODE = Literal["dry_run", "live", "fallback"]


class DailyCouncilBrief(BaseModel):
    """Unified brief for one council session."""

    model_config = ConfigDict(extra="ignore")

    run_id: str
    generated_at: datetime
    mode: _MODE
    agent_briefs: list[AgentBrief]
    handoffs: list[HandoffMessage]
    drift_signals: list[DriftSignal]
    gaps: list[DataGap]
    cost: CostSummary
    unresolved_actions: list[ActionItem]
    executive_summary: str
    warnings: list[str] = Field(default_factory=list)
    markdown: str
    publish: PublishResult | None = None


def build_bundle(settings: Settings, *, dry_run: bool, as_of: datetime) -> ToolBundle:
    return ToolBundle(
        calendar=CalendarTool(dry_run=dry_run, as_of=as_of),
        notion=NotionTool(api_key=settings.notion_api_key, dry_run=dry_run, as_of=as_of),
        slack=SlackTool(token=settings.slack_bot_token, channel=settings.slack_channel, dry_run=False),
        metrics=MetricsTool(database_url=settings.database_url, dry_run=dry_run, as_of=as_of),
    )


def run_daily_brief(
    *,
    dry_run: bool | None = None,
    publish: bool = False,
    settings: Settings | None = None,
    now: datetime | None = None,
    state_store: StateStore | None = None,
    inbox: HandoffInbox | None = None,
    bundle: ToolBundle | None = None,
    tracker: CostTracker | None = None,
    id_factory: Callable[[], str] | None = None,
) -> DailyCouncilBrief:
    """Run the council once.

    `dry_run=True` forces sample data and skips model calls. `dry_run=False`
    uses a live model when credentials exist and otherwise falls back to the
    deterministic drafts. `dry_run=None` chooses live when credentials exist.
    """

    settings = settings or get_settings()
    moment = now or datetime.now(UTC)
    mode, effective_dry_run = _resolve_mode(dry_run, settings)
    new_id = id_factory or (lambda: uuid4().hex)
    tracker = tracker or CostTracker(budget_usd=settings.daily_budget_usd)
    store = state_store or StateStore(settings.state_path)
    box = inbox or HandoffInbox(settings.handoff_path)
    tools = bundle or build_bundle(settings, dry_run=effective_dry_run, as_of=moment)
    observations = _collect(tools)
    callables = tool_callables(tools) if not effective_dry_run else None

    warnings: list[str] = []
    gaps: list[DataGap] = []
    briefs: list[AgentBrief] = []
    for module in FUNCTIONAL_AGENTS:
        role_gaps = detect_gaps(module.ROLE, observations, module.REQUIRED_SOURCES, now=moment)
        gaps.extend(role_gaps)
        context = CouncilContext(
            role=module.ROLE,
            as_of=moment,
            tool_results=observations,
            gaps=role_gaps,
        )
        agent = module.build(
            settings=settings,
            dry_run=effective_dry_run,
            tracker=tracker,
            tools=callables,
        )
        brief = suppress_untrusted_metrics(agent.run(context), role_gaps)
        briefs.append(brief)
        _post_handoffs(
            brief,
            inbox=box,
            now=moment,
            run_id=None,
            new_id=new_id,
            warnings=warnings,
        )

    run_id = new_id()
    # Handoffs posted above used ids before run_id existed. Stamp the run id
    # into warnings only; message ids are already stable. Re-read the inbox
    # so CEO Strategy sees this run's pending work plus anything still open.
    pending = box.list()
    ceo_gaps = detect_gaps(
        ceo_strategy.ROLE, observations, ceo_strategy.REQUIRED_SOURCES, now=moment
    )
    gaps.extend(ceo_gaps)
    ceo_context = CouncilContext(
        role=ceo_strategy.ROLE,
        as_of=moment,
        tool_results=observations,
        peer_briefs=list(briefs),
        inbox=pending,
        gaps=gaps,
    )
    ceo = ceo_strategy.build(
        settings=settings,
        dry_run=effective_dry_run,
        tracker=tracker,
        tools=callables,
    )
    ceo_brief = suppress_untrusted_metrics(ceo.run(ceo_context), gaps)
    briefs.append(ceo_brief)
    _acknowledge(ceo_brief, box, warnings)
    _post_handoffs(
        ceo_brief,
        inbox=box,
        now=moment,
        run_id=run_id,
        new_id=new_id,
        warnings=warnings,
    )

    handoffs = box.list()
    unresolved = _unresolved(briefs)
    state = store.load()
    history = [
        snapshot_from_briefs(
            record.run_id,
            record.generated_at,
            record.agent_briefs,
            record.unresolved_actions,
        )
        for record in state.history
    ]
    current = snapshot_from_briefs(run_id, moment, briefs, unresolved)
    drift = detect_drift(history, current)
    cost = tracker.summary()
    warnings.extend(item for item in cost.warnings if item not in warnings)
    summary = _executive_summary(briefs, gaps, drift, cost)
    record = HistoricalBrief(
        run_id=run_id,
        generated_at=moment,
        mode=mode,
        executive_summary=summary,
        agent_briefs=briefs,
        unresolved_actions=unresolved,
    )
    store.append_run(record)

    brief = DailyCouncilBrief(
        run_id=run_id,
        generated_at=moment,
        mode=mode,
        agent_briefs=briefs,
        handoffs=handoffs,
        drift_signals=drift,
        gaps=gaps,
        cost=cost,
        unresolved_actions=unresolved,
        executive_summary=summary,
        warnings=warnings,
        markdown="",
    )
    rendered = render_markdown(brief)
    delivery = None
    if publish:
        delivery = tools.slack.publish(rendered, dry_run=mode == "dry_run")
        brief = brief.model_copy(update={"publish": delivery})
        rendered = render_markdown(brief)
    return brief.model_copy(update={"markdown": rendered})


def render_markdown(brief: DailyCouncilBrief) -> str:
    """Render the council brief as Markdown. The JSON form is the model itself."""

    lines = [
        "# Daily Council Brief",
        "",
        f"- Run: `{brief.run_id}`",
        f"- Generated: {brief.generated_at.isoformat()}",
        f"- Mode: {brief.mode}",
        "",
        "## Executive summary",
        "",
        brief.executive_summary,
        "",
    ]
    for agent_brief in brief.agent_briefs:
        lines.extend(_render_agent(agent_brief))
    lines.extend(["## Handoffs", ""])
    if not brief.handoffs:
        lines.append("No handoffs.")
    else:
        for message in brief.handoffs:
            lines.append(
                f"- [{message.priority.value}] {message.source_role.value} -> "
                f"{message.target_role.value}: {message.subject} ({message.status.value})"
            )
    lines.extend(["", "## Drift", ""])
    if not brief.drift_signals:
        lines.append("No drift against recent briefs.")
    else:
        for signal in brief.drift_signals:
            role = f" ({signal.role.value})" if signal.role else ""
            lines.append(f"- {signal.kind}{role}: {signal.description}")
    lines.extend(["", "## Data gaps", ""])
    if not brief.gaps:
        lines.append("No missing or stale sources.")
    else:
        for gap in brief.gaps:
            lines.append(f"- {gap.role.value} / {gap.source}: {gap.reason}. {gap.detail}")
    lines.extend(
        [
            "",
            "## Cost",
            "",
            (
                f"Tracked model cost: {brief.cost.total_usd:.4f} USD "
                f"({brief.cost.total_input_tokens} in / {brief.cost.total_output_tokens} out). "
                f"Budget ceiling: {brief.cost.budget_usd:.4f} USD."
            ),
        ]
    )
    if brief.warnings:
        lines.extend(["", "## Warnings", ""])
        lines.extend(f"- {warning}" for warning in brief.warnings)
    if brief.publish is not None:
        status = "delivered" if brief.publish.delivered else "not delivered"
        lines.extend(["", "## Delivery", "", f"Slack {brief.publish.channel}: {status}."])
        if brief.publish.detail:
            lines.append(brief.publish.detail)
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entry. `--dry-run` prints a sample brief without API keys."""

    parser = argparse.ArgumentParser(description="Run the founder council daily brief")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use deterministic sample data and skip live model calls",
    )
    parser.add_argument("--json", action="store_true", help="Print the brief as JSON")
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Send the brief to Slack when a token is configured",
    )
    args = parser.parse_args(argv)
    brief = run_daily_brief(dry_run=True if args.dry_run else None, publish=args.publish)
    if args.json:
        print(brief.model_dump_json(indent=2))
    else:
        print(brief.markdown, end="")
    return 0


def _resolve_mode(dry_run: bool | None, settings: Settings) -> tuple[_MODE, bool]:
    if dry_run is True:
        return "dry_run", True
    if settings.has_model_credentials:
        return "live", False
    return "fallback", True


def _collect(bundle: ToolBundle) -> dict[str, ToolResult]:
    return {
        SOURCE_CALENDAR: bundle.calendar.read_schedule(),
        SOURCE_NOTION: bundle.notion.read_workspace(),
        SOURCE_METRICS: bundle.metrics.read_metrics(),
    }


def _post_handoffs(
    brief: AgentBrief,
    *,
    inbox: HandoffInbox,
    now: datetime,
    run_id: str | None,
    new_id: Callable[[], str],
    warnings: list[str],
) -> None:
    for request in brief.handoff_requests:
        message = _message_from_request(brief.role, request, now=now, new_id=new_id, run_id=run_id)
        errors = validate_handoff(message)
        if errors:
            warnings.append(
                f"Skipped handoff from {brief.role.value}: " + "; ".join(errors)
            )
            continue
        inbox.add(message)


def _message_from_request(
    source: AgentRole,
    request: HandoffRequest,
    *,
    now: datetime,
    new_id: Callable[[], str],
    run_id: str | None,
) -> HandoffMessage:
    context = {"run_id": run_id} if run_id else {}
    return HandoffMessage(
        id=new_id(),
        source_role=source,
        target_role=request.target_role,
        priority=request.priority or HandoffPriority.NORMAL,
        subject=request.subject,
        body=request.body,
        created_at=now,
        context=context,
    )


def _acknowledge(brief: AgentBrief, inbox: HandoffInbox, warnings: list[str]) -> None:
    for message_id in brief.acknowledged_handoff_ids:
        try:
            inbox.update_status(message_id, HandoffStatus.ACKNOWLEDGED)
        except KeyError:
            warnings.append(f"CEO Strategy acknowledged unknown handoff {message_id}.")
        except ValueError as exc:
            warnings.append(str(exc))


def _unresolved(briefs: list[AgentBrief]) -> list[ActionItem]:
    items: list[ActionItem] = []
    seen: set[str] = set()
    for brief in briefs:
        for item in brief.action_items:
            key = f"{item.owner_role.value}:{item.title.strip().casefold()}"
            if key in seen:
                continue
            seen.add(key)
            items.append(item)
    return items


def _executive_summary(
    briefs: list[AgentBrief],
    gaps: list[DataGap],
    drift: list[DriftSignal],
    cost: CostSummary,
) -> str:
    prose = "No executive summary was produced."
    for brief in briefs:
        if brief.role is AgentRole.CEO_STRATEGY and brief.summary.strip():
            prose = brief.summary.strip()
            break
    return (
        f"{prose} Data gaps: {len(gaps)}. Drift signals: {len(drift)}. "
        f"Tracked model cost: {cost.total_usd:.4f} USD."
    )


def _format_metric(value: float | None, unit: str) -> str:
    if value is None:
        rendered = "n/a"
    elif float(value).is_integer():
        rendered = f"{int(value):,}"
    else:
        rendered = f"{value:.4f}".rstrip("0").rstrip(".")
    return f"{rendered} {unit}".strip()


def _render_agent(brief: AgentBrief) -> list[str]:
    title = brief.role.value.replace("_", " ").upper()
    lines = [f"## {title}", "", brief.summary, "", f"Confidence: {brief.confidence.value}."]
    if brief.priorities:
        lines.extend(["", "Priorities:"])
        lines.extend(f"- {item}" for item in brief.priorities)
    if brief.metrics:
        lines.extend(["", "Metrics:"])
        for metric in brief.metrics:
            lines.append(
                f"- {metric.name}: {_format_metric(metric.value, metric.unit)} ({metric.source})"
            )
    if brief.risks:
        lines.extend(["", "Risks:"])
        for risk in brief.risks:
            lines.append(f"- [{risk.severity.value}] {risk.title}: {risk.description}")
    if brief.action_items:
        lines.extend(["", "Actions:"])
        for item in brief.action_items:
            lines.append(f"- ({item.priority.value}) {item.owner_role.value}: {item.title}")
    if brief.data_gaps:
        lines.extend(["", "Gaps noted by this seat:"])
        lines.extend(f"- {gap}" for gap in brief.data_gaps)
    lines.append("")
    return lines


if __name__ == "__main__":
    raise SystemExit(main())
