from __future__ import annotations

import os
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from sqlalchemy import select

from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.db import (
    close_ledger_engine,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.models import AccountModel, SubscriptionOccurrenceBindingModel
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run subscription deletion tests.",
)


async def test_deleting_subscription_charge_preserves_schedule_without_reposting() -> (
    None
):
    owner = f"subscription-delete-{uuid4().hex[:12]}"
    try:
        with ledger_owner_scope(owner):
            async with session_scope() as session:
                try:
                    with ledger_unit_of_work_scope(session):
                        ledger_id = await LedgerRepository(
                            owner_user_id=owner
                        ).ensure_primary_ledger()
                        account = AccountModel(
                            ledger_id=ledger_id,
                            name="Subscription deletion test",
                            type="asset",
                            currency="HKD",
                            opening_balance=Decimal("0"),
                            opening_balance_as_of=date(2020, 1, 1),
                        )
                        session.add(account)
                        await session.flush()
                        subscriptions = LedgerSubscriptionRepository(
                            ledger_id=str(ledger_id), owner_user_id=owner,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
                        )
                        transactions = LedgerTransactionModule(
                            ledger_id=str(ledger_id), owner_user_id=owner,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
                        )
                        balances = AccountReconciliationService(
                            ledger_id=str(ledger_id), owner_user_id=owner,
                            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
                        )
                        subscription = await subscriptions.create(
                            name="Monthly test",
                            amount=Decimal("10"),
                            currency="HKD",
                            schedule={
                                "frequency": "monthly",
                                "subscription_date": "2026-07-01",
                                "timezone": "Asia/Hong_Kong",
                            },
                            category_id=None,
                            account_id=str(account.id),
                            as_of=date(2026, 7, 1),
                            auto_post=True,
                        )
                        posted = await subscriptions.run_auto_post(
                            as_of=date(2026, 7, 1)
                        )
                        assert posted["failure_count"] == 0
                        assert posted["posted_count"] == 1
                        transaction_id = posted["posted"][0]["transaction_id"]
                        current = await transactions.get(transaction_id)
                        snapshot = await balances.get_target_balance_snapshot(
                            account_id=str(account.id)
                        )
                        assert Decimal(snapshot.current_balance) == Decimal("-10")

                        assert await transactions.void(
                            transaction_id,
                            expected_journal_entry_id=current["transaction"][
                                "journal_entry_id"
                            ],
                        )
                        assert await transactions.get(transaction_id) is None
                        snapshot = await balances.get_target_balance_snapshot(
                            account_id=str(account.id)
                        )
                        assert Decimal(snapshot.current_balance) == 0
                        binding = await session.scalar(
                            select(SubscriptionOccurrenceBindingModel).where(
                                SubscriptionOccurrenceBindingModel.transaction_id
                                == UUID(transaction_id),
                            )
                        )
                        assert str(binding.subscription_id) == subscription["id"]

                        retry = await subscriptions.run_auto_post(
                            as_of=date(2026, 7, 1)
                        )
                        assert retry["failure_count"] == 0
                        assert retry["posted_count"] == 0
                        next_month = await subscriptions.run_auto_post(
                            as_of=date(2026, 8, 1)
                        )
                        assert next_month["failure_count"] == 0
                        assert next_month["posted_count"] == 1
                        assert (
                            next_month["posted"][0]["transaction_id"] != transaction_id
                        )
                        snapshot = await balances.get_target_balance_snapshot(
                            account_id=str(account.id)
                        )
                        assert Decimal(snapshot.current_balance) == Decimal("-10")
                        assert await transactions.get(transaction_id) is None
                finally:
                    await session.rollback()
    finally:
        await close_ledger_engine()
