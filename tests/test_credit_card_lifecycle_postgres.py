"""Real PostgreSQL + production HTTP routes; only identity/provider fixtures."""

import asyncio
import os
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.test_credit_card_payment_postgres_integration import _delete_test_ledger
from vestry.application.services.credit_card_payment import CreditCardPaymentService
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.transaction_write import LedgerTransactionModule
from vestry.ledger.business_date import business_date_scope
from vestry.ledger.db import close_ledger_engine, session_scope
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    CreditCardProfileModel,
    CreditCardStatementPaymentModel,
    CurrentTransactionModel,
    FxRateModel,
)
from vestry.ledger.repositories.account import LedgerAccountRepository
from vestry.ledger.repositories.credit_card_statement import (
    CreditCardStatementRepository,
)
from vestry.ledger.repositories.ledger import LedgerRepository
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_market_data_engine
from vestry.presentation.routers.accounts import router as accounts_router
from vestry.presentation.routers.transactions import router as transactions_router

pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)
TODAY = date(2026, 10, 3)


@pytest.fixture
async def card_case():
    owner = str(uuid.uuid4())
    with ledger_owner_scope(owner), business_date_scope(TODAY):
        ledger = await LedgerRepository(owner_user_id=owner).ensure_primary_ledger()
        try:
            async with session_scope() as db:
                card = AccountModel(
                    ledger_id=ledger,
                    name="Stress card",
                    type="credit_card",
                    currency="HKD",
                    opening_balance=D(-1000),
                    opening_balance_as_of=date(2026, 9, 20),
                    created_at=datetime(2026, 9, 20),
                )
                cash = AccountModel(
                    ledger_id=ledger,
                    name="Stress cash",
                    type="asset",
                    currency="HKD",
                    opening_balance=D(5000),
                    opening_balance_as_of=date(2026, 9, 20),
                    created_at=datetime(2026, 9, 20),
                )
                expense = CategoryModel(
                    ledger_id=ledger, name="Purchases", type="expense"
                )
                income = CategoryModel(ledger_id=ledger, name="Income", type="income")
                db.add_all([card, cash, expense, income])
                await db.flush()
                db.add(
                    CreditCardProfileModel(
                        account_id=card.id,
                        issuer="Stress issuer",
                        statement_day=14,
                        payment_due_day=8,
                        credit_limit=D(10000),
                        default_funding_account_id=cash.id,
                    )
                )
                card_id, cash_id = str(card.id), str(cash.id)
                expense_category, income_category = str(expense.id), str(income.id)
            repo = CreditCardStatementRepository(owner_user_id=owner)
            payment = CreditCardPaymentService(
                owner_user_id=owner, market_data_provider=PROVIDER
            )
            accounts = LedgerAccountRepository(
                owner_user_id=owner, market_data_provider=PROVIDER
            )
            transactions = LedgerTransactionModule(
                ledger_id=str(ledger), market_data_provider=PROVIDER
            )
            statement = (await repo.list_statements(card_id, as_of=TODAY))[0]
            app = FastAPI()
            app.include_router(accounts_router, prefix="/accounts")
            app.include_router(transactions_router, prefix="/transactions")
            app.dependency_overrides[get_current_user] = lambda: CurrentUser(
                id=uuid.UUID(owner),
                username="stress",
                display_name=None,
                avatar_url=None,
                is_admin=False,
            )
            app.dependency_overrides[get_market_data_engine] = lambda: PROVIDER
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                yield {
                    "owner": owner,
                    "ledger": ledger,
                    "card": card_id,
                    "cash": cash_id,
                    "expense_category": expense_category,
                    "income_category": income_category,
                    "statement": statement["id"],
                    "repo": repo,
                    "payment": payment,
                    "accounts": accounts,
                    "transactions": transactions,
                    "http": client,
                }
        finally:
            await _delete_test_ledger(ledger)
            await close_ledger_engine()


