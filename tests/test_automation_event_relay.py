from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.automation import event_relay as relay_module
from vestry.automation.event_relay import AutomationEventRelay


@pytest.mark.asyncio
@pytest.mark.parametrize("failed_attempt", [0, 1, 2])
async def test_relay_releases_ledger_claim_before_cross_database_ingest(
    monkeypatch: pytest.MonkeyPatch,
    failed_attempt: int,
) -> None:
    now = datetime(2026, 7, 26, 4, 0, tzinfo=UTC)
    row = SimpleNamespace(
        id=uuid4(),
        user_id="user-1",
        event_type="ledger.transaction.created",
        source_ref="transaction-1",
        occurred_at=now,
        payload={"description": "Coffee"},
        delivered_at=None,
        attempt_count=max(0, failed_attempt - 1),
        lease_owner=None,
        lease_expires_at=None,
        created_at=now,
    )
    ledger_transaction_active = False

    class ClaimSession:
        async def scalars(self, _statement):
            return [row]

        async def flush(self) -> None:
            return None

    class AckSession:
        def __init__(self) -> None:
            self.execute = AsyncMock()

    sessions = [ClaimSession(), AckSession()]

    @asynccontextmanager
    async def fake_session_scope():
        nonlocal ledger_transaction_active
        session = sessions.pop(0)
        ledger_transaction_active = True
        try:
            yield session
        finally:
            ledger_transaction_active = False

    service = SimpleNamespace(ingest_event=AsyncMock())

    async def ingest_event(_event) -> list[object]:
        assert ledger_transaction_active is False
        if failed_attempt:
            raise TimeoutError("notification database unavailable")
        return []

    logs = Mock()
    monkeypatch.setattr(relay_module, "logger", logs)
    service.ingest_event.side_effect = ingest_event
    monkeypatch.setattr(relay_module, "session_scope", fake_session_scope)

    monkeypatch.setattr(
        AutomationEventRelay,
        "_reporting_event",
        AsyncMock(side_effect=lambda event: event),
    )

    delivered = await AutomationEventRelay(
        service=service,
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        worker_id="relay-1",
        clock=lambda: now,
    ).run_once()

    assert delivered == int(not failed_attempt)
    assert row.attempt_count == max(1, failed_attempt)
    assert logs.exception.call_count == int(failed_attempt > 1)
    assert logs.warning.call_count == int(failed_attempt == 1)
    assert row.lease_owner == "relay-1"
    service.ingest_event.assert_awaited_once()
    assert sessions == []


@pytest.mark.asyncio
async def test_ledger_payload_supplies_the_declared_trigger_fields(monkeypatch):
    from decimal import Decimal

    from vestry.automation.events import AutomationDomainEvent

    @asynccontextmanager
    async def session():
        yield object()

    monkeypatch.setattr(relay_module, "session_scope", session)
    monkeypatch.setattr(
        relay_module, "load_reporting_currency", AsyncMock(return_value="HKD")
    )
    monkeypatch.setattr(
        relay_module,
        "LedgerAnalyticsRepository",
        lambda **_kwargs: SimpleNamespace(
            convert_projection_amounts_to_base=AsyncMock(
                return_value=[Decimal("9007199254740993.01")]
            ),
        ),
    )
    event = AutomationDomainEvent(
        id=uuid4(),
        user_id="owner",
        event_type="ledger.transaction.created",
        source_ref="transaction:1",
        occurred_at=datetime(2026, 10, 22, tzinfo=UTC),
        payload={
            "ledger_id": str(uuid4()),
            "type": "expense",
            "source_account_id": "account-1",
            "amount": "72",
            "currency": "HKD",
            "date": "2026-10-17",
        },
    )
    relay = AutomationEventRelay(
        service=SimpleNamespace(),
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        worker_id="test",
    )
    enriched = await relay._reporting_event(event)
    assert enriched.payload["reporting_amount"] == "9007199254740993.01"
    assert enriched.payload["transaction_type"] == "expense"
    assert enriched.payload["account_id"] == "account-1"
    assert enriched.payload["date"] == "2026-10-17"
