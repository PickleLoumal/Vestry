from __future__ import annotations

import os
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete

from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    JournalEntryModel,
    LedgerModel,
    TransactionModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.repositories.goal import LedgerGoalRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL Goal integration.",
)


@pytest.fixture(autouse=True)
async def _dispose_shared_engine_after_test():
    yield
    await close_ledger_engine()


async def test_goal_contribution_moves_real_money_without_double_counting() -> None:
    """HKD 3,000 leaves HSBC and becomes the Goal balance, not a second asset."""

    owner_user_id = f"goal-funding-integration-{uuid.uuid4().hex[:12]}"
    ledger_id = None

    with ledger_owner_scope(owner_user_id):
        try:
            ledger_id = await LedgerRepository(
                owner_user_id=owner_user_id
            ).ensure_primary_ledger()
            async with session_scope() as db:
                source = AccountModel(
                    ledger_id=ledger_id,
                    name="HSBC Savings integration",
                    type="asset",
                    subtype="savings",
                    currency="HKD",
                    opening_balance=Decimal("3000.00"),
                    # The opening snapshot is the prior day's closing balance;
                    # today's Goal transfer must therefore move that money.
                    opening_balance_as_of=date.today() - timedelta(days=1),
                )
                db.add(source)
                await db.flush()
                source_id = str(source.id)

            analytics = LedgerAnalyticsRepository(owner_user_id=owner_user_id)
            before = await analytics.get_net_worth()

            goals = LedgerGoalRepository(owner_user_id=owner_user_id)
            created = await goals.create(
                {
                    "kind": "savings",
                    "title": "Emergency reserve integration",
                    "template_id": "savings_goal",
                    "status": "active",
                    "priority": "standard",
                    "scope_type": "ledger",
                    "savings": {
                        "funding_mode": "virtual",
                        "currency": "HKD",
                    },
                }
            )
            result = await goals.contribute(
                created["id"],
                {
                    "source_account_id": source_id,
                    "amount": Decimal("3000.00"),
                    "idempotency_key": f"goal-integration-{uuid.uuid4()}",
                },
            )

            source_after = await LedgerAccountRepository(
                owner_user_id=owner_user_id
            ).get_account_by_id(source_id)
            goal_after = await goals.get_by_id(created["id"])
            after = await analytics.get_net_worth()

            assert result is not None
            assert result["transaction"]["source_account_id"] == source_id
            assert source_after is not None
            assert source_after["current_balance"] == 0.0
            assert goal_after is not None
            assert goal_after["savings"]["current_amount"] == 3000.0
            assert before["net_worth"] == 3000.0
            assert after["net_worth"] == before["net_worth"]
        finally:
            if ledger_id is not None:
                async with session_scope() as db:
                    await db.execute(
                        delete(TransactionModel).where(
                            TransactionModel.ledger_id == ledger_id
                        )
                    )
                    await db.execute(
                        delete(JournalEntryModel).where(
                            JournalEntryModel.ledger_id == ledger_id
                        )
                    )
                    await db.execute(
                        delete(LedgerModel).where(LedgerModel.id == ledger_id)
                    )
