"""
Proposal lifecycle service for approval-gated ledger mutations.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from vestry.application.services.proposals_store import ProposalStore

ProposalStatus = Literal["pending", "approved", "rejected", "expired", "failed"]
ProposalExecutor = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class ProposalRecord(BaseModel):
    model_config = ConfigDict(strict=True)

    proposal_id: str
    session_id: str
    actor: str
    action_type: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    impact_snapshot: dict[str, Any] = Field(default_factory=dict)
    payload: dict[str, Any] = Field(default_factory=dict)
    status: ProposalStatus = "pending"
    created_at: datetime
    approved_at: datetime | None = None
    executed_at: datetime | None = None
    execution_result: dict[str, Any] | None = None


class ProposalService:
    def __init__(
        self,
        *,
        store: ProposalStore,
        executors: dict[str, ProposalExecutor],
        ttl: timedelta = timedelta(minutes=15),
    ) -> None:
        self._store = store
        self._executors = executors
        self._ttl = ttl

    async def create_proposal(
        self,
        *,
        session_id: str,
        actor: str,
        action_type: str,
        payload: dict[str, Any],
        impact_snapshot: dict[str, Any] | None = None,
        summary: str,
        details: dict[str, Any] | None = None,
        now: datetime | None = None,
    ) -> ProposalRecord:
        created_at = now or datetime.now(timezone.utc)
        record = ProposalRecord(
            proposal_id=f"prop_{uuid.uuid4().hex[:12]}",
            session_id=session_id,
            actor=actor,
            action_type=action_type,
            summary=summary,
            details=dict(details or {}),
            impact_snapshot=dict(impact_snapshot or {}),
            payload=dict(payload),
            created_at=created_at,
        )
        await self._store.save(record.model_dump(mode="python"))
        return record

    async def get_proposal(
        self,
        proposal_id: str,
        *,
        now: datetime | None = None,
    ) -> ProposalRecord | None:
        row = await self._store.get(proposal_id)
        if row is None:
            return None

        record = ProposalRecord.model_validate(row)
        if self._is_expired(record, now=now):
            expired = record.model_copy(update={"status": "expired"})
            await self._persist(expired)
            return expired
        return record

    async def reject_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalRecord:
        record = await self._require_pending(proposal_id, now=now)
        rejected = record.model_copy(update={"actor": actor, "status": "rejected"})
        await self._persist(rejected)
        return rejected

    async def approve_proposal(
        self,
        proposal_id: str,
        *,
        actor: str,
        now: datetime | None = None,
    ) -> ProposalRecord:
        existing = await self.get_proposal(proposal_id, now=now)
        if existing is None:
            raise KeyError(f"Proposal {proposal_id} not found")
        if existing.status == "approved":
            return existing
        if existing.status != "pending":
            raise ValueError(f"Proposal {proposal_id} is not pending")

        executor = self._executors.get(existing.action_type)
        if executor is None:
            raise KeyError(f"No executor registered for action {existing.action_type!r}")

        approved_at = now or datetime.now(timezone.utc)
        try:
            result = await executor(dict(existing.payload))
        except Exception as exc:
            failed = existing.model_copy(
                update={
                    "actor": actor,
                    "status": "failed",
                    "approved_at": approved_at,
                    "execution_result": {"success": False, "error": str(exc)},
                }
            )
            await self._persist(failed)
            raise

        approved = existing.model_copy(
            update={
                "actor": actor,
                "status": "approved",
                "approved_at": approved_at,
                "executed_at": approved_at,
                "execution_result": result,
            }
        )
        await self._persist(approved)
        return approved

    async def _require_pending(
        self,
        proposal_id: str,
        *,
        now: datetime | None = None,
    ) -> ProposalRecord:
        record = await self.get_proposal(proposal_id, now=now)
        if record is None:
            raise KeyError(f"Proposal {proposal_id} not found")
        if record.status != "pending":
            raise ValueError(f"Proposal {proposal_id} is not pending")
        return record

    async def _persist(self, record: ProposalRecord) -> None:
        await self._store.save(record.model_dump(mode="python"))

    def _is_expired(
        self,
        record: ProposalRecord,
        *,
        now: datetime | None = None,
    ) -> bool:
        if record.status != "pending":
            return False
        current = now or datetime.now(timezone.utc)
        return current >= record.created_at + self._ttl
