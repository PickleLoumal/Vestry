from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as MARKET,
)
from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.application.services.reconciliation import AccountReconciliationService
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.db import (
    close_ledger_engine,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.models import AccountModel, CategoryModel, JournalEntryModel
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"),
    reason="Requires isolated PostgreSQL test DSN",
)


@pytest.fixture(autouse=True)
async def dispose_engine():
    yield
    await close_ledger_engine()


@asynccontextmanager
async def scenario():
    owner = f"installment-delete-{uuid4().hex}"
    with ledger_owner_scope(owner):
        async with session_scope() as session:
            try:
                with ledger_unit_of_work_scope(session):
                    ledger_id = await LedgerRepository(
                        owner_user_id=owner
                    ).ensure_primary_ledger()
                    account = AccountModel(
                        ledger_id=ledger_id,
                        name="Deletion test card",
                        type="liability",
                        currency="HKD",
                        opening_balance=Decimal("0"),
                        opening_balance_as_of=date(2020, 1, 1),
                    )
                    electronics = CategoryModel(ledger_id=ledger_id, name="Electronics", type="expense")
                    session.add_all([account, electronics])
                    await session.flush()
                    options = {
                        "ledger_id": str(ledger_id),
                        "owner_user_id": owner,
                        "market_data_provider": MARKET,
                    }
                    repo = LedgerInstallmentRepository(**options)
                    writer = LedgerTransactionModule(**options)
                    balances = AccountReconciliationService(**options)
                    source = await writer.create(
                        {
                            "type": "expense",
                            "amount": 300,
                            "currency": "HKD",
                            "source_account_id": str(account.id),
                            "description": "Original purchase",
                            "category_id": str(electronics.id),
                            "tags": ["Unexpected Expenses"],
                            "date": "2026-07-01",
                        }
                    )
                    source_id = source["transaction"]["id"]
                    plan = await InstallmentLifecycle(
                        repository=repo, market_data_provider=MARKET
                    ).create(
                        InstallmentCommand.from_mapping(
                            {
                                "name": "Laptop",
                                "amount_basis": "principal_total",
                                "amount": 300,
                                "fee_basis": "total",
                                "fee_amount": 30,
                                "currency": "HKD",
                                "frequency": "monthly",
                                "installments_total": 3,
                                "start_date": "2026-07-01",
                                "account_id": str(account.id),
                                "source_transaction_id": source_id,
                                "auto_post": True,
                                "idempotency_key": f"create-{uuid4()}",
                            }
                        )
                    )
                    paid = await repo.run_auto_post(as_of=date(2026, 7, 1))
                    assert paid["failure_count"] == 0
                    assert paid["posted_count"] == 1
                    yield session, repo, writer, balances, account, plan, source_id
            finally:
                await session.rollback()


@pytest.mark.parametrize("remove", [False, True])
async def test_delete_keeps_source_and_updates_balances_atomically(remove):
    async with scenario() as (
        session,
        repo,
        writer,
        balances,
        account,
        plan,
        source_id,
    ):
        before = await balances.get_target_balance_snapshot(account_id=str(account.id))
        preview = await repo.preview_delete(plan["id"])
        assert {item["kind"] for item in preview["transactions"]} == {
            "adjustment",
            "payment",
            "fee",
        }
        assert source_id not in {item["id"] for item in preview["transactions"]}
        assert not any(item["modified"] for item in preview["transactions"])
        result = await repo.delete(
            plan["id"],
            expected_snapshot=preview["snapshot"],
            delete_generated_transactions=remove,
        )
        assert result["deleted_transaction_count"] == (3 if remove else 0)
        assert await repo.get_by_id(plan["id"]) is None
        assert await writer.get(source_id) is not None
        for item in preview["transactions"]:
            assert (await writer.get(item["id"]) is None) == remove
            journal = await session.get(
                JournalEntryModel, UUID(item["journal_entry_id"])
            )
            assert journal.status == ("voided" if remove else "posted")
        after = await balances.get_target_balance_snapshot(account_id=str(account.id))
        assert Decimal(after.current_balance) == (
            Decimal("-300") if remove else Decimal(before.current_balance)
        )
        assert (await repo.run_auto_post(as_of=date(2026, 9, 1)))["posted_count"] == 0


