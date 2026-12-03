"""Notion backlog and docs reader.

Live mode searches the workspace with the official Notion API. Dry-run returns
the fictional sample workspace. Pages are reduced to titles, status, and themes
so agents never depend on a private schema.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from tools.sample_data import sample_notion
from tools.types import SOURCE_NOTION, ToolResult

NOTION_SEARCH_URL = "https://api.notion.com/v1/search"
NOTION_VERSION = "2022-06-28"


def extract_notion_title(page: dict[str, Any]) -> str:
    properties = page.get("properties") or {}
    if isinstance(properties, dict):
        for prop in properties.values():
            if not isinstance(prop, dict) or prop.get("type") != "title":
                continue
            parts = prop.get("title") or []
            if isinstance(parts, list):
                text = "".join(
                    part.get("plain_text", "") for part in parts if isinstance(part, dict)
                ).strip()
                if text:
                    return text
    url = page.get("url")
    return str(url) if url else "Untitled"


class NotionTool:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        dry_run: bool = False,
        as_of: datetime | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key
        self.dry_run = dry_run
        self.as_of = as_of or datetime.now(UTC)
        self._client = client

    def read_workspace(self) -> ToolResult:
        if self.dry_run:
            return sample_notion(self.as_of)
        if not self.api_key:
            return ToolResult(
                source=SOURCE_NOTION,
                ok=False,
                error="NOTION_API_KEY is not configured.",
            )
        try:
            pages = self._search_pages()
            backlog = [
                {"title": extract_notion_title(page), "status": "unknown", "age_days": None}
                for page in pages
            ]
            return ToolResult(
                source=SOURCE_NOTION,
                ok=True,
                fetched_at=self.as_of,
                payload={
                    "backlog": backlog,
                    "docs": [],
                    "feedback_themes": [],
                },
            )
        except Exception as exc:  # noqa: BLE001 - tool failures become gaps, not crashes
            return ToolResult(source=SOURCE_NOTION, ok=False, error=f"Notion read failed: {exc}")

    def _search_pages(self) -> list[dict[str, Any]]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }
        body = {"page_size": 10, "filter": {"value": "page", "property": "object"}}
        if self._client is not None:
            response = self._client.post(NOTION_SEARCH_URL, headers=headers, json=body)
        else:
            with httpx.Client(timeout=10.0) as client:
                response = client.post(NOTION_SEARCH_URL, headers=headers, json=body)
        response.raise_for_status()
        data = response.json()
        results = data.get("results") if isinstance(data, dict) else None
        if not isinstance(results, list):
            return []
        return [item for item in results if isinstance(item, dict)]
