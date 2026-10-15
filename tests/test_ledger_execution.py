"""Focused PostgreSQL checks for coding-runtime canonical operations."""

import os
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.ledger_execution import LedgerExecutionService
from vestry.application.services.reconciliation import (
    ReconciliationError,
    ReconciliationIdempotencyConflictError,
)
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.maintenance import purge_ledger_contents
from vestry.ledger.models import (
    AccountModel,
    AccountReconciliationModel,
    CategoryModel,
    LedgerModel,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.services.account_balance import compute_account_balances
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies.providers import _ledger_execution_row_models


@pytest.fixture
async def execution(monkeypatch):
    dsn = os.getenv("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    from vestry.config import settings

    await close_ledger_engine()
    monkeypatch.setattr(settings, "ledger_db_mode", "custom")
    monkeypatch.setattr(settings, "ledger_db_dsn_override", dsn)
    owner = "coding-test-" + uuid4().hex
    with ledger_owner_scope(owner):
        ledger_id = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
        try:
            yield (
                LedgerExecutionService(
                    market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
                    row_models=_ledger_execution_row_models(),
                ),
                str(ledger_id),
            )
        finally:
            async with session_scope() as session:
                await purge_ledger_contents(
                    session, ledger_id=ledger_id, owner_user_id=owner
                )
                await session.execute(
                    delete(LedgerModel).where(LedgerModel.id == ledger_id)
                )
            await close_ledger_engine()


async def test_creation_batch_rolls_back_if_a_later_account_is_invalid(execution):
    service, ledger_id = execution
    with pytest.raises(ValueError):
        await service.execute(
            {
                "operation": "create_accounts",
                "ledger_id": ledger_id,
                "rows": [
                    {"name": "Wallet", "currency_code": "HKD"},
                    {
                        "name": "Broken",
                        "currency_code": "JPY",
                        "opening_balance": "0.1",
                    },
                ],
            }
        )
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountModel)
                .where(AccountModel.ledger_id == ledger_id)
            )
            == 0
        )


async def test_parent_categories_and_dated_reconciliation_preserve_history(execution):
    service, ledger_id = execution

    async def call(operation, rows):
        return (
            await service.execute(
                {"operation": operation, "ledger_id": ledger_id, "rows": rows}
            )
        )["rows"]

    (account,) = await call(
        "create_accounts",
        [
            {
                "name": "Wallet",
                "currency_code": "HKD",
                "opening_balance": "100",
                "opening_balance_as_of": "2025-12-31",
            }
        ],
    )
    (parent,) = await call("create_categories", [{"name": "Shopping"}])
    await call("create_categories", [{"name": "Clothes", "parent_id": parent["id"]}])
    (transaction,) = await call(
        "create_transactions",
        [
            {
                "type": "expense",
                "source_account_id": account["id"],
                "category_id": parent["id"],
                "amount": "20",
                "currency": "HKD",
                "date": "2026-01-10",
            }
        ],
    )
    assert transaction["category_id"] == parent["id"]
    command = {
        "account_id": account["id"],
        "target_balance": "0",
        "currency": "HKD",
        "date": "2026-10-14",
        "idempotency_key": "balance-test-command",
    }
    (correction,) = await call("reconcile_balances", [command])
    (replay,) = await call("reconcile_balances", [command])
    assert Decimal(correction["balance_before"]) == Decimal("80")
    assert Decimal(correction["balance_after"]) == Decimal("0")
    assert correction["correction_transaction_id"]
    assert replay["id"] == correction["id"] and replay["idempotent_retry"]
    with pytest.raises(ReconciliationIdempotencyConflictError):
        await call("reconcile_balances", [{**command, "target_balance": "1"}])
    async with session_scope() as session:
        accounts = list(
            (
                await session.scalars(
                    select(AccountModel).where(
                        AccountModel.ledger_id == ledger_id,
                        AccountModel.is_system.is_(False),
                    )
                )
            ).all()
        )
        assert accounts[0].opening_balance == Decimal("100")
        assert accounts[0].opening_balance_as_of == date(2025, 12, 31)
        before = await compute_account_balances(
            session=session,
            ledger_id=accounts[0].ledger_id,
            accounts=accounts,
            as_of=date(2026, 7, 12),
        )
        after = await compute_account_balances(
            session=session,
            ledger_id=accounts[0].ledger_id,
            accounts=accounts,
            as_of=date(2026, 10, 14),
        )
        assert before[accounts[0].id] == Decimal("80")
        assert after[accounts[0].id] == 0
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountReconciliationModel)
                .where(AccountReconciliationModel.ledger_id == ledger_id)
            )
            == 1
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(CategoryModel)
                .where(CategoryModel.ledger_id == ledger_id)
            )
            == 2
        )


