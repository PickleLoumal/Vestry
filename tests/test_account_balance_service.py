"""Balances execute their revision and business-date semantics in PostgreSQL."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, func, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import AccountModel
from vestry.ledger.services.account_balance import (
    account_balance_relation,
    compute_account_balance_series,
    compute_account_balances,
)

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("change,expected", [("revise", "95"), ("void", "110")])
async def test_precise_snapshot_reconstructs_embedded_revision(
    card_case, change, expected
):
    case = card_case
    written = await case["transactions"].create(
        {
            "type": "expense",
            "category_id": case["expense_category"],
            "tags": ["Daily Expenses"],
            "source_account_id": case["cash"],
            "amount": "10",
            "currency": "HKD",
            "date": "2026-09-21",
            "description": "Embedded posting",
        }
    )
    identifier = written["transaction"]["id"]
    async with session_scope() as session:
        account = await session.get(AccountModel, UUID(case["cash"]))
        account.opening_balance = Decimal("100")
        account.opening_balance_as_of = date(2026, 9, 22)
        account.opening_balance_recorded_at = datetime.now(UTC)
    if change == "revise":
        await case["transactions"].revise(identifier, {"amount": "15"})
    else:
        await case["transactions"].void(identifier)

    async with session_scope() as session:
        account = await session.get(AccountModel, UUID(case["cash"]))
        series = await compute_account_balance_series(
            session=session,
            ledger_id=case["ledger"],
            accounts=[account],
            as_of_dates=[date(2026, 9, 21), date(2026, 9, 22), date(2026, 10, 3)],
        )
        assert series[date(2026, 9, 21)] == {}
        assert series[date(2026, 9, 22)] == {account.id: Decimal(expected)}
        assert series[date(2026, 10, 3)] == {account.id: Decimal(expected)}
        assert (
            await compute_account_balances(
                session=session, ledger_id=case["ledger"], accounts=[account]
            )
            == series[date(2026, 10, 3)]
        )


async def test_balance_relation_composes_filter_join_aggregate_without_posting_transfer(
    card_case,
):
    case = card_case
    async with session_scope() as session:
        cash = await session.get(AccountModel, UUID(case["cash"]))
        cash.opening_balance = Decimal("9007199254740993.1234")
        await session.flush()
        basis = account_balance_relation(
            ledger_id=case["ledger"],
            as_of_dates=[date(2026, 10, 3)],
        ).subquery()
        query = (
            select(AccountModel.currency, func.sum(basis.c.balance))
            .join(basis, AccountModel.id == basis.c.account_id)
            .where(AccountModel.type == "asset")
            .group_by(AccountModel.currency)
        )
        statements = []
        engine = await initialize_ledger_engine()

        def capture(_conn, _cursor, sql, _params, _ctx, _many):
            statements.append(sql)

        event.listen(engine.sync_engine, "before_cursor_execute", capture)
        try:
            result = (await session.execute(query)).all()
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", capture)
        assert result == [("HKD", Decimal("9007199254740993.1234"))]
        assert len(statements) == 1
        assert "postings" in statements[0] and "GROUP BY" in statements[0]
        # The database returns one grouped value, never its posting/member rows.
        assert len(result) == 1


async def test_historical_series_is_one_query_and_preserves_legacy_day_boundary(
    card_case,
):
    case = card_case
    await case["transactions"].create(
        {
            "type": "expense",
            "category_id": case["expense_category"],
            "tags": ["Daily Expenses"],
            "source_account_id": case["cash"],
            "amount": "12.34",
            "currency": "HKD",
            "date": "2026-09-21",
            "description": "Business date boundary",
        }
    )
    async with session_scope() as session:
        cash = await session.get(AccountModel, UUID(case["cash"]))
        card = await session.get(AccountModel, UUID(case["card"]))
        cash.opening_balance_as_of = date(2026, 9, 21)
        cash.opening_balance_recorded_at = None
        await session.flush()
        days = [
            date(2026, 9, 19),
            date(2026, 9, 20),
            date(2026, 9, 21),
            date(2026, 10, 3),
        ]
        statements = []
        engine = await initialize_ledger_engine()

        def capture(_conn, _cursor, sql, _params, _ctx, _many):
            statements.append(sql)

        event.listen(engine.sync_engine, "before_cursor_execute", capture)
        try:
            series = await compute_account_balance_series(
                session=session,
                ledger_id=case["ledger"],
                accounts=[cash, card],
                as_of_dates=[*days, days[-1]],
            )
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", capture)
        assert len(statements) == 1
        assert series[days[0]] == {}
        assert series[days[1]] == {card.id: Decimal("-1000")}
        assert series[days[2]] == {cash.id: Decimal("5000"), card.id: Decimal("-1000")}
        assert series[days[3]] == series[days[2]]


async def test_query_lifetime_reuses_balance_basis_and_write_reloads_it(card_case):
    from vestry.ledger.services.balance_coverage import account_history_starts
    from vestry.query_session import QuerySession, query_session_scope, writing_scope

    case = card_case
    engine = await initialize_ledger_engine()
    statements = []

    def capture(_conn, _cursor, sql, _params, _ctx, _many):
        if "opening_balance + sum" in sql or "min(journal_entries.occurred_at)" in sql:
            statements.append(sql)

    async def read():
        async with session_scope() as session:
            accounts = [await session.get(AccountModel, UUID(case["cash"]))]
            balances = await compute_account_balances(
                session=session,
                ledger_id=case["ledger"],
                accounts=accounts,
                as_of=date(2026, 10, 3),
            )
            history = await account_history_starts(session, case["ledger"])
        return balances, history

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        with query_session_scope(QuerySession(), (case["owner"], case["ledger"])):
            first, _ = await read()
            assert first[UUID(case["cash"])] == Decimal(5000)
            first[UUID(case["cash"])] = Decimal(-999)
            for _ in range(3):
                balances, history = await read()
                assert balances[UUID(case["cash"])] == Decimal(5000)
                assert not history
            assert len(statements) == 2
            with writing_scope():
                await case["transactions"].create(
                    {
                        "type": "expense",
                        "category_id": case["expense_category"],
                        "tags": ["Daily Expenses"],
                        "source_account_id": case["cash"],
                        "amount": "10",
                        "currency": "HKD",
                        "date": "2026-09-21",
                        "description": "Read lifetime mutation",
                    }
                )
            before = len(statements)
            balances, history = await read()
            assert balances[UUID(case["cash"])] == Decimal(4990)
            assert history[UUID(case["cash"])] == date(2026, 9, 21)
            assert len(statements) == before + 2
            await read()
            assert len(statements) == before + 2
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)


async def test_dated_fx_and_installment_reads_share_lifetime_and_refresh_on_write(
    card_case,
):
    from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    from vestry.ledger.models import FxRateModel, InstallmentModel
    from vestry.ledger.repositories.fx import LedgerFxService
    from vestry.ledger.services.installment_exposure import (
        load_installment_exposure_series,
    )
    from vestry.query_session import QuerySession, query_session_scope, writing_scope

    case = card_case
    day = date(2026, 10, 3)
    plan_id = uuid4()
    async with session_scope() as session:
        session.add(
            InstallmentModel(
                id=plan_id,
                ledger_id=case["ledger"],
                account_id=UUID(case["card"]),
                name="Read lifetime installment",
                total_amount=Decimal("1000"),
                input_amount=Decimal("1000"),
                original_amount=Decimal("1000"),
                progress_basis="historical_reported",
                currency="HKD",
                frequency="monthly",
                installments_total=4,
                installments_paid=0,
                installment_amount=Decimal("250"),
                fee_total=Decimal(0),
                fee_per_period=Decimal(0),
                start_date=date(2026, 10, 1),
                next_due_date=date(2026, 10, 1),
                created_at=datetime(2026, 10, 1, tzinfo=UTC),
                status="active",
                auto_post=False,
            )
        )
    service = LedgerFxService(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER,
        ledger_id=str(case["ledger"]),
    )
    statements = []
    engine = await initialize_ledger_engine()

    def capture(_conn, _cursor, sql, _params, _ctx, _many):
        if sql.startswith("SELECT") and any(
            name in sql
            for name in (
                "fx_rates",
                "installments",
                "installment_payment_requests",
                "current_transactions",
            )
        ):
            statements.append(sql)

    async def read():
        async with session_scope() as session:
            return (
                await service._load_dated_observations(session, case["ledger"], {day}),
                await load_installment_exposure_series(
                    session=session, ledger_id=case["ledger"], as_of_dates=(day,)
                ),
            )

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        with query_session_scope(QuerySession(), (case["owner"], case["ledger"])):
            rates, exposures = await read()
            assert rates == {day: {}}
            assert exposures[day][0].contractual_remaining_amount == Decimal(1000)
            rates[day]["fake"] = Decimal(-99)
            exposures[day].clear()
            for _ in range(3):
                rates, exposures = await read()
                assert rates == {day: {}}
                assert exposures[day][0].contractual_remaining_amount == Decimal(1000)
            assert len(statements) == 4
            with writing_scope():
                async with session_scope() as session:
                    (await session.get(InstallmentModel, plan_id)).installments_paid = 1
                    session.add(
                        FxRateModel(
                            ledger_id=case["ledger"],
                            base_currency="USD",
                            quote_currency="HKD",
                            rate=Decimal("7.8"),
                            as_of=datetime(2026, 10, 3, tzinfo=UTC),
                            source="test",
                        )
                    )
            before = len(statements)
            rates, exposures = await read()
            assert rates[day][("USD", "HKD")].rate == Decimal("7.8")
            assert exposures[day][0].contractual_remaining_amount == Decimal(750)
            assert len(statements) == before + 4
            await read()
            assert len(statements) == before + 4
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)


async def test_fx_snapshot_shared_across_readers_and_invalidated_after_fetch(card_case):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from vestry.ledger.models import FxRateModel
    from vestry.ledger.repositories.fx import LedgerFxService
    from vestry.query_session import QuerySession, query_session_scope, writing_scope

    case = card_case
    provider = SimpleNamespace(
        get_fx_pair_rate=AsyncMock(
            return_value=SimpleNamespace(
                base_currency="USD",
                quote_currency="HKD",
                rate=7.8,
                rate_as_of="2026-10-03",
            )
        )
    )
    service = LedgerFxService(
        market_data_provider=provider, ledger_id=str(case["ledger"])
    )
    engine = await initialize_ledger_engine()
    statements = []

    def capture(_conn, _cursor, sql, _params, _ctx, _many):
        if sql.startswith("SELECT DISTINCT ON") and "fx_rates" in sql:
            statements.append(sql)

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        with query_session_scope(QuerySession(), (case["owner"], case["ledger"])):
            async with session_scope() as session:
                for _ in range(3):
                    assert (
                        await service._load_snapshot(
                            session=session, ledger_id=case["ledger"], as_of=None
                        )
                        == {}
                    )
            assert len(statements) == 1
            # The canonical fetch writes its new quote and clears the already-owned
            # read lifetime; later reads must observe it without a second cache.
            assert await service.get_rate(
                "USD", "HKD", ledger_id=case["ledger"]
            ) == Decimal("7.8")
            async with session_scope() as session:
                assert await service._load_snapshot(
                    session=session, ledger_id=case["ledger"], as_of=None
                ) == {("USD", "HKD"): Decimal("7.8")}
                assert await service.get_rate(
                    "HKD", "USD", session=session, ledger_id=case["ledger"]
                ) == Decimal("0.1282051282")
            assert len(statements) == 2
            with writing_scope():
                async with session_scope() as session:
                    session.add(
                        FxRateModel(
                            ledger_id=case["ledger"],
                            base_currency="USD",
                            quote_currency="HKD",
                            rate=Decimal("7.9"),
                            as_of=datetime(2026, 10, 4, tzinfo=UTC),
                            source="test",
                        )
                    )
            assert await service.get_rate(
                "USD", "HKD", ledger_id=case["ledger"]
            ) == Decimal("7.9")
            assert len(statements) == 3
            provider.get_fx_pair_rate.assert_awaited_once()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)
