"""JSON-backed inbox for inter-agent handoffs.

The store is process-local and file-backed so a single council run, a cron
worker, and the API can share pending work without a database.
"""

from __future__ import annotations

import threading
from pathlib import Path

from pydantic import BaseModel, Field

from lib.contracts import AgentRole, HandoffStatus
from lib.handoffs import PRIORITY_RANK, HandoffMessage, can_transition, validate_handoff


class _InboxFile(BaseModel):
    messages: list[HandoffMessage] = Field(default_factory=list)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


class HandoffInbox:
    """Lightweight inbox. Reads and writes are serialized with a threading lock."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def load(self) -> list[HandoffMessage]:
        with self._lock:
            return list(self._read())

    def add(self, message: HandoffMessage) -> HandoffMessage:
        """Store a handoff. An open message with the same route and subject is reused."""

        errors = validate_handoff(message)
        if errors:
            raise ValueError("; ".join(errors))
        with self._lock:
            messages = self._read()
            for existing in messages:
                if self._is_open_duplicate(existing, message):
                    return existing
            messages.append(message)
            self._write(messages)
            return message

    def update_status(self, message_id: str, status: HandoffStatus) -> HandoffMessage:
        with self._lock:
            messages = self._read()
            for index, message in enumerate(messages):
                if message.id != message_id:
                    continue
                if not can_transition(message.status, status):
                    raise ValueError(
                        f"cannot move handoff {message_id} from {message.status.value} "
                        f"to {status.value}"
                    )
                updated = message.model_copy(update={"status": status})
                messages[index] = updated
                self._write(messages)
                return updated
            raise KeyError(message_id)

    def list(
        self,
        *,
        status: HandoffStatus | None = None,
        target_role: AgentRole | None = None,
        source_role: AgentRole | None = None,
    ) -> list[HandoffMessage]:
        messages = self.load()
        if status is not None:
            messages = [message for message in messages if message.status is status]
        if target_role is not None:
            messages = [message for message in messages if message.target_role is target_role]
        if source_role is not None:
            messages = [message for message in messages if message.source_role is source_role]
        return sorted(
            messages,
            key=lambda message: (PRIORITY_RANK[message.priority], message.created_at, message.id),
        )

    def _read(self) -> list[HandoffMessage]:
        if not self.path.exists():
            return []
        raw = self.path.read_text(encoding="utf-8").strip()
        if not raw:
            return []
        return list(_InboxFile.model_validate_json(raw).messages)

    def _write(self, messages: list[HandoffMessage]) -> None:
        payload = _InboxFile(messages=messages).model_dump_json(indent=2)
        _atomic_write(self.path, payload + "\n")

    @staticmethod
    def _is_open_duplicate(existing: HandoffMessage, incoming: HandoffMessage) -> bool:
        if existing.status not in {HandoffStatus.PENDING, HandoffStatus.ACKNOWLEDGED}:
            return False
        return (
            existing.source_role is incoming.source_role
            and existing.target_role is incoming.target_role
            and existing.subject.strip().casefold() == incoming.subject.strip().casefold()
        )
