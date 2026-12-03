"""File-backed memory of daily council runs and the actions still open."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from lib.contracts import ActionItem, AgentBrief


class HistoricalBrief(BaseModel):
    """One stored council run, compact enough to reload for drift checks."""

    model_config = ConfigDict(extra="ignore")

    run_id: str
    generated_at: datetime
    mode: str
    executive_summary: str
    agent_briefs: list[AgentBrief]
    unresolved_actions: list[ActionItem]


class DailyBriefState(BaseModel):
    """Persistent council memory.

    Unresolved actions are the action items the latest run restated. Agents are
    expected to repeat open work; an item drops off when a later brief omits it.
    """

    model_config = ConfigDict(extra="ignore")

    last_run_at: datetime | None = None
    history: list[HistoricalBrief] = Field(default_factory=list)
    unresolved_actions: list[ActionItem] = Field(default_factory=list)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


class StateStore:
    """JSON state file for the last run, historical briefs, and open actions."""

    def __init__(self, path: str | Path, *, max_history: int = 30) -> None:
        if max_history < 1:
            raise ValueError("max_history must be >= 1")
        self.path = Path(path)
        self.max_history = max_history

    def load(self) -> DailyBriefState:
        if not self.path.exists():
            return DailyBriefState()
        raw = self.path.read_text(encoding="utf-8").strip()
        if not raw:
            return DailyBriefState()
        return DailyBriefState.model_validate_json(raw)

    def save(self, state: DailyBriefState) -> None:
        _atomic_write(self.path, state.model_dump_json(indent=2) + "\n")

    def append_run(self, record: HistoricalBrief) -> DailyBriefState:
        state = self.load()
        state.last_run_at = record.generated_at
        history = [*state.history, record]
        if len(history) > self.max_history:
            history = history[-self.max_history :]
        state.history = history
        state.unresolved_actions = list(record.unresolved_actions)
        self.save(state)
        return state
