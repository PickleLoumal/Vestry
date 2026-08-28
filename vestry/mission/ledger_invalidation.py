"""Typed boundary for Ledger-to-Mission invalidation delivery."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID


@dataclass(frozen=True, slots=True)
class LedgerInvalidationEvent:
    """One commit-ordered Ledger mutation delivered at least once."""

    event_id: UUID
    user_id: str
    ledger_id: UUID
    frontier_revision: int
    occurred_at: datetime
    payload: dict[str, Any]


class LedgerInvalidationConsumer(Protocol):
    """RAG-side idempotent consumer owned by the Mission service."""

    async def ingest_ledger_invalidation(
        self,
        event: LedgerInvalidationEvent,
    ) -> None: ...


__all__ = ["LedgerInvalidationConsumer", "LedgerInvalidationEvent"]