async def pay(case, *, key=None, amount="200", day=TODAY):
    return await case["payment"].pay_statement(
        account_id=case["card"],
        statement_id=case["statement"],
        funding_account_id=case["cash"],
        mode="custom",
        custom_amount=D(amount),
        payment_date=day,
        idempotency_key=key or str(uuid.uuid4()),
    )


async def test_http_due_date_patch_preserves_other_profile_fields(card_case):
    c = card_case
    response = await c["http"].put(
        f"/accounts/{c['card']}",
        json={"credit_card": {"closing_date": "2026-10-14", "due_date": "2026-10-20"}},
    )
    assert response.status_code == 200, response.text
    card = (await c["accounts"].get_account_by_id(c["card"]))["credit_card"]
    assert card["statement_day"] == 14
    assert card["default_funding_account_id"] == c["cash"]
    assert card["credit_limit"] == 10000
    assert card["issuer"] == "Stress issuer"


async def test_http_actual_payment_date_is_persisted(card_case):
    c = card_case
    response = await c["http"].post(
        f"/accounts/{c['card']}/statements/{c['statement']}/pay",
        json={
            "mode": "custom",
            "custom_amount": "200",
            "funding_account_id": c["cash"],
            "payment_date": "2026-10-01",
            "idempotency_key": str(uuid.uuid4()),
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["transaction"]["date"] == "2026-10-01"
    async with session_scope() as db:
        tx = await db.get(
            CurrentTransactionModel, uuid.UUID(response.json()["transaction"]["id"])
        )
        assert tx.date == date(2026, 10, 1)


async def test_http_minimum_payment_uses_issuer_statement_after_partial_payment(
    card_case,
):
    c = card_case
    forecast = (await c["repo"].list_statements(c["card"], as_of=TODAY))[0]
    assert forecast["minimum_payment_due"] == 0
    statement = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=D(1000),
        closing_date=TODAY - timedelta(days=1),
        due_date=date(2026, 10, 8),
        minimum_payment_due=D(75),
    )
    for mode, amount, expected in (("custom", "20", 20), ("minimum", None, 55)):
        response = await c["http"].post(
            f"/accounts/{c['card']}/statements/{statement['id']}/pay",
            json={
                "mode": mode,
                "custom_amount": amount,
                "funding_account_id": c["cash"],
                "payment_date": TODAY.isoformat(),
                "idempotency_key": str(uuid.uuid4()),
            },
        )
        assert response.status_code == 200, response.text
        assert D(str(response.json()["transaction"]["amount"])) == expected
    refreshed = next(
        row
        for row in await c["repo"].list_statements(c["card"], as_of=TODAY)
        if row["id"] == statement["id"]
    )
    assert refreshed["minimum_payment_due"] == 75
    assert refreshed["remaining_due"] == 925
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 4925


async def test_payment_void_restores_card_cash_and_statement(card_case):
    c = card_case
    result = await pay(c)
    assert await c["transactions"].void(result["transaction"]["id"])
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert rows[0]["remaining_due"] == 1000
    assert (await c["accounts"].get_account_by_id(c["card"]))[
        "current_balance"
    ] == -1000
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 5000


async def test_payment_date_revision_keeps_statement_binding(card_case):
    c = card_case
    result = await pay(c)
    updated = await c["transactions"].revise(
        result["transaction"]["id"], {"date": "2026-10-01"}
    )
    assert updated["success"]
    assert updated["transaction"]["date"] == "2026-10-01"
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 800


async def test_simultaneous_same_key_posts_one_payment_and_link(card_case):
    c = card_case
    key = str(uuid.uuid4())
    results = await asyncio.gather(pay(c, key=key), pay(c, key=key))
    assert results[0]["transaction"]["id"] == results[1]["transaction"]["id"]
    async with session_scope() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(CreditCardStatementPaymentModel)
                .where(
                    CreditCardStatementPaymentModel.statement_id
                    == uuid.UUID(c["statement"])
                )
            )
            == 1
        )
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 800


async def test_future_payment_is_rejected_without_posting(card_case):
    with pytest.raises(ValueError, match="future"):
        await pay(card_case, day=TODAY + timedelta(days=1))
    assert (await card_case["accounts"].get_account_by_id(card_case["card"]))[
        "current_balance"
    ] == -1000


