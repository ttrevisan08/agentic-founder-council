"""Helpers that keep deterministic drafts tied to tool payloads."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from agents.base import CouncilContext
from lib.contracts import MetricSnapshot
from tools.types import ToolResult


def source_blocked(context: CouncilContext, source: str) -> bool:
    return any(
        gap.source == source and gap.blocks_metrics and gap.role is context.role
        for gap in context.gaps
    )


def fresh_result(context: CouncilContext, source: str) -> ToolResult | None:
    if source_blocked(context, source):
        return None
    result = context.tool_results.get(source)
    if result is None or not result.ok:
        return None
    return result


def company_name(result: ToolResult | None) -> str:
    if result is None:
        return "the company"
    name = result.payload.get("company_name")
    if isinstance(name, str) and name.strip():
        return name.strip()
    return "the company"


def metric_map(result: ToolResult | None) -> dict[str, dict[str, Any]]:
    if result is None:
        return {}
    items = result.payload.get("metrics") or []
    found: dict[str, dict[str, Any]] = {}
    if not isinstance(items, list):
        return found
    for item in items:
        if isinstance(item, dict) and item.get("name"):
            found[str(item["name"])] = item
    return found


def metric_value(result: ToolResult | None, name: str) -> float | None:
    item = metric_map(result).get(name)
    if not item or item.get("value") is None:
        return None
    return float(item["value"])


def snapshots(
    result: ToolResult,
    names: tuple[str, ...],
    *,
    as_of: datetime,
) -> list[MetricSnapshot]:
    mapped = metric_map(result)
    taken: list[MetricSnapshot] = []
    for name in names:
        item = mapped.get(name)
        if item is None or item.get("value") is None:
            continue
        taken.append(
            MetricSnapshot(
                name=name,
                value=float(item["value"]),
                unit=str(item.get("unit") or ""),
                as_of=result.fetched_at or as_of,
                source=result.source,
            )
        )
    return taken


def fmt_number(value: float) -> str:
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:.4f}".rstrip("0").rstrip(".")