async def test_new_automatic_payment_invalidates_confirmation():
    async with scenario() as (_, repo, writer, _, _, plan, source_id):
        preview = await repo.preview_delete(plan["id"])
        assert (await repo.run_auto_post(as_of=date(2026, 8, 1)))["posted_count"] == 1
        with pytest.raises(ValueError, match="changed"):
            await repo.delete(
                plan["id"],
                expected_snapshot=preview["snapshot"],
                delete_generated_transactions=True,
            )
        assert await repo.get_by_id(plan["id"]) is not None
        assert await writer.get(source_id) is not None
        assert all([await writer.get(item["id"]) for item in preview["transactions"]])


async def test_edited_transaction_is_flagged_and_requires_fresh_confirmation(
    monkeypatch,
):
    async with scenario() as (_, repo, writer, _, _, plan, _):
        preview = await repo.preview_delete(plan["id"])
        item = next(
            item for item in preview["transactions"] if item["kind"] == "payment"
        )
        # Emulate a historical authorized amendment. Ordinary transaction edits
        # remain protected by the domain guard in production.
        monkeypatch.setattr(
            writer, "_assert_transaction_user_revisable", AsyncMock(return_value=None)
        )
        await writer.revise(item["id"], {"description": "Edited payment"})
        with pytest.raises(ValueError, match="changed"):
            await repo.delete(
                plan["id"],
                expected_snapshot=preview["snapshot"],
                delete_generated_transactions=True,
            )
        fresh = await repo.preview_delete(plan["id"])
        changed = next(
            entry for entry in fresh["transactions"] if entry["id"] == item["id"]
        )
        assert changed["modified"] is True
        assert changed["description"] == "Edited payment"
        await repo.delete(
            plan["id"],
            expected_snapshot=fresh["snapshot"],
            delete_generated_transactions=True,
        )
        assert await writer.get(item["id"]) is None