async def test_reconciliation_batch_failure_rolls_back_earlier_corrections(execution):
    service, ledger_id = execution
    response = await service.execute(
        {
            "operation": "create_accounts",
            "ledger_id": ledger_id,
            "rows": [
                {
                    "name": "Wallet",
                    "currency_code": "HKD",
                    "opening_balance": "100",
                    "opening_balance_as_of": "2025-12-31",
                }
            ],
        }
    )
    (account,) = response["rows"]
    good = {
        "account_id": account["id"],
        "target_balance": "0",
        "currency": "HKD",
        "date": "2026-10-14",
        "idempotency_key": "atomic-correction-first",
    }
    with pytest.raises(ReconciliationError, match="currency must match"):
        await service.execute(
            {
                "operation": "reconcile_balances",
                "ledger_id": ledger_id,
                "rows": [
                    good,
                    {
                        **good,
                        "currency": "USD",
                        "idempotency_key": "atomic-correction-second",
                    },
                ],
            }
        )
    async with session_scope() as session:
        accounts = list(
            (
                await session.scalars(
                    select(AccountModel).where(
                        AccountModel.ledger_id == ledger_id,
                        AccountModel.is_system.is_(False),
                    )
                )
            ).all()
        )
        balances = await compute_account_balances(
            session=session,
            ledger_id=accounts[0].ledger_id,
            accounts=accounts,
            as_of=date(2026, 10, 14),
        )
        assert balances[accounts[0].id] == Decimal("100")
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountReconciliationModel)
                .where(AccountReconciliationModel.ledger_id == ledger_id)
            )
            == 0
        )


async def test_transfer_sources_are_atomic_and_retry_safe(execution):
    from sqlalchemy.exc import IntegrityError

    from vestry.ledger.models import (
        TransactionAggregateModel,
        TransactionSourceIdentityModel,
    )

    service, ledger_id = execution
    accounts = (
        await service.execute(
            {
                "operation": "create_accounts",
                "ledger_id": ledger_id,
                "rows": [
                    {"name": "Source", "currency_code": "HKD"},
                    {"name": "Destination", "currency_code": "HKD"},
                ],
            }
        )
    )["rows"]
    transfer = {
        "type": "transfer",
        "source_account_id": accounts[0]["id"],
        "destination_account_id": accounts[1]["id"],
        "amount": "12.50",
        "currency": "HKD",
        "date": "2026-01-10",
        "description": "Transfer",
        "import_source": {
            "provider": "bank",
            "external_id": "debit-1",
            "destination_external_id": "credit-1",
        },
    }
    request = {
        "operation": "create_transactions",
        "ledger_id": ledger_id,
        "rows": [transfer],
    }
    first = await service.execute(request)
    replay = await service.execute(request)
    assert first["rows"][0]["transaction_id"] == replay["rows"][0]["transaction_id"]
    assert replay["ledger_state"]["source_record_count"] == 2
    assert replay["ledger_state"]["imported_transaction_count"] == 1
    with pytest.raises(ValueError, match="different payload"):
        await service.execute(
            {
                **request,
                "rows": [
                    {
                        **transfer,
                        "import_source": {
                            **transfer["import_source"],
                            "destination_external_id": "changed",
                        },
                    }
                ],
            }
        )
    with pytest.raises(IntegrityError):
        await service.execute(
            {
                **request,
                "rows": [
                    {
                        **transfer,
                        "import_source": {
                            "provider": "bank",
                            "external_id": "fresh-out",
                            "destination_external_id": "fresh-in",
                        },
                    },
                    {
                        **transfer,
                        "import_source": {
                            "provider": "bank",
                            "external_id": "conflicting-out",
                            "destination_external_id": "credit-1",
                        },
                    },
                ],
            }
        )
    async with session_scope() as session:
        identities = list(
            (
                await session.scalars(
                    select(TransactionSourceIdentityModel).where(
                        TransactionSourceIdentityModel.ledger_id == ledger_id
                    )
                )
            ).all()
        )
        assert {
            (str(x.source_account_id), x.external_id, x.is_primary) for x in identities
        } == {
            (accounts[0]["id"], "debit-1", True),
            (accounts[1]["id"], "credit-1", False),
        }
        assert (
            await session.scalar(
                select(func.count())
                .select_from(TransactionAggregateModel)
                .where(TransactionAggregateModel.ledger_id == ledger_id)
            )
            == 1
        )


