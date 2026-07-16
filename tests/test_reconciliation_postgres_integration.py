from __future__ import annotations

import asyncio
import os
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select

from vestry.application.services.reconciliation import (
    AccountReconciliationService,
    ReconciliationIdempotencyConflictError,
)
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    LedgerModel,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL reconciliation tests.",
)


@pytest.fixture(autouse=True)
async def _dispose_shared_engine_after_test():
    yield
    await close_ledger_engine()


async def test_concurrent_ledger_key_race_replays_or_conflicts_without_500() -> None:
    owner_user_id = f"reconciliation-integration-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as session:
                first = AccountModel(
                    ledger_id=ledger_id,
                    name="Reconciliation race A",
                    type="asset",
                    subtype="checking",
                    currency="HKD",
                    opening_balance=Decimal("0.00"),
                    opening_balance_as_of=date.today(),
                )
                second = AccountModel(
                    ledger_id=ledger_id,
                    name="Reconciliation race B",
                    type="asset",
                    subtype="checking",
                    currency="HKD",
                    opening_balance=Decimal("0.00"),
                    opening_balance_as_of=date.today(),
                )
                session.add_all([first, second])
                await session.flush()
                account_ids = (str(first.id), str(second.id))

            shared_key = f"reconcile-race-{uuid.uuid4()}"

            async def _reconcile(account_id: str):
                return await AccountReconciliationService(
                    ledger_id=str(ledger_id),
                    owner_user_id=owner_user_id,
                ).apply_target_balance(
                    account_id=account_id,
                    target_balance="0.00",
                    currency="HKD",
                    expected_current_balance="0.00",
                    idempotency_key=shared_key,
                    notes="Concurrent canonical request",
                )

            outcomes = await asyncio.gather(
                *(_reconcile(account_id) for account_id in account_ids),
                return_exceptions=True,
            )

            successes = [result for result in outcomes if isinstance(result, dict)]
            conflicts = [
                result
                for result in outcomes
                if isinstance(result, ReconciliationIdempotencyConflictError)
            ]
            assert len(successes) == 1
            assert len(conflicts) == 1

            winner = successes[0]
            replay = await _reconcile(winner["reconciliation"]["account_id"])
            assert replay["idempotent_retry"] is True
            assert replay["reconciliation"]["id"] == winner["reconciliation"]["id"]

            async with session_scope() as session:
                count = await session.scalar(
                    select(func.count(AccountReconciliationModel.id)).where(
                        AccountReconciliationModel.ledger_id == ledger_id,
                        AccountReconciliationModel.idempotency_key == shared_key,
                    )
                )
            assert count == 1
        finally:
            if ledger_id is not None:
                async with session_scope() as session:
                    await session.execute(
                        delete(LedgerModel).where(LedgerModel.id == ledger_id)
                    )
