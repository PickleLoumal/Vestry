from __future__ import annotations

import asyncio
import os
import uuid
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.reconciliation import (
    AccountReconciliationService,
    ReconciliationIdempotencyConflictError,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.db import (
    close_ledger_engine,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    JournalEntryModel,
    LedgerModel,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Set VESTRY_TEST_POSTGRES_DSN to run PostgreSQL reconciliation tests.",
)
card_case = _card_case


@pytest.fixture(autouse=True)
async def _dispose_shared_engine_after_test():
    yield
    await close_ledger_engine()


async def test_http_reconciles_only_the_named_account_in_its_currency(card_case):
    client = card_case["http"]
    account_id = card_case["cash"]
    url = f"/accounts/{account_id}/reconciliations/target-balance"
    target = "90071992547409.91"
    payload = {
        "target_balance": target,
        "expected_current_balance": "5000.00",
        "currency": "hkd",
        "idempotency_key": "target-account-001",
    }
    wrong_currency = await client.post(url, json={**payload, "currency": "USD"})
    assert wrong_currency.status_code == 400
    assert wrong_currency.json()["detail"] == "currency must match the account currency"

    response = await client.post(url, json=payload)
    assert response.status_code == 200, response.text
    receipt = response.json()["reconciliation"]
    assert (receipt["account_id"], receipt["currency"], receipt["balance_after"]) == (
        account_id,
        "HKD",
        target,
    )
    async with session_scope() as session:
        recorded = (
            await session.execute(
                select(
                    AccountReconciliationModel.account_id,
                    AccountReconciliationModel.currency,
                    AccountReconciliationModel.target_balance,
                ).where(AccountReconciliationModel.ledger_id == card_case["ledger"])
            )
        ).all()
    assert recorded == [(uuid.UUID(account_id), "HKD", Decimal(target))]


async def test_http_stale_balance_retry_posts_exactly_one_correction(card_case):
    account_id = uuid.UUID(card_case["cash"])
    balance = Decimal("90071992547409.91")
    async with session_scope() as session:
        cash = await session.get(AccountModel, account_id)
        cash.opening_balance = balance

    url = f"/accounts/{account_id}/reconciliations/target-balance"
    client = card_case["http"]
    payload = {
        "target_balance": "90071992547409.92",
        "currency": "HKD",
        "expected_current_balance": "5000.00",
        "idempotency_key": "old-snapshot",
    }
    stale = await client.post(url, json=payload)
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail == {"error": "stale_balance", "current_balance": str(balance)}

    preview = await client.post(
        f"/accounts/{account_id}/reconciliations/preview",
        json={"target_balance": payload["target_balance"]},
    )
    assert preview.status_code == 200
    refreshed = preview.json()
    assert Decimal(refreshed["current_balance"]) == Decimal(detail["current_balance"])
    assert refreshed["amount"] == "0.01"
    payload["expected_current_balance"] = refreshed["current_balance"]
    payload["idempotency_key"] = "refreshed-snapshot"
    success = await client.post(url, json=payload)
    replay = await client.post(url, json=payload)
    assert success.status_code == replay.status_code == 200
    receipt = success.json()["reconciliation"]
    assert receipt["balance_before"] == str(balance)
    assert receipt["difference_amount"] == "0.01"
    assert receipt["balance_after"] == payload["target_balance"]
    assert replay.json() == {"reconciliation": receipt, "idempotent_retry": True}
    async with session_scope() as session:
        records = await session.scalars(
            select(AccountReconciliationModel).where(
                AccountReconciliationModel.account_id == account_id
            )
        )
        (record,) = records.all()
        assert str(record.id) == receipt["id"]


@pytest.mark.parametrize("account_type", ["asset", "liability"])
@pytest.mark.parametrize("direction", [Decimal("1"), Decimal("-1")])
async def test_delete_reconciliation_reverses_only_its_balance_and_preserves_history(
    account_type: str,
    direction: Decimal,
) -> None:
    owner = f"reconciliation-delete-{uuid.uuid4().hex[:12]}"
    with ledger_owner_scope(owner):
        async with session_scope() as session:
            # Every row in this scenario is rolled back, including on failure.
            try:
                with ledger_unit_of_work_scope(session):
                    ledger_id = await LedgerRepository(
                        owner_user_id=owner
                    ).ensure_primary_ledger()
                    account = AccountModel(
                        ledger_id=ledger_id,
                        name="Reconciliation deletion test",
                        type=account_type,
                        currency="HKD",
                        opening_balance=Decimal("0"),
                        opening_balance_as_of=date(2020, 1, 1),
                    )
                    session.add(account)
                    await session.flush()
                    reconciliations = AccountReconciliationService(
                        ledger_id=str(ledger_id),
                        owner_user_id=owner,
                        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                    )
                    transactions = LedgerTransactionModule(
                        ledger_id=str(ledger_id),
                        owner_user_id=owner,
                        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                    )
                    request = {
                        "account_id": str(account.id),
                        "target_balance": str(100 * direction),
                        "currency": "HKD",
                        "expected_current_balance": "0.00",
                        "idempotency_key": f"delete-test-{uuid.uuid4()}",
                    }
                    first = await reconciliations.apply_target_balance(**request)
                    transaction_id = first["reconciliation"][
                        "correction_transaction_id"
                    ]
                    current = await transactions.get(transaction_id)
                    journal_id = current["transaction"]["journal_entry_id"]
                    second = await reconciliations.apply_target_balance(
                        **{
                            **request,
                            "target_balance": str(130 * direction),
                            "expected_current_balance": str(100 * direction),
                            "idempotency_key": f"delete-test-later-{uuid.uuid4()}",
                        }
                    )

                    with pytest.raises(ValueError, match="revision conflict"):
                        await transactions.void(
                            transaction_id, expected_journal_entry_id=str(uuid.uuid4())
                        )
                    assert await transactions.void(
                        transaction_id, expected_journal_entry_id=journal_id
                    )
                    assert await transactions.get(transaction_id) is None
                    assert await transactions.void(transaction_id) is False
                    snapshot = await reconciliations.get_target_balance_snapshot(
                        account_id=str(account.id)
                    )
                    assert Decimal(snapshot.current_balance) == 30 * direction
                    assert (
                        await transactions.get(
                            second["reconciliation"]["correction_transaction_id"]
                        )
                        is not None
                    )

                    journal = await session.get(
                        JournalEntryModel, uuid.UUID(journal_id)
                    )
                    assert journal.status == "voided"
                    assert journal.status_change_reason == "transaction_deleted"
                    replay = await reconciliations.apply_target_balance(**request)
                    assert replay["idempotent_retry"] is True
                    assert replay["reconciliation"]["status"] == "voided"
                    assert (
                        replay["reconciliation"]["correction_transaction_id"]
                        == transaction_id
                    )
                    snapshot = await reconciliations.get_target_balance_snapshot(
                        account_id=str(account.id)
                    )
                    assert Decimal(snapshot.current_balance) == 30 * direction
            finally:
                await session.rollback()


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
                    currency="HKD",
                    opening_balance=Decimal("0.00"),
                    opening_balance_as_of=date.today(),
                )
                second = AccountModel(
                    ledger_id=ledger_id,
                    name="Reconciliation race B",
                    type="asset",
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
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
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