async def test_signed_correction_owns_contra_and_final_statistics(execution):
    from vestry.ledger.models import TransactionSourceIdentityModel

    service, ledger_id = execution
    created = await service.execute(
        {
            "operation": "create_accounts",
            "ledger_id": ledger_id,
            "rows": [{"name": "Wallet", "currency_code": "HKD"}],
        }
    )
    account = created["rows"][0]
    assert created["ledger_state"]["system_account_count"] == 0
    correction = {
        "account_id": account["id"],
        "difference_amount": "12.50",
        "currency": "HKD",
        "date": "2026-01-10",
        "idempotency_key": "signed-correction-1",
        "import_source": {
            "provider": "bank",
            "external_id": "balance-1",
            "record_kind": "balance_adjustment",
        },
    }
    written = await service.execute(
        {"operation": "correct_balances", "ledger_id": ledger_id, "rows": [correction]}
    )
    assert Decimal(written["rows"][0]["balance_after"]) == Decimal("12.50")
    assert written["ledger_state"]["system_account_count"] == 1
    async with session_scope() as session:
        identity = await session.scalar(
            select(TransactionSourceIdentityModel).where(
                TransactionSourceIdentityModel.ledger_id == ledger_id
            )
        )
        assert str(identity.source_account_id) == account["id"]
        assert identity.external_id == "balance-1"
    final = await service.execute(
        {
            "operation": "reconcile_balances",
            "ledger_id": ledger_id,
            "rows": [
                {
                    "account_id": account["id"],
                    "target_balance": "0",
                    "currency": "HKD",
                    "date": "2026-10-14",
                    "idempotency_key": "final-balance-1",
                }
            ],
        }
    )
    assert final["ledger_state"]["user_account_count"] == 1
    assert final["ledger_state"]["system_account_count"] == 1
    assert final["ledger_state"]["balance_correction_count"] == 1
    assert final["ledger_state"]["target_reconciliation_count"] == 1
    assert final["ledger_state"]["nonzero_reconciled_account_count"] == 0
    replayed = await service.execute(
        {"operation": "correct_balances", "ledger_id": ledger_id, "rows": [correction]}
    )
    # An idempotency receipt describes its original write; final statistics
    # describe the current ledger, even after a later calibration.
    assert Decimal(replayed["rows"][0]["balance_after"]) == Decimal("12.50")
    assert replayed["ledger_state"]["nonzero_reconciled_account_count"] == 0
    with pytest.raises(ReconciliationIdempotencyConflictError):
        await service.execute(
            {
                "operation": "correct_balances",
                "ledger_id": ledger_id,
                "rows": [
                    {
                        **correction,
                        "import_source": {
                            **correction["import_source"],
                            "external_id": "changed-source",
                        },
                    }
                ],
            }
        )


async def test_describe_and_invalid_fields_do_not_open_a_database(monkeypatch):
    def forbidden():
        raise AssertionError(
            "Contract discovery/invalid commands must not access the database"
        )

    monkeypatch.setattr(
        "vestry.application.services.ledger_execution.session_scope", forbidden
    )
    service = LedgerExecutionService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        row_models=_ledger_execution_row_models(),
    )
    contract = await service.execute({"operation": "describe"})
    transactions = contract["operations"]["create_transactions"]
    assert {
        "settled_amount",
        "settled_currency",
        "executed_fx_rate",
        "import_source",
    } <= transactions["properties"].keys()
    assert (
        "destination_external_id"
        in transactions["$defs"]["TransactionImportSource"]["properties"]
    )
    assert contract["operations"]["create_accounts"]["properties"]["account_type"][
        "enum"
    ] == ["asset", "liability", "credit_card"]
    assert (
        "difference_amount" in contract["operations"]["correct_balances"]["properties"]
    )
    assert contract["currency_minor_units"]["JPY"] == 0
    assert "Fixed Expenses" in contract["business_tags"]
    with pytest.raises(ValueError, match=r"rows\.0"):
        await service.execute(
            {
                "operation": "create_transactions",
                "ledger_id": "unused",
                "rows": [
                    {
                        "type": "expense",
                        "source_account_id": "account",
                        "amount": "1",
                        "unknown_field": True,
                    }
                ],
            }
        )
