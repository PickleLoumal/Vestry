"""Relay durable ledger outbox rows into the Automation event store."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import or_, select, update

from vestry.automation.events import AutomationDomainEvent
from vestry.automation.service import AutomationService
from vestry.ledger.db import session_scope
from vestry.ledger.models import AutomationEventOutboxModel
from vestry.ledger.reporting_context import load_reporting_currency
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.market.tools import MarketDataProvider

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _ClaimedOutboxEvent:
    event: AutomationDomainEvent
    attempt_count: int


def _utc_now() -> datetime:
    return datetime.now(UTC)


class AutomationEventRelay:
    def __init__(
        self,
        *,
        service: AutomationService,
        market_data_provider: MarketDataProvider,
        batch_size: int = 100,
        worker_id: str | None = None,
        lease_duration: timedelta = timedelta(minutes=5),
        clock: Callable[[], datetime] = _utc_now,
        notification_store=None,
    ) -> None:
        if lease_duration <= timedelta(0):
            raise ValueError("lease_duration must be positive")
        self._service = service
        self._notification_store = notification_store
        self._market_data_provider = market_data_provider
        self._batch_size = max(1, min(batch_size, 500))
        self._worker_id = worker_id or f"automation-relay:{uuid4()}"
        self._lease_duration = lease_duration
        self._clock = clock

    async def _claim_batch(self, *, now: datetime) -> list[_ClaimedOutboxEvent]:
        claimed: list[_ClaimedOutboxEvent] = []
        async with session_scope() as session:
            rows = list(
                await session.scalars(
                    select(AutomationEventOutboxModel)
                    .where(
                        AutomationEventOutboxModel.delivered_at.is_(None),
                        or_(
                            AutomationEventOutboxModel.lease_expires_at.is_(None),
                            AutomationEventOutboxModel.lease_expires_at <= now,
                        ),
                    )
                    .order_by(AutomationEventOutboxModel.created_at.asc())
                    .limit(self._batch_size)
                    .with_for_update(skip_locked=True)
                )
            )
            for row in rows:
                row.lease_owner = self._worker_id
                row.lease_expires_at = now + self._lease_duration
                row.attempt_count += 1
                claimed.append(
                    _ClaimedOutboxEvent(
                        event=AutomationDomainEvent(
                            id=row.id,
                            user_id=row.user_id,
                            event_type=row.event_type,
                            source_ref=row.source_ref,
                            occurred_at=row.occurred_at,
                            payload=dict(row.payload),
                        ),
                        attempt_count=row.attempt_count,
                    )
                )
            await session.flush()
        return claimed

    async def _reporting_event(
        self, event: AutomationDomainEvent
    ) -> AutomationDomainEvent:
        """Value the committed event after releasing the ledger write transaction."""
        payload = event.payload
        ledger_id = UUID(payload["ledger_id"])
        analytics = LedgerAnalyticsRepository(
            ledger_id=str(ledger_id),
            owner_user_id=event.user_id,
            market_data_provider=self._market_data_provider,
        )
        amounts = await analytics.convert_projection_amounts_to_base(
            [
                (
                    Decimal(str(payload["amount"])),
                    payload["currency"],
                    date.fromisoformat(payload["date"]),
                )
            ],
            ledger_id=ledger_id,
        )
        async with session_scope() as session:
            reporting_currency = await load_reporting_currency(session, ledger_id)
        return replace(
            event,
            payload={
                **payload,
                "transaction_type": payload["type"],
                "account_id": payload["source_account_id"],
                "reporting_amount": str(amounts[0]),
                "reporting_currency": reporting_currency,
            },
        )

    async def run_once(self) -> int:
        now = self._clock().astimezone(UTC)
        claimed = await self._claim_batch(now=now)
        delivered = 0
        outcomes: list[tuple[_ClaimedOutboxEvent, Exception | None]] = []
        for item in claimed:
            try:
                with ledger_owner_scope(item.event.user_id):
                    from vestry.notifications.outbox import EVENT_TYPE

                    if item.event.event_type == EVENT_TYPE:
                        from vestry.notifications.store import NotificationEvent

                        if self._notification_store is None:
                            raise RuntimeError(
                                "Notification delivery is not configured"
                            )
                        await self._notification_store.publish(
                            item.event.user_id,
                            NotificationEvent.model_validate(item.event.payload),
                        )
                    else:
                        event = await self._reporting_event(item.event)
                        await self._service.ingest_event(event)
                delivered += 1
                outcomes.append((item, None))
            except Exception as exc:
                outcomes.append((item, exc))
                # This outbox retries indefinitely. A repeated failure needs
                # an operator even though the event remains durably queued.
                log = logger.exception if item.attempt_count > 1 else logger.warning
                log(
                    "automation_event_delivery_failed",
                    event_id=str(item.event.id),
                    event_type=item.event.event_type,
                    attempt_count=item.attempt_count,
                    error=str(exc),
                )

        if outcomes:
            completed_at = self._clock().astimezone(UTC)
            async with session_scope() as session:
                for item, error in outcomes:
                    values: dict[str, object]
                    if error is None:
                        values = {
                            "delivered_at": completed_at,
                            "lease_owner": None,
                            "lease_expires_at": None,
                        }
                    else:
                        retry_delay = min(
                            300,
                            2 ** min(item.attempt_count, 8),
                        )
                        values = {
                            "lease_owner": None,
                            "lease_expires_at": completed_at
                            + timedelta(seconds=retry_delay),
                        }
                    await session.execute(
                        update(AutomationEventOutboxModel)
                        .where(
                            AutomationEventOutboxModel.id == item.event.id,
                            AutomationEventOutboxModel.delivered_at.is_(None),
                            AutomationEventOutboxModel.lease_owner == self._worker_id,
                        )
                        .values(**values)
                    )
        return delivered


__all__ = ["AutomationEventRelay"]