async def test_upcoming_total_does_not_add_overlapping_closing_snapshots(card_case):
    c = card_case
    async with session_scope() as db:
        card = await db.get(AccountModel, uuid.UUID(c["card"]))
        card.opening_balance_as_of = date(2026, 7, 14)
        card.created_at = datetime(2026, 7, 20)
    await c["transactions"].create(
        {
            "type": "expense",
            "category_id": c["expense_category"],
            "tags": ["Daily Expenses"],
            "source_account_id": c["card"],
            "amount": "300",
            "currency": "HKD",
            "date": "2026-09-20",
            "description": "Next cycle purchase",
        }
    )
    await pay(c, day=date(2026, 10, 1))
    reader = LedgerReadService(
        market_data_provider=PROVIDER,
        account_repo=c["accounts"],
        statement_repo=c["repo"],
        today_provider=lambda: TODAY,
    )
    result = await reader.upcoming_payments(
        as_of=TODAY,
        horizon_days=40,
        include_overdue=True,
        source_types=["card_statement"],
    )
    assert result["source_currency_totals"] == [
        {
            "source_type": "card_statement",
            "payment_effect": "cash_payment",
            "currency": "HKD",
            "amount": 800,
            "count": 1,
        }
    ]
    assert result["obligations"][0]["status"] == "overdue"
    assert (await c["accounts"].get_account_by_id(c["card"]))[
        "current_balance"
    ] == -1100


async def test_cross_currency_revision_updates_both_actual_legs(card_case):
    c = card_case
    async with session_scope() as db:
        funding = await db.get(AccountModel, uuid.UUID(c["cash"]))
        funding.currency = "USD"
        db.add(
            FxRateModel(
                ledger_id=c["ledger"],
                as_of=datetime(2026, 10, 3),
                base_currency="USD",
                quote_currency="HKD",
                rate=D("7.8"),
                source="test",
            )
        )
    result = await c["payment"].pay_statement(
        account_id=c["card"],
        statement_id=c["statement"],
        funding_account_id=c["cash"],
        mode="custom",
        custom_amount=D(780),
        funding_amount=D(100),
        payment_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    txid = result["transaction"]["id"]
    revised = await c["transactions"].revise(
        txid, {"amount": "110", "settled_amount": "850"}
    )
    assert D(str(revised["transaction"]["amount"])) == 110
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 4890
    assert (await c["accounts"].get_account_by_id(c["card"]))["current_balance"] == -150
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 150
    async with session_scope() as db:
        link = await db.scalar(
            select(CreditCardStatementPaymentModel).where(
                CreditCardStatementPaymentModel.transaction_id == uuid.UUID(txid)
            )
        )
        assert link.amount == 850
    await c["transactions"].void(txid)
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 5000
    assert (await c["accounts"].get_account_by_id(c["card"]))[
        "current_balance"
    ] == -1000


async def test_open_statement_id_and_payments_survive_day_changes(card_case):
    c = card_case
    key = str(uuid.uuid4())
    original = await pay(c, key=key)
    for day in (19, 28, 14, 19, 14):
        await c["accounts"].update_account(
            c["card"], credit_card={"statement_day": day}
        )
        rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
        assert len(rows) == (2 if day == 28 else 1)
        assert rows[0]["id"] == c["statement"]
        assert rows[0]["remaining_due"] == 800
        retry = await pay(c, key=key)
        assert retry["transaction"]["id"] == original["transaction"]["id"]


@pytest.mark.parametrize("due_day", [1, 3, 8, 14, 20, 28, 31])
async def test_closed_then_due_change_then_reopen_keeps_history(card_case, due_day):
    c = card_case
    await pay(c)
    await c["repo"].update_manual_close(
        account_id=c["card"],
        statement_id=c["statement"],
        closed=True,
        close_date=TODAY,
        as_of=TODAY,
    )
    await c["accounts"].update_account(
        c["card"], credit_card={"payment_due_day": due_day}
    )
    closed = next(
        row
        for row in await c["repo"].list_statements(c["card"], as_of=TODAY)
        if row["id"] == c["statement"]
    )
    assert closed["due_date"] == f"2026-{11 if due_day <= 14 else 10:02d}-{due_day:02d}"
    await c["repo"].update_manual_close(
        account_id=c["card"], statement_id=c["statement"], closed=False, as_of=TODAY
    )
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert len(rows) == 1
    assert rows[0]["id"] == c["statement"]
    assert rows[0]["remaining_due"] == 800


async def test_repeated_revision_void_and_repayment_keep_real_balances(card_case):
    c = card_case
    for _ in range(3):
        key = str(uuid.uuid4())
        result = await pay(c, key=key)
        txid = result["transaction"]["id"]
        revised = await c["transactions"].revise(
            txid, {"amount": "300", "date": "2026-10-01"}
        )
        assert revised["success"]
        assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
            "remaining_due"
        ] == 700
        assert (await c["accounts"].get_account_by_id(c["cash"]))[
            "current_balance"
        ] == 4700
        replay = await pay(c, key=key)
        assert replay["transaction"]["id"] == txid
        assert D(str(replay["transaction"]["amount"])) == 300
        assert await c["transactions"].void(txid)
        assert not await c["transactions"].void(txid)
        with pytest.raises(ValueError):
            await pay(c, key=key)
        assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
            "remaining_due"
        ] == 1000
        assert (await c["accounts"].get_account_by_id(c["card"]))[
            "current_balance"
        ] == -1000
        assert (await c["accounts"].get_account_by_id(c["cash"]))[
            "current_balance"
        ] == 5000


