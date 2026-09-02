from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.mission import ledger_invalidation_projector as projector_module
from vestry.mission.ledger_invalidation_projector import (
    LedgerMissionInvalidationProjector,
)


@pytest.mark.asyncio
async def test_projector_releases_claim_and_acks_with_the_claim_lease(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = datetime(2026, 8, 27, 4, 0, tzinfo=UTC)
    row = SimpleNamespace(
        id=uuid4(),
        user_id="user-1",
        ledger_id=uuid4(),
        frontier_revision=12,
        occurred_at=now,
        payload={
            "schema_version": 1,
            "changed_sources": {"transactions": {"all_records": True}},
        },
        delivered_at=None,
        attempt_count=0,
        lease_owner=None,
        lease_id=None,
        lease_expires_at=None,
        created_at=now,
    )
    ledger_transaction_active = False
    claim_statements: list[object] = []
    ack_statements: list[object] = []

    class ClaimSession:
        async def scalars(self, statement):
            claim_statements.append(statement)
            return [row]

        async def flush(self) -> None:
            return None

    class AckSession:
        async def execute(self, statement):
            ack_statements.append(statement)
            return SimpleNamespace(rowcount=1)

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

    consumer = SimpleNamespace(ingest_ledger_invalidation=AsyncMock())

    async def ingest(_event) -> None:
        assert ledger_transaction_active is False

    consumer.ingest_ledger_invalidation.side_effect = ingest
    monkeypatch.setattr(projector_module, "session_scope", fake_session_scope)

    acknowledged = await LedgerMissionInvalidationProjector(
        consumer=consumer,
        consumer_id="invalidation-projector-1",
        clock=lambda: now,
    ).run_once()

    assert acknowledged == 1
    assert row.attempt_count == 1
    assert row.lease_owner == "invalidation-projector-1"
    assert row.lease_id is not None
    consumer.ingest_ledger_invalidation.assert_awaited_once()
    assert "NOT (EXISTS" in str(claim_statements[0])
    assert "lease_owner" in str(ack_statements[0])
    assert "lease_id" in str(ack_statements[0])
    assert sessions == []
