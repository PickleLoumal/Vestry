"""Deletion Undo against the real journal constraints and production HTTP routes."""

import asyncio
import os
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from tests.test_credit_card_lifecycle_postgres import (
    PROVIDER,
    TODAY,
    pay,
)
from tests.test_credit_card_lifecycle_postgres import (
    card_case as _card_case,
)
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.ledger.db import session_scope
from vestry.ledger.models import (
    AccountReconciliationModel,
    CreditCardStatementPaymentModel,
    FxExecutionContextModel,
    JournalEntryModel,
    PostingModel,
    SubscriptionOccurrenceBindingModel,
)
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository
from vestry.ledger.repositories.transaction import LedgerTransactionRepository

card_case = _card_case

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def delete(case, transaction):
    response = await case["http"].delete(
        f"/transactions/{transaction['id']}",
        params={"expected_journal_entry_id": transaction["journal_entry_id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["success"]


async def restore(case, transaction):
    return await case["http"].post(
        f"/transactions/{transaction['id']}/restore",
        json={"expected_journal_entry_id": transaction["journal_entry_id"]},
    )


async def test_payment_undo_restores_original_identity_balances_and_statement(
    card_case,
):
    c = card_case
    original = (await pay(c))["transaction"]
    await delete(c, original)
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 1000
    response = await restore(c, original)
    assert response.status_code == 200, response.text
    restored = response.json()["transaction"]
    assert restored["id"] == original["id"]
    assert restored["journal_entry_id"] != original["journal_entry_id"]
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 800
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 4800
    assert (await c["accounts"].get_account_by_id(c["card"]))["current_balance"] == -800
    async with session_scope() as db:
        binding = await db.scalar(
            select(CreditCardStatementPaymentModel).where(
                CreditCardStatementPaymentModel.transaction_id == UUID(original["id"])
            )
        )
        assert str(binding.statement_id) == c["statement"]
        old = await db.get(JournalEntryModel, UUID(original["journal_entry_id"]))
        assert old.status == "voided"
        assert old.status_change_reason == "transaction_deleted"


async def test_concurrent_undo_is_idempotent_and_rejects_later_deletion(
    card_case,
):
    c = card_case
    original = (await pay(c))["transaction"]
    await delete(c, original)
    responses = await asyncio.gather(restore(c, original), restore(c, original))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    restored = responses[0].json()["transaction"]
    assert (
        responses[1].json()["transaction"]["journal_entry_id"]
        == restored["journal_entry_id"]
    )
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 4800
    await delete(c, restored)
    stale = await restore(c, original)
    assert stale.status_code == 409, stale.text
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 5000
    assert (await restore(c, restored)).status_code == 200


@pytest.mark.parametrize("foreign", [False, True])
async def test_undo_preserves_exact_postings_metadata_and_frozen_fx(card_case, foreign):
    c = card_case
    payload = {
        "type": "expense",
        "source_account_id": c["cash"],
        "amount": "88.20",
        "currency": "HKD",
        "date": TODAY.isoformat(),
        "description": "Dinner",
        "category_id": c["expense_category"],
        "tags": ["Daily Expenses", "travel"],
        "exclude_from_budget": True,
    }
    if foreign:
        payload.update(
            {
                "entry_kind": "foreign_purchase",
                "original_amount": "1680",
                "original_currency": "JPY",
                "settled_amount": "88.20",
                "settled_currency": "HKD",
                "executed_fx_rate": "0.0525",
                "fx_rate_source": "statement",
                "fx_fee_amount": "2.50",
                "fx_fee_currency": "HKD",
            }
        )
    original = (await c["transactions"].create(payload))["transaction"]
    balance = (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"]
    await delete(c, original)
    response = await restore(c, original)
    assert response.status_code == 200, response.text
    restored = response.json()["transaction"]
    for field in (
        "id",
        "description",
        "amount",
        "currency",
        "date",
        "tags",
        "exclude_from_budget",
    ):
        assert restored[field] == original[field]
    assert (await c["accounts"].get_account_by_id(c["cash"]))[
        "current_balance"
    ] == balance
    async with session_scope() as db:
        for model, ignored in (
            (PostingModel, {"id", "journal_entry_id", "created_at"}),
            (FxExecutionContextModel, {"id", "journal_entry_id", "created_at"}),
        ):
            snapshots = []
            for transaction in (original, restored):
                rows = (
                    await db.scalars(
                        select(model).where(
                            model.journal_entry_id
                            == UUID(transaction["journal_entry_id"])
                        )
                    )
                ).all()
                snapshots.append(
                    sorted(
                        [
                            tuple(
                                str(getattr(row, col.name))
                                for col in model.__table__.columns
                                if col.name not in ignored
                            )
                            for row in rows
                        ]
                    )
                )
            assert snapshots[0] == snapshots[1]


async def test_undo_restores_reconciliation_status_and_balance(card_case):
    c = card_case
    reconciliations = AccountReconciliationService(
        owner_user_id=c["owner"], market_data_provider=PROVIDER
    )
    result = await reconciliations.apply_balance_correction(
        account_id=c["cash"],
        difference_amount="100",
        idempotency_key=str(uuid4()),
        transaction_date=TODAY.isoformat(),
        currency="HKD",
        trigger_source="manual",
    )
    reconciliation = result["reconciliation"]
    original = (
        await c["transactions"].get(reconciliation["correction_transaction_id"])
    )["transaction"]
    await delete(c, original)
    response = await restore(c, original)
    assert response.status_code == 200, response.text
    async with session_scope() as db:
        row = await db.get(AccountReconciliationModel, UUID(reconciliation["id"]))
        assert row.status == "posted"
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 5100


async def test_restore_rejects_wrong_ledger_and_wrong_revision(card_case):
    c = card_case
    original = (await pay(c))["transaction"]
    assert (await restore(c, original)).status_code == 409  # Still posted.
    await delete(c, original)
    with pytest.raises(ValueError, match="not found"):
        await c["transactions"].restore(
            original["id"],
            expected_journal_entry_id=original["journal_entry_id"],
            ledger_id=uuid4(),
        )
    wrong = {**original, "journal_entry_id": str(uuid4())}
    assert (await restore(c, wrong)).status_code == 409
    assert await c["transactions"].get(original["id"]) is None


async def test_subscription_undo_keeps_occurrence_and_does_not_repost(card_case):
    c = card_case
    subscriptions = LedgerSubscriptionRepository(
        owner_user_id=c["owner"],
        market_data_provider=PROVIDER,
    )
    subscription = await subscriptions.create(
        name="Monthly test",
        amount=Decimal("10"),
        currency="HKD",
        schedule={
            "frequency": "monthly",
            "subscription_date": TODAY.isoformat(),
            "timezone": "Asia/Hong_Kong",
        },
        category_id=None,
        account_id=c["cash"],
        as_of=TODAY,
        auto_post=True,
    )
    posted = await subscriptions.run_auto_post(as_of=TODAY)
    assert posted["posted_count"] == 1, posted
    original = (await c["transactions"].get(posted["posted"][0]["transaction_id"]))[
        "transaction"
    ]
    classified = {"category_id": c["expense_category"], "tags": ["Fixed Expenses", "music"]}
    original = (await c["transactions"].revise(original["id"], classified))["transaction"]
    for patch in ({"tags": ["music"]}, {"category_id": None}):
        with pytest.raises(ValueError, match="requires"):
            await c["transactions"].revise(original["id"], patch)
    await delete(c, original)
    response = await restore(c, original)
    assert response.status_code == 200, response.text
    restored = await LedgerTransactionRepository(
        owner_user_id=c["owner"],
        market_data_provider=PROVIDER,
    ).get_by_id(original["id"])
    assert restored.subscription_id == subscription["id"]
    assert (await subscriptions.run_auto_post(as_of=TODAY))["posted_count"] == 0
    async with session_scope() as db:
        bindings = (
            await db.scalars(
                select(SubscriptionOccurrenceBindingModel).where(
                    SubscriptionOccurrenceBindingModel.transaction_id
                    == UUID(original["id"])
                )
            )
        ).all()
        assert len(bindings) == 1
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 4990


@pytest.mark.parametrize("direction", ["expense", "income"])
async def test_sourced_balance_correction_keeps_its_economic_classification(card_case, direction):
    writer = card_case["transactions"]
    row = {
        "type": direction, "amount": "5", "description": "Balance correction",
        "date": TODAY.isoformat(), "source_account_id": card_case["cash"],
        "sources": [{"provider": "statement", "record_kind": "balance_adjustment", "external_id": "balance-1"}],
    }
    original = (await writer.create(row))["transaction"]
    tags = {"tags": ["statement"], "expected_journal_entry_id": original["journal_entry_id"]}
    revised = (await writer.revise(original["id"], tags))["transaction"]
    assert revised["tags"] == ["statement"]
    assert revised["category_id"] is None
    assert revised["exclude_from_budget"] and revised["exclude_from_ei"]
    for patch in ({"category_id": card_case[f"{direction}_category"]}, {"exclude_from_budget": False}, {"exclude_from_ei": False}):
        with pytest.raises(ValueError, match="Balance adjustments"):
            await writer.revision_snapshot(original["id"], revised["journal_entry_id"], patch)
        with pytest.raises(ValueError, match="Balance adjustments"):
            await writer.revise(original["id"], patch)
