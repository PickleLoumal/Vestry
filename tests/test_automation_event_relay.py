from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.automation import event_relay as relay_module
from vestry.automation.event_relay import AutomationEventRelay


@pytest.mark.asyncio
async def test_relay_releases_ledger_claim_before_cross_database_ingest(
    monkeypatch: pytest.MonkeyPatch,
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
        attempt_count=0,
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
        return []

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

    assert delivered == 1
    assert row.attempt_count == 1
    assert row.lease_owner == "relay-1"
    service.ingest_event.assert_awaited_once()
    assert sessions == []
