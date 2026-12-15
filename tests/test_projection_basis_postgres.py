"""Exercise the actual journal, occurrence projectors and read-only VQL snapshot."""

import os
from datetime import date, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import (
    CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER as PROVIDER,
)
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.application.services.installments import (
    InstallmentCommand,
    InstallmentLifecycle,
)
from vestry.application.services.ledger_read_context import ledger_read_context
from vestry.application.services.vql_projection import read_projection_basis
from vestry.domain.cash_projection import Projection, project
from vestry.ledger.business_date import business_date_scope
from vestry.ledger.db import session_scope
from vestry.ledger.models import AccountModel
from vestry.ledger.repositories.subscription import LedgerSubscriptionRepository

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)
START = TODAY.replace(day=1)
END = TODAY.replace(day=31)


async def read(end=END):
    async with ledger_read_context():
        return await read_projection_basis(
            provider=PROVIDER, start_date=START, as_of=TODAY, end_date=end
        )


def summary(basis, **kwargs):
    return project(
        Projection(
            start_date=START, as_of=TODAY, end_date=END, currency="HKD", **kwargs
        ),
        basis,
    ).summary


async def post(case, kind, amount, day, **params):
    return await case["transactions"].create(
        {
            "type": kind,
            "category_id": case[f"{kind}_category"],
            "amount": str(amount),
            "currency": "HKD",
            "source_account_id": case["cash"],
            "date": day,
            "description": "Projection test",
            "tags": ["Daily Expenses"],
            **params,
        }
    )


async def subscription(account, day):
    repo = LedgerSubscriptionRepository(market_data_provider=PROVIDER)
    await repo.create(
        name="Monthly",
        amount=Decimal("300"),
        currency="HKD",
        schedule={
            "frequency": "monthly",
            "subscription_date": day,
            "timezone": "Asia/Hong_Kong",
        },
        account_id=account,
        category_id=None,
        auto_post=True,
        as_of=TODAY,
    )
    return repo


async def test_posted_and_planned_subscription_share_identity_and_budget(card_case):
    c = card_case
    await post(c, "income", 2000, "2026-09-30")
    await post(c, "income", 1000, "2026-10-03")
    await post(c, "expense", 90, "2026-10-03", exclude_from_ei=True)
    await post(
        c, "expense", 50, "2026-10-04", exclude_from_ei=True, exclude_from_budget=True
    )
    await post(c, "income", 600, "2026-10-31")
    await post(c, "income", 999, "2026-11-01")
    repo = await subscription(c["cash"], "2026-10-05")
    first = await read()
    assert not first.issues
    assert first.opening_cash == 7910 and first.realized_net == 1000
    assert first.query_scope["ledger_id"] == str(c["ledger"])
    [item] = [e for e in first.events if e.source == "subscription"]
    assert item.amount == 300 and item.cash_date == date(2026, 10, 5)
    assert item.posting_date == item.cash_date
    assert item.occurrence_key.startswith("subscription:")
    args = {
        "daily": [{"name": "home", "rate": "100"}],
        "included": [item.occurrence_key],
    }
    result = summary(first, **args)
    assert result.ending_surplus == 1000 + 600 - 2800
    assert result.ending_cash == 7910 + 600 - 2800 - 50
    posted = await repo.run_auto_post(as_of=date(2026, 10, 5))
    assert posted["posted_count"] == 1
    second = await read()
    [booked] = [e for e in second.events if e.occurrence_key == item.occurrence_key]
    assert booked.posted and booked.source_id == posted["posted"][0]["transaction_id"]
    assert summary(second, **args) == result


async def test_card_charge_is_not_an_asset_debit(card_case):
    c = card_case
    await subscription(c["card"], "2026-10-05")
    basis = await read()
    [charge] = basis.events
    assert charge.cash_date is None and charge.net_effect == -300
    result = summary(basis)
    assert result.ending_surplus == -300 and result.ending_cash is None
    assert result.issues == (f"unknown_settlement:{charge.occurrence_key}",)