async def test_failed_second_void_rolls_back_first_and_preserves_plan(monkeypatch):
    async with scenario() as (session, repo, writer, _, _, plan, _):
        preview = await repo.preview_delete(plan["id"])
        original = writer._void_in_session
        calls = 0

        async def fail_second(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise ValueError("Injected write failure")
            return await original(**kwargs)

        monkeypatch.setattr(repo, "_get_transaction_module", lambda: writer)
        monkeypatch.setattr(writer, "_void_in_session", fail_second)
        with pytest.raises(ValueError, match="Injected"):
            async with session.begin_nested():
                await repo.delete(
                    plan["id"],
                    expected_snapshot=preview["snapshot"],
                    delete_generated_transactions=True,
                )
        assert calls == 2
        assert await repo.get_by_id(plan["id"]) is not None
        assert all([await writer.get(item["id"]) for item in preview["transactions"]])


async def test_wrong_ledger_and_unrelated_transactions_are_not_deletable():
    async with scenario() as (session, repo, writer, _, _, plan, source_id):
        other = LedgerInstallmentRepository(
            owner_user_id=f"other-{uuid4()}", market_data_provider=MARKET
        )
        # A mismatched ledger must not reveal the plan even with a known ID.
        assert await other.preview_delete(plan["id"]) is None
        source = await writer.get(source_id)
        with pytest.raises(ValueError, match="original purchase"):
            await writer.void_installment_transactions(
                installment_id=plan["id"],
                expected_revisions={
                    source_id: source["transaction"]["journal_entry_id"]
                },
                session=session,
                ledger_id=UUID(plan["ledger_id"])
                if "ledger_id" in plan
                else UUID(repo._ledger_id),
            )
        assert await writer.get(source_id) is not None


@pytest.mark.parametrize("status", ["completed", "cancelled", "needs_repair"])
async def test_deletion_is_available_for_every_plan_status(status):
    from vestry.ledger.models import InstallmentModel

    async with scenario() as (session, repo, _, _, _, plan, _):
        if status == "completed":
            await repo.run_auto_post(as_of=date(2026, 9, 1))
        row = await session.get(InstallmentModel, UUID(plan["id"]))
        row.status = status
        row.next_due_date = date(2026, 8, 1) if status == "needs_repair" else None
        await session.flush()
        preview = await repo.preview_delete(plan["id"])
        assert await repo.delete(plan["id"], expected_snapshot=preview["snapshot"])
        assert await repo.preview_delete(plan["id"]) is None


async def test_delete_without_generated_transactions():
    async with scenario() as (_, repo, _, _, account, _, _):
        plan = await InstallmentLifecycle(
            repository=repo, market_data_provider=MARKET
        ).create(
            InstallmentCommand.from_mapping(
                {
                    "name": "Unposted",
                    "frequency": "monthly",
                    "amount_basis": "principal_total",
                    "amount": 300,
                    "fee_basis": "none",
                    "currency": "HKD",
                    "installments_total": 3,
                    "start_date": "2027-01-01",
                    "account_id": str(account.id),
                    "idempotency_key": f"unposted-{uuid4()}",
                    "create_adjustment_transaction": False,
                }
            )
        )
        preview = await repo.preview_delete(plan["id"])
        assert preview["transactions"] == []
        result = await repo.delete(
            plan["id"],
            expected_snapshot=preview["snapshot"],
            delete_generated_transactions=True,
        )
        assert result == {"success": True, "deleted_transaction_count": 0}


async def test_deletion_serializes_with_auto_post_and_manual_payment(monkeypatch):
    import asyncio

    from sqlalchemy import delete

    from vestry.ledger.maintenance import purge_ledger_contents
    from vestry.ledger.models import LedgerModel

    async with scenario() as (session, repo, writer, _, _, plan, _):
        await session.commit()  # Make setup visible to independent connections.
    owner = repo._owner_user_id
    ledger_id = UUID(repo._ledger_id)
    entered = asyncio.Event()
    resume = asyncio.Event()
    original = writer.void_installment_transactions

    async def pause_under_lock(**kwargs):
        entered.set()
        await asyncio.wait_for(resume.wait(), timeout=10)
        return await original(**kwargs)

    monkeypatch.setattr(repo, "_get_transaction_module", lambda: writer)
    monkeypatch.setattr(writer, "void_installment_transactions", pause_under_lock)
    tasks = []
    with ledger_owner_scope(owner):
        try:
            preview = await repo.preview_delete(plan["id"])
            deletion = asyncio.create_task(
                repo.delete(
                    plan["id"],
                    expected_snapshot=preview["snapshot"],
                    delete_generated_transactions=True,
                )
            )
            tasks.append(deletion)
            await asyncio.wait_for(entered.wait(), timeout=10)
            automatic = await asyncio.wait_for(
                repo.run_auto_post(as_of=date(2026, 8, 1)), timeout=5
            )
            assert automatic["posted_count"] == 0
            manual = asyncio.create_task(
                repo.pay(
                    plan["id"],
                    expected_payment_number=2,
                    idempotency_key=f"concurrent-{uuid4()}",
                    payment_date=date(2026, 8, 1),
                )
            )
            tasks.append(manual)
            resume.set()
            assert (await asyncio.wait_for(deletion, timeout=10))["success"]
            assert await asyncio.wait_for(manual, timeout=10) is None
            assert await repo.get_by_id(plan["id"]) is None
        finally:
            resume.set()
            await asyncio.gather(*tasks, return_exceptions=True)
            async with session_scope() as session:
                await purge_ledger_contents(
                    session, ledger_id=ledger_id, owner_user_id=owner
                )
                await session.execute(
                    delete(LedgerModel).where(LedgerModel.id == ledger_id)
                )


async def test_plan_edit_invalidates_compact_confirmation():
    async with scenario() as (_, repo, _, _, _, plan, _):
        preview = await repo.preview_delete(plan["id"])
        await repo.update(plan["id"], name="Renamed plan")
        with pytest.raises(ValueError, match="changed"):
            await repo.delete(plan["id"], expected_snapshot=preview["snapshot"])
        assert (await repo.get_by_id(plan["id"]))["name"] == "Renamed plan"


async def test_workflow_rejects_an_unrelated_transaction():
    async with scenario() as (session, repo, writer, _, account, plan, source_id):
        source = await writer.get(source_id)
        unrelated = (
            await writer.create(
                {
                    "type": "expense",
                    "amount": 15,
                    "currency": "HKD",
                    "source_account_id": str(account.id),
                    "date": "2026-07-02",
                    "description": "Unrelated purchase",
                    "category_id": source["transaction"]["category_id"],
                    "tags": ["Daily Expenses"],
                }
            )
        )["transaction"]
        with pytest.raises(ValueError, match="not generated"):
            await writer.void_installment_transactions(
                installment_id=plan["id"],
                expected_revisions={unrelated["id"]: unrelated["journal_entry_id"]},
                session=session,
                ledger_id=UUID(repo._ledger_id),
            )
        assert await writer.get(unrelated["id"]) is not None


async def test_ordinary_transaction_delete_still_requires_installment_workflow():
    async with scenario() as (_, repo, writer, _, _, plan, _):
        preview = await repo.preview_delete(plan["id"])
        for transaction in preview["transactions"]:
            with pytest.raises(ValueError, match="managed by a domain workflow"):
                await writer.void(transaction["id"])
