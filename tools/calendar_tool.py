"""Calendar reader with a Google Calendar events shape.

Live mode calls the Google Calendar events.list endpoint when an access token
is supplied to the constructor. OAuth is left to the caller; this module only
reads events. Dry-run returns the fictional sample schedule.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from tools.sample_data import sample_calendar
from tools.types import SOURCE_CALENDAR, ToolResult

GOOGLE_EVENTS_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def normalize_google_event(item: dict[str, Any]) -> dict[str, Any]:
    """Map one Google Calendar event resource into the council's event shape."""

    start = item.get("start") or {}
    end = item.get("end") or {}
    attendees = item.get("attendees") or []
    return {
        "title": item.get("summary") or "Untitled",
        "start": start.get("dateTime") or start.get("date"),
        "end": end.get("dateTime") or end.get("date"),
        "attendees_count": len(attendees) if isinstance(attendees, list) else 0,
    }


def normalize_google_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = payload.get("items") or []
    if not isinstance(items, list):
        return []
    return [normalize_google_event(item) for item in items if isinstance(item, dict)]


class CalendarTool:
    def __init__(
        self,
        *,
        dry_run: bool = False,
        as_of: datetime | None = None,
        access_token: str | None = None,
        fetcher: Callable[[], dict[str, Any]] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.dry_run = dry_run
        self.as_of = as_of or datetime.now(UTC)
        self.access_token = access_token
        self.fetcher = fetcher
        self._client = client

    def read_schedule(self) -> ToolResult:
        if self.dry_run:
            return sample_calendar(self.as_of)
        try:
            if self.fetcher is not None:
                payload = self.fetcher()
            elif self.access_token:
                payload = self._fetch_google()
            else:
                return ToolResult(
                    source=SOURCE_CALENDAR,
                    ok=False,
                    error="Calendar access token is not configured.",
                )
            events = (
                normalize_google_payload(payload)
                if "items" in payload
                else list(payload.get("events") or [])
            )
            return ToolResult(
                source=SOURCE_CALENDAR,
                ok=True,
                fetched_at=self.as_of,
                payload={"events": events},
            )
        except Exception as exc:  # noqa: BLE001 - tool failures become gaps, not crashes
            return ToolResult(source=SOURCE_CALENDAR, ok=False, error=f"Calendar read failed: {exc}")

    def _fetch_google(self) -> dict[str, Any]:
        headers = {"Authorization": f"Bearer {self.access_token}"}
        if self._client is not None:
            response = self._client.get(GOOGLE_EVENTS_URL, headers=headers, params={"maxResults": 10})
        else:
            with httpx.Client(timeout=10.0) as client:
                response = client.get(
                    GOOGLE_EVENTS_URL, headers=headers, params={"maxResults": 10}
                )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("calendar response was not a JSON object")
        return data