async def test_finalized_statement_and_fee_use_separate_recognition(card_case):
    c = card_case
    await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=Decimal(1000),
        closing_date=date(2026, 10, 2),
        due_date=date(2026, 10, 8),
        minimum_payment_due=Decimal(75),
    )
    purchase = await post(c, "expense", 1200, "2026-10-01", source_account_id=c["card"])
    service = InstallmentLifecycle(market_data_provider=PROVIDER)
    plan = await service.create(
        InstallmentCommand.from_mapping(
            {
                "name": "Purchase",
                "amount_basis": "principal_total",
                "amount": 1200,
                "currency": "HKD",
                "fee_basis": "per_period",
                "fee_amount": 10,
                "frequency": "monthly",
                "installments_total": 6,
                "start_date": "2026-10-10",
                "account_id": c["card"],
                "source_transaction_id": purchase["transaction"]["id"],
                "idempotency_key": str(uuid4()),
                "create_adjustment_transaction": False,
            }
        )
    )
    basis = await read()
    bill, principal, fee = basis.events
    assert (
        bill.kind == "principal" and bill.net_effect == 0 and bill.cash_effect == -1000
    )
    assert bill.cash_date == date(2026, 10, 8)
    assert (
        principal.kind == "principal"
        and principal.net_effect == 0
        and principal.amount == 200
    )
    assert fee.kind == "expense" and fee.net_effect == -10
    assert summary(basis).ending_surplus == -1210
    with business_date_scope(date(2026, 10, 12)):
        await service.pay(
            plan["id"], expected_payment_number=1, idempotency_key=str(uuid4())
        )
    posted = await read()
    _, booked_principal, booked_fee = posted.events
    for actual, estimated in ((booked_principal, principal), (booked_fee, fee)):
        assert actual.posted and actual.posting_date == date(2026, 10, 12)
        assert actual.occurrence_key == estimated.occurrence_key
        assert actual.kind == estimated.kind
        assert actual.net_effect == estimated.net_effect
    assert summary(posted).ending_surplus == -1210


@pytest.mark.usefixtures("card_case")
async def test_bounded_horizon():
    with pytest.raises(ValueError, match="365"):
        await read(TODAY + timedelta(days=366))


@pytest.mark.parametrize("day", ["2026-10-01", "2026-10-03"])
async def test_outstanding_due_date_does_not_imply_prior_cash_payment(card_case, day):
    repo = await subscription(card_case["cash"], day)
    pending = await read()
    [event] = pending.events
    assert event.cash_date is None
    assert summary(pending).ending_cash is None
    assert summary(pending).ending_surplus == 0
    assert (await repo.run_auto_post(as_of=TODAY))["posted_count"] == 1
    settled = await read()
    assert settled.events == ()
    assert settled.opening_cash == 4700 and settled.realized_net == -300
    assert summary(settled).ending_cash == 4700


async def test_future_repayment_reduces_the_same_statement_once(card_case):
    c = card_case
    statement = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=Decimal(1000),
        closing_date=date(2026, 10, 2),
        due_date=date(2026, 10, 8),
        minimum_payment_due=Decimal(75),
    )
    with business_date_scope(date(2026, 10, 5)):
        await c["payment"].pay_statement(
            account_id=c["card"],
            statement_id=statement["id"],
            mode="custom",
            custom_amount=Decimal(400),
            payment_date=date(2026, 10, 5),
            idempotency_key=str(uuid4()),
        )
    basis = await read()
    paid, scheduled = basis.events
    assert paid.posted and paid.kind == "principal" and not scheduled.posted
    assert scheduled.source_id == statement["id"]
    assert paid.cash_effect == -400 and scheduled.cash_effect == -600
    assert summary(basis).ending_cash == 4000
    assert summary(basis).ending_surplus == 0


@pytest.mark.parametrize("liquid,expected", [(True, 4997), (False, 4897)])
async def test_transfer_crosses_liquid_boundary_and_fee_is_separate(
    card_case, liquid, expected
):
    c = card_case
    async with session_scope() as session:
        target = AccountModel(
            ledger_id=c["ledger"],
            name="Target",
            type="asset",
            currency="HKD",
            is_liquid=liquid,
            opening_balance=Decimal(0),
            opening_balance_as_of=START,
        )
        session.add(target)
        await session.flush()
        destination = str(target.id)
    await c["transactions"].create(
        {
            "type": "transfer",
            "source_account_id": c["cash"],
            "destination_account_id": destination,
            "amount": "100",
            "currency": "HKD",
            "date": "2026-10-06",
            "description": "Internal transfer with fee",
            "fx_fee_amount": "3",
            "fx_fee_currency": "HKD",
        }
    )
    basis = await read()
    assert len({e.occurrence_key for e in basis.events}) == (3 if liquid else 2)
    assert summary(basis).ending_cash == expected
    assert summary(basis).ending_surplus == -3


