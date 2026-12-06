"""One synthetic purchase through conversion, twelve statements and payments."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as MARKET,
)
from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.business_date import business_date_scope
from vestry.ledger.db import (
    close_ledger_engine,
    ledger_unit_of_work_scope,
    session_scope,
)
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CreditCardProfileModel,
    CurrentTransactionModel,
    InstallmentModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires disposable PostgreSQL"
)


@pytest.fixture(autouse=True)
async def dispose_engine():
    yield
    await close_ledger_engine()


@asynccontextmanager
async def purchase(*, commit=False, opening_balance=Decimal(0), statement_day=20):
    owner = f"conversion-test-{uuid4().hex}"
    with ledger_owner_scope(owner):
        async with session_scope() as session:
            try:
                with ledger_unit_of_work_scope(session):
                    ledger = await LedgerRepository(
                        owner_user_id=owner
                    ).ensure_primary_ledger()
                    card = AccountModel(
                        ledger_id=ledger,
                        name="Synthetic card",
                        type="credit_card",
                        currency="HKD",
                        opening_balance=opening_balance,
                        opening_balance_as_of=date(2026, 10, 1),
                        created_at=datetime(2026, 10, 1),
                    )
                    funds = AccountModel(
                        ledger_id=ledger,
                        name="Synthetic funds",
                        type="asset",
                        currency="HKD",
                        opening_balance=Decimal(10000),
                        opening_balance_as_of=date(2026, 10, 1),
                    )
                    electronics = CategoryModel(ledger_id=ledger, name="Electronics", type="expense")
                    session.add_all([card, funds, electronics])
                    await session.flush()
                    session.add(
                        CreditCardProfileModel(
                            account_id=card.id,
                            statement_day=statement_day,
                            payment_due_day=10,
                        )
                    )
                    await session.flush()
                    opts = {
                        "ledger_id": str(ledger),
                        "owner_user_id": owner,
                        "market_data_provider": MARKET,
                    }
                    writer = LedgerTransactionModule(**opts)
                    repo = LedgerInstallmentRepository(**opts)
                    source = await writer.create(
                        {
                            "type": "expense",
                            "amount": "3099",
                            "currency": "HKD",
                            "source_account_id": str(card.id),
                            "description": "Synthetic television",
                            "category_id": str(electronics.id),
                            "tags": ["Unexpected Expenses"],
                            "date": "2026-11-15",
                        }
                    )
                    payload = {
                        "name": "TV conversion",
                        "amount_basis": "principal_total",
                        "amount": "3099",
                        "fee_basis": "none",
                        "currency": "HKD",
                        "frequency": "monthly",
                        "installments_total": 12,
                        "start_date": "2026-12-15",
                        "adjustment_date": "2026-11-15",
                        "account_id": str(card.id),
                        "source_transaction_id": source["transaction"]["id"],
                        "auto_post": True,
                        "idempotency_key": f"convert-{uuid4().hex}",
                    }
                    if commit:
                        await session.commit()
                yield session, repo, writer, card, funds, payload
            finally:
                await session.rollback()


def lifecycle(repo):
    return InstallmentLifecycle(repository=repo, market_data_provider=MARKET)


async def test_conversion_preserves_prior_bill_due_through_payment_preview_and_commit():
    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.credit_card_payment import CreditCardPaymentService
    from vestry.application.services.vql import build_domain_engine

    async with purchase(opening_balance=Decimal("-7181.67"), statement_day=11) as (
        session,
        repo,
        _writer,
        card,
        funds,
        payload,
    ):
        with (
            ledger_unit_of_work_scope(session),
            business_date_scope(date(2026, 11, 17)),
        ):
            payload.update(adjustment_date="2026-11-17", start_date="2026-11-15")
            plan = await lifecycle(repo).create(
                InstallmentCommand.from_mapping(payload)
            )
            statements = CreditCardStatementRepository(
                ledger_id=str(card.ledger_id), owner_user_id=repo._owner_user_id
            )
            old = next(
                b
                for b in await statements.list_statements(str(card.id))
                if b["closing_date"] == "2026-11-11"
            )
            payments = CreditCardPaymentService(
                ledger_id=str(card.ledger_id),
                owner_user_id=repo._owner_user_id,
                market_data_provider=MARKET,
            )
            paid = await payments.pay_statement(
                account_id=str(card.id),
                statement_id=old["id"],
                funding_account_id=str(funds.id),
                mode="custom",
                custom_amount=Decimal(3000),
                payment_date=date(2026, 11, 14),
                idempotency_key=f"part-{uuid4().hex}",
            )
            old = paid["statement"]
            assert old["statement_balance"] == Decimal("7181.67")
            assert old["settled_amount"] == old["cash_paid_amount"] == Decimal(3000)
            assert old["remaining_due"] == Decimal("4181.67")
            assert old["spending_progress"]["cumulative_payments"][-1] == 3000
            assert (
                plan["adjustment_transaction_id"] not in old["credit_transaction_ids"]
            )
            result = await build_domain_engine(MARKET).execute(
                {
                    "queries": [
                        {
                            "name": "options",
                            "domain": "account",
                            "view": "payment_options",
                            "parameters": {"account_id": str(card.id)},
                        }
                    ],
                    "outputs": ["options"],
                }
            )
            options = scalar_datasets(result)["options"]["rows"]
            assert len(options) == 1
            assert Decimal(options[0]["remaining_due"]) == Decimal("4181.67")
            assert Decimal(options[0]["settled_amount"]) == Decimal(3000)
            preview = await payments.preview_payment(
                account_id=str(card.id),
                statement_id=old["id"],
                mode="full",
                funding_account_id=str(funds.id),
            )
            assert preview["payment_amount"] == "4181.67"
            final = await payments.pay_statement(
                account_id=str(card.id),
                statement_id=old["id"],
                mode="full",
                funding_account_id=str(funds.id),
                payment_date=date(2026, 11, 17),
                expected_snapshot_fingerprint=preview["snapshot_fingerprint"],
                approved_payment_amount=Decimal(preview["payment_amount"]),
                idempotency_key=f"full-{uuid4().hex}",
            )
            assert final["statement"]["remaining_due"] == 0
            assert final["statement"]["settled_amount"] == Decimal("7181.67")


@pytest.mark.parametrize("explicit_date", [True, False])
async def test_vql_positions_keep_converted_debt_before_first_installment(
    explicit_date,
):
    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.vql import build_domain_engine

    async with purchase() as (session, repo, _writer, card, _funds, payload):
        with ledger_unit_of_work_scope(session):
            await lifecycle(repo).create(InstallmentCommand.from_mapping(payload))
            engine = build_domain_engine(MARKET)
            for day, posted, pending, net_worth in (
                (date(2026, 11, 14), "0", "0", "10000"),
                (date(2026, 11, 15), "0", "3099", "6901"),
                (date(2026, 12, 14), "0", "3099", "6901"),
                (date(2026, 12, 15), "-258.25", "2840.75", "6901"),
            ):
                await repo.run_auto_post(as_of=day)
                with business_date_scope(day):
                    result = await engine.execute(
                        {
                            "queries": [
                                {
                                    "name": "accounts",
                                    "domain": "account",
                                    "parameters": {"as_of": day.isoformat()}
                                    if explicit_date
                                    else {},
                                },
                                {
                                    "name": "positions",
                                    "domain": "financial",
                                    "view": "positions",
                                    "parameters": {"as_of": day.isoformat()}
                                    if explicit_date
                                    else {},
                                },
                            ],
                            "outputs": ["accounts", "positions"],
                        }
                    )
                data = scalar_datasets(result)
                account = next(
                    r for r in data["accounts"]["rows"] if r["id"] == str(card.id)
                )
                assert Decimal(str(account["posted_balance"])) == Decimal(posted)
                assert Decimal(
                    str(account["installment_outstanding_amount"])
                ) == Decimal(pending)
                assert Decimal(str(account["current_balance"])) == Decimal(
                    posted
                ) - Decimal(pending)
                assert sum(
                    (
                        Decimal(str(p["net_worth_contribution"]))
                        for p in data["positions"]["rows"]
                    ),
                    Decimal(0),
                ) == Decimal(net_worth)


@pytest.mark.parametrize("first_month,conversion_day", [(11, 15), (12, 15), (12, 21)])
@pytest.mark.parametrize("entrypoint", ["lifecycle", "vql"])
async def test_conversion_and_all_twelve_statements(
    first_month, conversion_day, entrypoint
):
    async with purchase() as (session, repo, writer, card, funds, payload):
        with ledger_unit_of_work_scope(session):
            payload.update(
                start_date=f"2026-{first_month:02d}-15",
                adjustment_date=f"2026-11-{conversion_day}",
            )
            command = InstallmentCommand.from_mapping(payload)
            if entrypoint == "vql":
                from vestry.application.services.ledger_commands.context import (
                    command_request_scope,
                )
                from vestry.application.services.vql_commands import (
                    build_command_executor,
                )

                with command_request_scope(
                    session_id="conversion-test", actor=repo._owner_user_id
                ):
                    receipt = await build_command_executor(MARKET).execute(
                        {
                            "commands": [
                                {
                                    "domain": "installment",
                                    "action": "create",
                                    "parameters": {
                                        key: value
                                        for key, value in payload.items()
                                        if key != "idempotency_key"
                                    },
                                }
                            ]
                        }
                    )
                assert receipt["committed"] is True
                created = receipt["sources"][0]["data"]["results"][0]["result"]
                plan = await repo.get_by_id(created["id"])
                assert (
                    created["adjustment_transaction_id"]
                    == plan["adjustment_transaction_id"]
                )
                assert created["adjustment_date"] == payload["adjustment_date"]
            else:
                plan = await lifecycle(repo).create(command)
                assert await lifecycle(repo).create(command) == plan
            assert plan["exclude_from_budget"] and plan["exclude_from_ei"]
            assert plan["adjustment_date"] == payload["adjustment_date"]
            assert plan["adjustment_transaction_id"]
            assert await repo.get_by_id(plan["id"]) == plan
            statements = CreditCardStatementRepository(
                ledger_id=str(card.ledger_id), owner_user_id=repo._owner_user_id
            )
            accounts = LedgerAccountRepository(
                ledger_id=str(card.ledger_id),
                owner_user_id=repo._owner_user_id,
                market_data_provider=MARKET,
            )
            conversion_activity = await statements.list_statements(
                str(card.id), as_of=date.fromisoformat(payload["adjustment_date"])
            )
            credit_id = plan["adjustment_transaction_id"]
            credits = [
                bill
                for bill in conversion_activity
                if credit_id in bill["credit_transaction_ids"]
            ]
            assert len(credits) == 1
            assert abs(credits[0]["activity_amounts"][credit_id]) == Decimal("3099")
            assert (
                sum(
                    payload["source_transaction_id"] in bill["charge_transaction_ids"]
                    for bill in conversion_activity
                )
                == 1
            )
            if first_month == 12:
                november = await statements.list_statements(
                    str(card.id), as_of=date(2026, 11, 25)
                )
                bill = next(b for b in november if b["closing_date"] == "2026-11-20")
                assert Decimal(str(bill["statement_balance"])) == (
                    Decimal(0) if conversion_day == 15 else Decimal(3099)
                )
                assert Decimal(str(bill["remaining_due"])) == 0
            for number in range(1, 13):
                month_index = first_month - 1 + number - 1
                year, month = 2026 + month_index // 12, month_index % 12 + 1
                due = date(year, month, 15)
                closed = date(year, month, 20)
                posted = await repo.run_auto_post(as_of=due)
                assert posted["posted_count"] == 1 and posted["failure_count"] == 0
                assert (await repo.run_auto_post(as_of=due))["posted_count"] == 0
                with business_date_scope(due):
                    account = await accounts.get_account_by_id(str(card.id))
                assert account["credit_card"]["next_statement_amount"] == Decimal(
                    "258.25"
                )
                bills = await statements.list_statements(str(card.id), as_of=closed)
                bill = next(b for b in bills if b["closing_date"] == closed.isoformat())
                assert Decimal(str(bill["statement_balance"])) == Decimal("258.25")
                assert Decimal(str(bill["remaining_due"])) == Decimal("258.25")
                plan = await repo.get_by_id(plan["id"])
                assert (
                    plan["remaining_amount"]
                    == Decimal(3099) - Decimal("258.25") * number
                )
                assert len(bill["charge_transaction_ids"]) == (
                    2 if first_month == 11 and number == 1 else 1
                )
                assert plan["first_payment_transaction_id"]
                first = await writer.get(plan["first_payment_transaction_id"])
                assert Decimal(str(first["transaction"]["amount"])) == Decimal("258.25")
                if number == 1:
                    assert (
                        plan["first_payment_transaction_id"]
                        in bill["charge_transaction_ids"]
                    )
                    if entrypoint == "vql":
                        from tests.support.vql_projection import scalar_datasets
                        from vestry.application.services.vql import build_domain_engine

                        future = await build_domain_engine(MARKET).execute(
                            {
                                "queries": [
                                    {
                                        "name": "schedule",
                                        "domain": "installment",
                                        "view": "schedule",
                                    }
                                ],
                                "views": [
                                    {
                                        "name": "remaining",
                                        "source": "schedule",
                                        "columns": ["sequence", "due_date", "total"],
                                        "where": [
                                            {
                                                "field": "sequence",
                                                "op": "gt",
                                                "value": 1,
                                            }
                                        ],
                                        "order_by": [{"field": "sequence"}],
                                    }
                                ],
                                "outputs": ["remaining"],
                            }
                        )
                        remaining = scalar_datasets(future)["remaining"]["rows"]
                        assert [Decimal(r["sequence"]) for r in remaining] == list(
                            range(2, 13)
                        )
                        assert all(
                            Decimal(r["total"]) == Decimal("258.25") for r in remaining
                        )
                        assert sum(Decimal(r["total"]) for r in remaining) == Decimal(
                            "2840.75"
                        )
                        assert all(r["due_date"] > due.isoformat() for r in remaining)
                await writer.create(
                    {
                        "type": "transfer",
                        "amount": "258.25",
                        "currency": "HKD",
                        "source_account_id": str(funds.id),
                        "destination_account_id": str(card.id),
                        "date": (closed + timedelta(days=1)).isoformat(),
                        "description": f"Synthetic payment {number}",
                    }
                )
            assert plan["status"] == "completed"
            rows = list(
                (
                    await session.scalars(
                        select(CurrentTransactionModel).where(
                            CurrentTransactionModel.ledger_id == card.ledger_id,
                            CurrentTransactionModel.source_type == "installment",
                            CurrentTransactionModel.type == "expense",
                        )
                    )
                ).all()
            )
            assert len(rows) == 12
            assert sum((row.amount for row in rows), Decimal(0)) == Decimal(3099)
            assert all(row.exclude_from_ei and row.exclude_from_budget for row in rows)
            listed = next(p for p in await repo.list() if p["id"] == plan["id"])
            assert listed == plan


@pytest.mark.parametrize("same_key", [False, True])
async def test_concurrent_requests_cannot_convert_one_purchase_twice(same_key):
    async with purchase(commit=True) as (session, repo, _, card, _, payload):

        async def create(key):
            return await lifecycle(repo).create(
                InstallmentCommand.from_mapping({**payload, "idempotency_key": key})
            )

        key = f"first-{uuid4().hex}"
        results = await asyncio.gather(
            create(key),
            create(key if same_key else f"second-{uuid4().hex}"),
            return_exceptions=True,
        )
        if same_key:
            assert all(isinstance(result, dict) for result in results)
            assert results[0] == results[1]
        else:
            assert sum(isinstance(result, dict) for result in results) == 1
            failure = next(
                result for result in results if isinstance(result, Exception)
            )
            assert isinstance(failure, ValueError) and "already has" in str(failure)
        count = await session.scalar(
            select(func.count())
            .select_from(InstallmentModel)
            .where(InstallmentModel.ledger_id == card.ledger_id)
        )
        assert count == 1


async def test_failed_conversion_rolls_back_plan_and_source_remains(monkeypatch):
    async with purchase() as (session, repo, writer, _card, _, payload):

        async def fail(*_args, **_kwargs):
            raise RuntimeError("synthetic posting failure")

        with ledger_unit_of_work_scope(session):
            monkeypatch.setattr(
                repo,
                "_get_transaction_module",
                lambda: type("FailingWriter", (), {"create": fail})(),
            )
            with pytest.raises(RuntimeError, match="synthetic posting"):
                async with session.begin_nested():
                    await lifecycle(repo).create(
                        InstallmentCommand.from_mapping(payload)
                    )
            assert await repo.list() == []
            assert await writer.get(payload["source_transaction_id"]) is not None


async def test_other_ledger_cannot_convert_or_read_source_purchase():
    async with purchase() as (session, repo, writer, _card, _funds, payload):
        with ledger_unit_of_work_scope(session):
            other_owner = f"other-conversion-owner-{uuid4().hex}"
            with ledger_owner_scope(other_owner):
                other_ledger = await LedgerRepository(
                    owner_user_id=other_owner
                ).ensure_primary_ledger()
                other = LedgerInstallmentRepository(
                    ledger_id=str(other_ledger),
                    owner_user_id=other_owner,
                    market_data_provider=MARKET,
                )
                with pytest.raises(
                    ValueError, match="Source transaction not found in ledger"
                ):
                    await lifecycle(other).create(
                        InstallmentCommand.from_mapping(payload)
                    )
                assert await other.list() == []
            assert await repo.list() == []
            assert await writer.get(payload["source_transaction_id"]) is not None
