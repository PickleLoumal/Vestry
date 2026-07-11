"""Relay durable ledger outbox rows into the Automation event store."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from vestry.automation.events import AutomationDomainEvent
from vestry.automation.service import AutomationService
from vestry.ledger.db import session_scope
from vestry.ledger.models import AutomationEventOutboxModel
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger

logger = get_logger(__name__)


class AutomationEventRelay:
    def __init__(self, *, service: AutomationService, batch_size: int = 100) -> None:
        self._service = service
        self._batch_size = max(1, min(batch_size, 500))

    async def run_once(self) -> int:
        delivered = 0
        async with session_scope() as session:
            rows = list(
                await session.scalars(
                    select(AutomationEventOutboxModel)
                    .where(AutomationEventOutboxModel.delivered_at.is_(None))
                    .order_by(AutomationEventOutboxModel.created_at.asc())
                    .limit(self._batch_size)
                    .with_for_update(skip_locked=True)
                )
            )
            for row in rows:
                try:
                    with ledger_owner_scope(row.user_id):
                        await self._service.ingest_event(
                            AutomationDomainEvent(
                                id=row.id,
                                user_id=row.user_id,
                                event_type=row.event_type,
                                source_ref=row.source_ref,
                                occurred_at=row.occurred_at,
                                payload=dict(row.payload),
                            )
                        )
                    row.delivered_at = datetime.now(timezone.utc)
                    delivered += 1
                except Exception as exc:
                    row.attempt_count += 1
                    logger.warning(
                        "automation_event_delivery_failed",
                        event_id=str(row.id),
                        event_type=row.event_type,
                        error=str(exc),
                    )
            await session.flush()
        return delivered


__all__ = ["AutomationEventRelay"]
