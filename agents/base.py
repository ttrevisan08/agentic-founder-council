"""Factory for council agents.

Live runs build an Agno `Agent` with a structured `AgentBrief` contract and a
cost-tracking post-hook. When the run is a dry-run, or the selected provider
has no API key, the same factory still returns an Agent shell and the council
uses the deterministic draft instead of calling a model.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from agno.agent import Agent
from pydantic import BaseModel, ConfigDict, Field

from app.settings import Settings
from lib.contracts import (
    AgentBrief,
    AgentRole,
    ConfidenceLevel,
    validate_agent_brief,
)
from lib.cost_tracking import CostTracker
from lib.gaps import DataGap
from lib.handoffs import HandoffMessage
from tools.types import ToolResult


class ProviderNotInstalledError(RuntimeError):
    """Raised when a live provider is selected but its SDK is not installed."""


class CouncilContext(BaseModel):
    """Everything one agent may use for a single run. Tool payloads are prefetched."""

    model_config = ConfigDict(extra="ignore", arbitrary_types_allowed=True)

    role: AgentRole
    as_of: datetime
    tool_results: dict[str, ToolResult] = Field(default_factory=dict)
    peer_briefs: list[AgentBrief] = Field(default_factory=list)
    inbox: list[HandoffMessage] = Field(default_factory=list)
    gaps: list[DataGap] = Field(default_factory=list)


DraftFn = Callable[[CouncilContext], AgentBrief]

SHARED_RULES: tuple[str, ...] = (
    "Never invent metrics, dates, or statuses that are not present in the provided tool context.",
    "If a required source is missing or stale, leave related metrics empty and name the gap.",
    "Use the AgentBrief schema for the entire response.",
    "Hand off work to another role when the next action is not yours.",
    "Do not include personal names; refer to roles only.",
)


def build_model(settings: Settings) -> Any | None:
    """Return an Agno model, or None when the selected provider has no credential."""

    provider = settings.model_provider
    if provider == "openai":
        if not settings.openai_api_key:
            return None
        try:
            from agno.models.openai import OpenAIChat
        except ImportError as exc:
            raise ProviderNotInstalledError(
                "OpenAI is selected but the openai package is not installed. "
                "Install it with: pip install 'agentic-founder-council[openai]'"
            ) from exc
        return OpenAIChat(id=settings.model_id, api_key=settings.openai_api_key)
    if provider == "anthropic":
        if not settings.anthropic_api_key:
            return None
        try:
            from agno.models.anthropic import Claude
        except ImportError as exc:
            raise ProviderNotInstalledError(
                "Anthropic is selected but the anthropic package is not installed. "
                "Install it with: pip install 'agentic-founder-council[anthropic]'"
            ) from exc
        return Claude(id=settings.model_id, api_key=settings.anthropic_api_key)
    raise ValueError(f"Unsupported model provider: {provider}")


class CouncilAgent:
    """Runs one seat. Live model output is coerced back onto that seat's role."""

    def __init__(
        self,
        *,
        role: AgentRole,
        agno_agent: Agent,
        draft_brief: DraftFn,
        tracker: CostTracker | None,
        model_id: str,
        live: bool,
    ) -> None:
        self.role = role
        self.agno = agno_agent
        self._draft = draft_brief
        self._tracker = tracker
        self._model_id = model_id
        self.live = live

    def run(self, context: CouncilContext) -> AgentBrief:
        if not self.live:
            brief = self._draft(context)
            self._record_dry_run()
            return self._finalize(brief, context)
        prompt = render_prompt(context)
        result = self.agno.run(prompt)
        if self._tracker is not None:
            self._tracker.record_run_output(result, role=self.role, model=self._model_id)
        brief = coerce_brief(getattr(result, "content", None), role=self.role, as_of=context.as_of)
        return self._finalize(brief, context)

    def _record_dry_run(self) -> None:
        if self._tracker is None:
            return
        self._tracker.record(
            role=self.role,
            model="dry-run",
            input_tokens=0,
            output_tokens=0,
            run_id=f"dry-run:{self.role.value}",
        )

    def _finalize(self, brief: AgentBrief, context: CouncilContext) -> AgentBrief:
        brief = brief.model_copy(
            update={"role": self.role, "generated_at": brief.generated_at or context.as_of}
        )
        errors = validate_agent_brief(brief)
        if not errors:
            return brief
        data_gaps = list(brief.data_gaps)
        confidence = brief.confidence
        for error in errors:
            if error.startswith("confidence cannot be high"):
                confidence = ConfidenceLevel.LOW
                continue
            if error not in data_gaps:
                data_gaps.append(error)
        if data_gaps and confidence is ConfidenceLevel.HIGH:
            confidence = ConfidenceLevel.LOW
        return brief.model_copy(update={"data_gaps": data_gaps, "confidence": confidence})


