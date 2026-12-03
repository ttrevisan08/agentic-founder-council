"""Token and USD accounting for agent runs and a daily council session.

Default prices are illustrative public list prices in USD per one million tokens.
Replace them with your contract rates before using the totals for finance decisions.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from lib.contracts import AgentRole

_MILLION = Decimal("1000000")
_QUANT = Decimal("0.000001")


class ModelPrice(BaseModel):
    """USD price for one million input tokens and one million output tokens."""

    model_config = ConfigDict(extra="ignore")

    input_per_million: float = Field(ge=0)
    output_per_million: float = Field(ge=0)


DEFAULT_PRICING: dict[str, ModelPrice] = {
    "gpt-4o-mini": ModelPrice(input_per_million=0.15, output_per_million=0.60),
    "gpt-4o": ModelPrice(input_per_million=2.50, output_per_million=10.00),
    "gpt-4.1-mini": ModelPrice(input_per_million=0.40, output_per_million=1.60),
    "gpt-4.1": ModelPrice(input_per_million=2.00, output_per_million=8.00),
    "claude-sonnet-4-5": ModelPrice(input_per_million=3.00, output_per_million=15.00),
    "claude-haiku-4-5": ModelPrice(input_per_million=1.00, output_per_million=5.00),
    "dry-run": ModelPrice(input_per_million=0.0, output_per_million=0.0),
}


class UsageRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: AgentRole
    model: str
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    usd: float | None = None
    run_id: str | None = None


class AgentCost(BaseModel):
    model_config = ConfigDict(extra="ignore")

    role: AgentRole
    input_tokens: int
    output_tokens: int
    usd: float


class CostSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")

    by_agent: list[AgentCost]
    records: list[UsageRecord]
    total_input_tokens: int
    total_output_tokens: int
    total_usd: float
    unpriced_models: list[str]
    budget_usd: float
    within_budget: bool
    warnings: list[str]


def quote_usd(price: ModelPrice, input_tokens: int, output_tokens: int) -> float:
    cost = (
        Decimal(input_tokens) * Decimal(str(price.input_per_million))
        + Decimal(output_tokens) * Decimal(str(price.output_per_million))
    ) / _MILLION
    return float(cost.quantize(_QUANT, rounding=ROUND_HALF_UP))


class CostTracker:
    """Accumulates usage for one daily brief session and warns at the budget ceiling."""

    def __init__(
        self,
        pricing: dict[str, ModelPrice] | None = None,
        budget_usd: float = 5.0,
    ) -> None:
        self.pricing = dict(DEFAULT_PRICING if pricing is None else pricing)
        self.budget_usd = budget_usd
        self.records: list[UsageRecord] = []
        self.warnings: list[str] = []

    def record(
        self,
        *,
        role: AgentRole,
        model: str,
        input_tokens: int,
        output_tokens: int,
        run_id: str | None = None,
    ) -> UsageRecord:
        if input_tokens < 0 or output_tokens < 0:
            raise ValueError("token counts cannot be negative")
        if run_id is not None:
            for existing in self.records:
                if existing.run_id == run_id:
                    return existing
        price = self.pricing.get(model)
        usd = None if price is None else quote_usd(price, input_tokens, output_tokens)
        entry = UsageRecord(
            role=role,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            usd=usd,
            run_id=run_id,
        )
        self.records.append(entry)
        if price is None:
            warning = (
                f"No pricing configured for model {model!r}; "
                "tokens were tracked with unknown USD cost."
            )
            if warning not in self.warnings:
                self.warnings.append(warning)
        self._refresh_budget_warning()
        return entry

    def record_run_output(
        self,
        run_output: Any,
        *,
        role: AgentRole,
        model: str,
    ) -> UsageRecord | None:
        """Read token counts from an Agno run output. Missing metrics count as zero."""

        if run_output is None:
            return None
        metrics = getattr(run_output, "metrics", None)
        input_tokens = int(getattr(metrics, "input_tokens", 0) or 0)
        output_tokens = int(getattr(metrics, "output_tokens", 0) or 0)
        run_id = getattr(run_output, "run_id", None)
        observed_model = getattr(run_output, "model", None) or model
        stable_id = str(run_id) if run_id else f"obj:{id(run_output)}"
        return self.record(
            role=role,
            model=str(observed_model),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            run_id=stable_id,
        )

    def as_post_hook(self, *, role: AgentRole, model: str):
        """Agno post-hook. The signature accepts the `run_output` argument Agno supplies."""

        def _hook(run_output: Any) -> None:
            self.record_run_output(run_output, role=role, model=model)

        return _hook

    def summary(self) -> CostSummary:
        totals: dict[AgentRole, list[int | float]] = {}
        unpriced: list[str] = []
        total_in = 0
        total_out = 0
        total_usd = 0.0
        for entry in self.records:
            total_in += entry.input_tokens
            total_out += entry.output_tokens
            known = 0.0 if entry.usd is None else entry.usd
            total_usd += known
            bucket = totals.setdefault(entry.role, [0, 0, 0.0])
            bucket[0] = int(bucket[0]) + entry.input_tokens
            bucket[1] = int(bucket[1]) + entry.output_tokens
            bucket[2] = float(bucket[2]) + known
            if entry.usd is None and entry.model not in unpriced:
                unpriced.append(entry.model)
        by_agent = [
            AgentCost(
                role=role,
                input_tokens=int(bucket[0]),
                output_tokens=int(bucket[1]),
                usd=round(float(bucket[2]), 6),
            )
            for role, bucket in totals.items()
        ]
        priced_total = round(total_usd, 6)
        over = priced_total >= self.budget_usd and priced_total > 0
        return CostSummary(
            by_agent=by_agent,
            records=list(self.records),
            total_input_tokens=total_in,
            total_output_tokens=total_out,
            total_usd=priced_total,
            unpriced_models=unpriced,
            budget_usd=self.budget_usd,
            within_budget=not over,
            warnings=list(self.warnings),
        )

    def _refresh_budget_warning(self) -> None:
        summary = self.summary()
        self.warnings = [warning for warning in self.warnings if not warning.startswith("Session cost")]
        if summary.within_budget:
            return
        self.warnings.append(
            f"Session cost {summary.total_usd:.6f} USD has reached the budget ceiling "
            f"of {self.budget_usd:.6f} USD."
        )