async def test_native_projection_uses_the_same_ledger_snapshot(card_case):
    from tests.support.vql_publication import NativeRuntime, returned_item
    from vestry.application.services.vql import build_domain_engine
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot

    c = card_case
    await post(c, "income", 200, "2026-10-02")
    await subscription(c["cash"], "2026-10-17")
    native = NativeRuntime(build_domain_engine(PROVIDER))
    result = await native.query(
        {
            "queries": [
                {
                    "name": "result",
                    "domain": "financial",
                    "view": "projection",
                    "parameters": {
                        "start_date": START.isoformat(),
                        "as_of": TODAY.isoformat(),
                        "end_date": END.isoformat(),
                        "currency": "HKD",
                    },
                }
            ]
        }
    )
    table = returned_item(result, "result")
    [row] = table["rows"]
    assert Decimal(row["ending_cash"]["value"]) == 4900
    assert Decimal(row["ending_surplus"]["value"]) == -100
    answer = AnswerAttributor.compile(
        raw_markdown=f"[Result](result:{table['ref']})", evidence=native.run.freeze()
    )
    await post(c, "income", 700, "2026-10-02")
    assert summary(await read()).ending_cash == 5600
    verified = verify_answer_snapshot(
        answer, interaction_id=native.run.run_id, source_snapshots=tuple(native.proofs)
    )
    assert verified.status == "passed", verified.model_dump_json()


@pytest.mark.usefixtures("card_case")
async def test_no_covered_balance_is_distinct_from_zero():
    async with ledger_read_context():
        basis = await read_projection_basis(
            provider=PROVIDER,
            start_date=date(2026, 9, 1),
            as_of=date(2026, 9, 10),
            end_date=date(2026, 9, 15),
        )
    assert basis.opening_cash is None and basis.realized_net == 0
    assert basis.query_scope["opening_coverage"] == "no_covered_positions"


async def test_native_revision_keeps_frozen_basis_and_ledger_schedule(card_case):
    from tests.support.vql_publication import NativeRuntime
    from vestry.application.services.vql import build_domain_engine
    from vestry.orchestrator.tools.vql import make_vql_read_tools

    c = card_case
    await subscription(c["cash"], "2026-10-17")
    basis = await read()
    [payment] = basis.events
    native = NativeRuntime(build_domain_engine(PROVIDER))
    initial = await native.query(
        {
            "domain": "financial",
            "view": "projection",
            "parameters": {
                "start_date": START.isoformat(),
                "as_of": TODAY.isoformat(),
                "end_date": END.isoformat(),
                "currency": "HKD",
                "daily": [{"name": "daily", "rate": 100}],
                "included": [payment.occurrence_key],
            },
        }
    )
    item = initial.result["items"]["selected"]
    assert Decimal(item["rows"][0]["ending_cash"]["value"]) == 2200
    await post(c, "income", 700, "2026-10-02")
    tool, _ = make_vql_read_tools(native.engine, None)
    request = {
        "revise": {
            "result_id": item["result_id"],
            "changes": [{"name": "daily", "value": 80, "unit": "HKD/day"}],
        }
    }
    revised = await tool.handler(
        tool.runtime.prepare_arguments(request, native.context).handler_arguments
    )
    row = revised["items"]["selected"]["rows"][0]
    assert Decimal(row["opening_cash"]["value"]) == 5000
    assert Decimal(row["ending_cash"]["value"]) == 2760
    assert (await read()).opening_cash == 5700


async def test_open_cycle_exposure_is_distinct_from_posted_expense(card_case):
    c = card_case
    await post(c, "expense", 450, "2026-10-01", source_account_id=c["card"])
    assert summary(await read()).ending_cash == 5000
    end = date(2026, 11, 8)
    basis = await read(end)
    result = project(
        Projection(start_date=START, as_of=TODAY, end_date=end, currency="HKD"), basis
    ).summary
    assert result.ending_cash is None
    assert result.ending_surplus == -450
    assert any(issue.startswith("open_cycle_forecast:") for issue in result.issues)


async def test_suppressing_a_reminder_does_not_settle_debt(card_case):
    c = card_case
    statement = await c["repo"].create_confirmed_statement(
        account_id=c["card"],
        statement_balance=Decimal(700),
        closing_date=date(2026, 10, 2),
        due_date=date(2026, 10, 8),
        minimum_payment_due=Decimal(75),
    )
    await c["repo"].update_manual_close(
        account_id=c["card"],
        statement_id=statement["id"],
        closed=True,
        close_date=TODAY,
        as_of=TODAY,
    )
    result = summary(await read())
    assert result.ending_cash is None
    assert result.ending_surplus == 0
    assert any(issue.startswith("user_suppressed:") for issue in result.issues)


async def test_cash_bridges_overdraft_through_zero_while_assets_stay_gross(card_case):
    from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository

    await post(card_case, "expense", 5075, "2026-10-03")
    await post(card_case, "income", 100, "2026-10-05")
    basis = await read()
    assert basis.opening_cash == -75
    assert summary(basis).ending_cash == 25
    assert summary(basis).first_shortfall == date(2026, 10, 4)
    repo = LedgerAnalyticsRepository(market_data_provider=PROVIDER)
    positions = (await repo.get_position_series(position_dates=[TODAY, END]))[
        "positions"
    ]
    assert positions[TODAY]["financial_structure"]["liquid_assets"] == 0
    assert positions[END]["financial_structure"]["signed_liquid_balance"] == 25