def build_agent(
    *,
    name: str,
    role: AgentRole,
    description: str,
    instructions: list[str],
    draft_brief: DraftFn,
    settings: Settings,
    dry_run: bool,
    tracker: CostTracker | None = None,
    tools: list[Any] | None = None,
) -> CouncilAgent:
    """Build an Agno agent and the council wrapper around it.

    `dry_run` forces the deterministic draft even when credentials are present,
    so tests and local previews cannot spend tokens by accident.
    """

    model = None if dry_run else build_model(settings)
    live = model is not None
    hooks = None
    if tracker is not None:
        hooks = [tracker.as_post_hook(role=role, model=settings.model_id if live else "dry-run")]
    agno_agent = Agent(
        name=name,
        role=description,
        model=model,
        description=description,
        instructions=instructions,
        tools=tools if live else None,
        output_schema=AgentBrief,
        markdown=False,
        telemetry=False,
        post_hooks=hooks,
        structured_outputs=live,
    )
    return CouncilAgent(
        role=role,
        agno_agent=agno_agent,
        draft_brief=draft_brief,
        tracker=tracker,
        model_id=settings.model_id if live else "dry-run",
        live=live,
    )


def render_prompt(context: CouncilContext) -> str:
    """Serialize the prefetched context. The model must not look outside it for numbers."""

    payload = {
        "role": context.role.value,
        "as_of": context.as_of.isoformat(),
        "tool_results": {key: value.model_dump(mode="json") for key, value in context.tool_results.items()},
        "gaps": [gap.model_dump(mode="json") for gap in context.gaps],
        "inbox": [message.model_dump(mode="json") for message in context.inbox],
        "peer_briefs": [brief.model_dump(mode="json") for brief in context.peer_briefs],
    }
    return (
        "Produce today's AgentBrief from this context only. "
        "Never invent metrics when a gap marks the source missing, stale, or failed.\n\n"
        + json.dumps(payload, indent=2, default=str)
    )


def coerce_brief(content: Any, *, role: AgentRole, as_of: datetime) -> AgentBrief:
    """Turn model output into an AgentBrief. Unparseable output becomes a low-confidence gap."""

    try:
        if isinstance(content, AgentBrief):
            brief = content
        elif isinstance(content, str):
            brief = AgentBrief.model_validate_json(content)
        elif isinstance(content, dict):
            brief = AgentBrief.model_validate(content)
        else:
            raise ValueError("unsupported model content")
    except Exception as exc:  # noqa: BLE001 - a bad model reply must not abort the council
        text = str(content).strip() if content is not None else ""
        summary = text[:500] if text else "The model returned an empty response."
        return AgentBrief(
            role=role,
            summary=summary,
            confidence=ConfidenceLevel.LOW,
            data_gaps=[f"Model output failed contract validation: {exc}"],
            generated_at=as_of,
        )
    return brief.model_copy(update={"role": role, "generated_at": brief.generated_at or as_of})