async def test_carry_payment_void_and_restore_are_independent(card_case):
    c = card_case
    async with session_scope() as db:
        card = await db.get(AccountModel, uuid.UUID(c["card"]))
        card.created_at = datetime(2026, 8, 20)
        card.opening_balance_as_of = date(2026, 8, 20)
    await c["transactions"].create(
        {
            "type": "expense",
            "category_id": c["expense_category"],
            "tags": ["Daily Expenses"],
            "source_account_id": c["card"],
            "amount": "300",
            "currency": "HKD",
            "date": "2026-09-20",
        }
    )
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    old = next(row for row in rows if row["closing_date"] == "2026-09-14")
    forecast = rows[0]
    await c["payment"].pay_statement(
        account_id=c["card"],
        statement_id=old["id"],
        funding_account_id=c["cash"],
        mode="custom",
        custom_amount=D(200),
        payment_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    for disabled in (True, False, True):
        response = await c["http"].patch(
            f"/accounts/{c['card']}/statements/{old['id']}/carry-forward",
            json={"disabled": disabled},
        )
        assert response.status_code == 200, response.text
        rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
        past = next(row for row in rows if row["id"] == old["id"])
        assert past["statement_balance"] == 1000
        assert past["remaining_due"] == 800
        assert past["reminder_disposition"] == "active"
        assert rows[0]["remaining_due"] == (300 if disabled else 1100)
        assert (await c["accounts"].get_account_by_id(c["card"]))[
            "current_balance"
        ] == -1100
    new_payment = await c["payment"].pay_statement(
        account_id=c["card"],
        statement_id=forecast["id"],
        funding_account_id=c["cash"],
        mode="full",
        payment_date=TODAY,
        idempotency_key=str(uuid.uuid4()),
    )
    assert D(str(new_payment["transaction"]["amount"])) == 300
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert rows[0]["remaining_due"] == 0
    assert next(row for row in rows if row["id"] == old["id"])["remaining_due"] == 800
    assert await c["transactions"].void(new_payment["transaction"]["id"])
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 300
    await c["repo"].update_carry_forward(
        account_id=c["card"], statement_id=old["id"], disabled=False, as_of=TODAY
    )
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 1100


async def test_many_same_key_requests_commit_one_real_transfer(card_case):
    c = card_case
    key = str(uuid.uuid4())
    results = await asyncio.gather(*(pay(c, key=key) for _ in range(16)))
    assert len({r["transaction"]["id"] for r in results}) == 1
    assert (await c["accounts"].get_account_by_id(c["cash"]))["current_balance"] == 4800
    assert (await c["repo"].list_statements(c["card"], as_of=TODAY))[0][
        "remaining_due"
    ] == 800


async def test_statement_uses_opening_snapshot_revision_rules(card_case):
    c = card_case
    expense = await c["transactions"].create(
        {
            "date": "2026-09-19",
            "type": "expense",
            "category_id": c["expense_category"],
            "tags": ["Daily Expenses"],
            "amount": "300",
            "currency": "HKD",
            "source_account_id": c["card"],
        }
    )
    # The opening snapshot already includes this existing 300 purchase.
    async with session_scope() as db:
        card = await db.get(AccountModel, uuid.UUID(c["card"]))
        card.opening_balance_recorded_at = datetime.now(UTC)
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert rows[0]["statement_balance"] == D(1000)
    assert (await c["accounts"].get_account_by_id(c["card"]))[
        "current_balance"
    ] == -1000
    await c["transactions"].void(expense["transaction"]["id"])
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert rows[0]["statement_balance"] == D(700)
    assert (await c["accounts"].get_account_by_id(c["card"]))["current_balance"] == -700


async def test_confirmed_credit_balance_survives_postgres_and_next_cycle(card_case):
    c = card_case
    confirmed = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=D(-100),
        minimum_payment_due=D(0),
        closing_date=date(2026, 9, 30),
        due_date=date(2026, 10, 8),
        as_of=TODAY,
    )
    assert confirmed["statement_balance"] == D(-100)
    assert confirmed["remaining_due"] == 0
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert rows[0]["ledger_difference"] == D(-1100)
    assert rows[0]["statement_balance"] == D(-100)
    assert rows[0]["remaining_due"] == 0


