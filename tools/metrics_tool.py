"""Generic metrics reader.

Dry-run returns the fictional sample warehouse extract. Live mode can read a
SQLite database that exposes a `metrics` table, or delegate to a caller-supplied
reader for a warehouse or SaaS source. Other database URLs are reported as
unconfigured so the gap engine can block invented numbers.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from tools.sample_data import sample_metrics
from tools.types import SOURCE_METRICS, ToolResult

Reader = Callable[[], list[dict[str, Any]]]


class MetricsTool:
    def __init__(
        self,
        *,
        database_url: str | None = None,
        dry_run: bool = False,
        as_of: datetime | None = None,
        reader: Reader | None = None,
    ) -> None:
        self.database_url = database_url
        self.dry_run = dry_run
        self.as_of = as_of or datetime.now(UTC)
        self.reader = reader

    def read_metrics(self) -> ToolResult:
        if self.dry_run:
            return sample_metrics(self.as_of)
        try:
            if self.reader is not None:
                rows = self.reader()
            elif self.database_url and self.database_url.startswith("sqlite:"):
                rows = _read_sqlite(self.database_url)
            elif not self.database_url:
                return ToolResult(
                    source=SOURCE_METRICS,
                    ok=False,
                    error="Metrics source is not configured.",
                )
            else:
                return ToolResult(
                    source=SOURCE_METRICS,
                    ok=False,
                    error=(
                        "No metrics reader is configured for this database URL. "
                        "Provide a reader callable or a sqlite:/// database with a metrics table."
                    ),
                )
            return ToolResult(
                source=SOURCE_METRICS,
                ok=True,
                fetched_at=self.as_of,
                payload={"metrics": rows},
            )
        except Exception as exc:  # noqa: BLE001 - tool failures become gaps, not crashes
            return ToolResult(source=SOURCE_METRICS, ok=False, error=f"Metrics read failed: {exc}")


def sqlite_location(database_url: str) -> str:
    """Resolve a sqlite URL to a path sqlite3 can open.

    Expected table:

        CREATE TABLE metrics (
            name TEXT PRIMARY KEY,
            value REAL,
            unit TEXT,
            source TEXT
        );
    """

    if not database_url.startswith("sqlite:"):
        raise ValueError("only sqlite URLs are read by the built-in metrics adapter")
    raw = database_url[len("sqlite:") :]
    if raw.startswith("///"):
        location = raw[3:]
    elif raw.startswith("//"):
        location = raw[2:]
    else:
        location = raw
    if location in {":memory:", "/:memory:"}:
        return ":memory:"
    return location


def _read_sqlite(database_url: str) -> list[dict[str, Any]]:
    connection = sqlite3.connect(sqlite_location(database_url))
    try:
        connection.row_factory = sqlite3.Row
        cursor = connection.execute(
            "SELECT name, value, unit, source FROM metrics ORDER BY name"
        )
        rows: list[dict[str, Any]] = []
        for row in cursor.fetchall():
            rows.append(
                {
                    "name": row["name"],
                    "value": row["value"],
                    "unit": row["unit"] or "",
                    "source": row["source"] or SOURCE_METRICS,
                }
            )
        return rows
    finally:
        connection.close()
