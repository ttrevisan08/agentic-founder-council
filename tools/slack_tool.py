"""Slack publisher for the daily brief.

Dry-run mode returns the message preview and does not call Slack. Live mode
posts to chat.postMessage when a bot token is configured.
"""

from __future__ import annotations

import httpx

from tools.types import PublishResult

SLACK_POST_URL = "https://slack.com/api/chat.postMessage"
_MAX_CHARS = 39000


class SlackTool:
    def __init__(
        self,
        *,
        token: str | None = None,
        channel: str = "#founder-council",
        dry_run: bool = False,
        client: httpx.Client | None = None,
    ) -> None:
        self.token = token
        self.channel = channel
        self.dry_run = dry_run
        self._client = client

    def publish(self, text: str, *, channel: str | None = None, dry_run: bool | None = None) -> PublishResult:
        destination = channel or self.channel
        preview = text if len(text) <= _MAX_CHARS else text[:_MAX_CHARS] + "\n\n[truncated]"
        use_dry_run = self.dry_run if dry_run is None else dry_run
        if use_dry_run:
            return PublishResult(
                channel=destination,
                delivered=False,
                dry_run=True,
                preview=preview,
                detail="Dry-run: message was not sent.",
            )
        if not self.token:
            return PublishResult(
                channel=destination,
                delivered=False,
                dry_run=True,
                preview=preview,
                detail="SLACK_BOT_TOKEN is not configured.",
            )
        try:
            payload = self._post(destination, preview)
        except Exception as exc:  # noqa: BLE001 - delivery failure is reported, not fatal
            return PublishResult(
                channel=destination,
                delivered=False,
                dry_run=False,
                preview=preview,
                detail=f"Slack publish failed: {exc}",
            )
        ok = bool(payload.get("ok"))
        detail = None if ok else str(payload.get("error") or "Slack rejected the message.")
        return PublishResult(
            channel=destination,
            delivered=ok,
            dry_run=False,
            preview=preview,
            detail=detail,
        )

    def _post(self, channel: str, text: str) -> dict:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json; charset=utf-8",
        }
        body = {"channel": channel, "text": text}
        if self._client is not None:
            response = self._client.post(SLACK_POST_URL, headers=headers, json=body)
        else:
            with httpx.Client(timeout=10.0) as client:
                response = client.post(SLACK_POST_URL, headers=headers, json=body)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Slack response was not a JSON object")
        return data