async def test_bank_statement_before_opening_snapshot_is_not_added_twice(card_case):
    c = card_case
    bank = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=D(900),
        minimum_payment_due=D(100),
        closing_date=date(2026, 9, 14),
        due_date=date(2026, 10, 8),
        as_of=TODAY,
    )
    assert bank["statement_balance"] == 900
    assert bank["ledger_difference"] is None  # Unknown history is not zero.
    rows = await c["repo"].list_statements(c["card"], as_of=TODAY)
    assert rows[0]["statement_balance"] == 1000
    assert rows[0]["ledger_difference"] == 0
    assert (await c["accounts"].get_account_by_id(c["card"]))[
        "current_balance"
    ] == -1000


@pytest.mark.parametrize("as_of", [date(2026, 10, 3), date(2026, 10, 22)])
async def test_native_statement_observation_date_reaches_canonical_projection(
    card_case, as_of
):
    from vestry.application.services.vql import build_catalog
    from vestry.vql.contracts import decode_parameters

    c = card_case
    relation = build_catalog(PROVIDER).resolve("account", "statements")
    parameters = decode_parameters(
        relation.parameters, {"account_id": c["card"], "as_of": as_of.isoformat()}
    )
    result = await relation.execute(parameters)
    assert result["query_scope"]["as_of"] == as_of.isoformat()
    assert len(result["cards"]) == 1
    statements = result["cards"][0]["statements"]
    assert max(s["closing_date"] for s in statements) == (
        "2026-10-14" if as_of == date(2026, 10, 3) else "2026-11-14"
    )
    raw = {r["id"]: r for r in await c["repo"].list_statements(c["card"], as_of=as_of)}
    for statement in statements:
        for field in (
            "statement_balance",
            "remaining_due",
            "balance_correction_amount",
            "ledger_difference",
        ):
            assert statement[field] == raw[statement["id"]][field]
    reader = LedgerReadService(
        market_data_provider=PROVIDER,
        account_repo=c["accounts"],
        statement_repo=c["repo"],
        today_provider=lambda: as_of,
    )
    default = await reader.card_statements(account_id=c["card"])
    assert default["query_scope"]["as_of"] == result["query_scope"]["as_of"]
    assert default["cards"][0]["statements"] == statements
