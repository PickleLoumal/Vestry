"""Project committed Ledger changes into durable Mission freshness state.

This boundary transports data invalidations only. It never starts a Chat turn,
invokes a model or tool, or advances a Mission plan node.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update
from sqlalchemy.orm import aliased

from vestry.ledger.db import session_scope
from vestry.ledger.models import MissionLedgerEventOutboxModel
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.mission.ledger_invalidation import (
    LedgerInvalidationConsumer,
    LedgerInvalidationEvent,
)

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _ClaimedLedgerEvent:
    event: LedgerInvalidationEvent
    attempt_count: int
    lease_id: UUID


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class LedgerMissionInvalidationProjector:
    """Project committed Ledger mutations into Mission freshness state."""

    def __init__(
        self,
        *,
        consumer: LedgerInvalidationConsumer,
        batch_size: int = 100,
        consumer_id: str | None = None,
        lease_duration: timedelta = timedelta(minutes=5),
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        if lease_duration <= timedelta(0):
            raise ValueError("lease_duration must be positive")
        self._consumer = consumer
        self._batch_size = max(1, min(batch_size, 500))
        self._consumer_id = consumer_id or f"ledger-invalidation-projector:{uuid4()}"
        self._lease_duration = lease_duration
        self._clock = clock

    async def _claim_batch(self, *, now: datetime) -> list[_ClaimedLedgerEvent]:
        claimed: list[_ClaimedLedgerEvent] = []
        predecessor = aliased(MissionLedgerEventOutboxModel)
        async with session_scope() as session:
            rows = list(
                await session.scalars(
                    select(MissionLedgerEventOutboxModel)
                    .where(
                        MissionLedgerEventOutboxModel.delivered_at.is_(None),
                        or_(
                            MissionLedgerEventOutboxModel.lease_expires_at.is_(None),
                            MissionLedgerEventOutboxModel.lease_expires_at <= now,
                        ),
                        ~select(predecessor.id)
                        .where(
                            predecessor.ledger_id
                            == MissionLedgerEventOutboxModel.ledger_id,
                            predecessor.delivered_at.is_(None),
                            predecessor.frontier_revision
                            < MissionLedgerEventOutboxModel.frontier_revision,
                        )
                        .exists(),
                    )
                    .order_by(
                        MissionLedgerEventOutboxModel.frontier_revision.asc(),
                        MissionLedgerEventOutboxModel.created_at.asc(),
                        MissionLedgerEventOutboxModel.id.asc(),
                    )
                    .limit(self._batch_size)
                    .with_for_update(skip_locked=True)
                )
            )
            for row in rows:
                lease_id = uuid4()
                row.lease_owner = self._consumer_id
                row.lease_id = lease_id
                row.lease_expires_at = now + self._lease_duration
                row.attempt_count += 1
                claimed.append(
                    _ClaimedLedgerEvent(
                        event=LedgerInvalidationEvent(
                            event_id=row.id,
                            user_id=row.user_id,
                            ledger_id=row.ledger_id,
                            frontier_revision=row.frontier_revision,
                            occurred_at=row.occurred_at,
                            payload=dict(row.payload),
                        ),
                        attempt_count=row.attempt_count,
                        lease_id=lease_id,
                    )
                )
            await session.flush()
        return claimed

    async def run_once(self) -> int:
        now = self._clock().astimezone(timezone.utc)
        claimed = await self._claim_batch(now=now)
        outcomes: list[tuple[_ClaimedLedgerEvent, Exception | None]] = []
        for item in claimed:
            try:
                with ledger_owner_scope(item.event.user_id):
                    await self._consumer.ingest_ledger_invalidation(item.event)
                outcomes.append((item, None))
            except Exception as exc:
                outcomes.append((item, exc))
                # Later revisions of this ledger wait for this one to be delivered.
                log = logger.exception if item.attempt_count > 1 else logger.warning
                log(
                    "ledger_mission_invalidation_projection_failed",
                    event_id=str(item.event.event_id),
                    ledger_id=str(item.event.ledger_id),
                    frontier_revision=item.event.frontier_revision,
                    attempt_count=item.attempt_count,
                    error=str(exc),
                )

        acknowledged = 0
        if not outcomes:
            return acknowledged
        completed_at = self._clock().astimezone(timezone.utc)
        async with session_scope() as session:
            for item, error in outcomes:
                if error is None:
                    values: dict[str, object] = {
                        "delivered_at": completed_at,
                        "lease_owner": None,
                        "lease_id": None,
                        "lease_expires_at": None,
                    }
                else:
                    retry_delay = min(300, 2 ** min(item.attempt_count, 9))
                    values = {
                        "lease_owner": None,
                        "lease_id": None,
                        "lease_expires_at": completed_at
                        + timedelta(seconds=retry_delay),
                    }
                result = await session.execute(
                    update(MissionLedgerEventOutboxModel)
                    .where(
                        MissionLedgerEventOutboxModel.id == item.event.event_id,
                        MissionLedgerEventOutboxModel.delivered_at.is_(None),
                        MissionLedgerEventOutboxModel.lease_owner == self._consumer_id,
                        MissionLedgerEventOutboxModel.lease_id == item.lease_id,
                    )
                    .values(**values)
                )
                if error is None:
                    acknowledged += int(result.rowcount or 0)
        return acknowledged


__all__ = ["LedgerMissionInvalidationProjector"]
