from datetime import date
from decimal import Decimal
from types import SimpleNamespace as Row
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.budget_commitments import category_root, load_budget_commitments
from vestry.ledger.models import (
    CurrentTransactionModel,
    InstallmentModel,
    SubscriptionModel,
    SubscriptionOccurrenceBindingModel,
    SubscriptionPauseModel,
    SubscriptionScheduleRevisionModel,
)
from vestry.ledger.repositories.fx import MissingFxRatesError

TODAY = date(2026, 10, 16)


class Session:
    def __init__(self, rows, ledger):
        self.rows = rows
        self.ledger = ledger

    async def execute(self, statement):
        model = statement.column_descriptions[0]["entity"]
        sql = str(statement)
        if model in (SubscriptionModel, CurrentTransactionModel, InstallmentModel):
            assert "ledger_id =" in sql
            assert self.ledger in statement.compile().params.values()
        rows = self.rows.get(model, [])
        return Row(scalars=lambda: Row(all=lambda: rows))


@pytest.fixture
def inventory():
    ledger, root, leaf, sub, rev = [uuid4() for _ in range(5)]
    categories = {
        root: Row(id=root, parent_id=None, type="expense", is_budgetable=True),
        leaf: Row(id=leaf, parent_id=root, type="expense", is_budgetable=True),
    }
    rows = {
        SubscriptionModel: [
            Row(
                id=sub,
                category_id=leaf,
                amount=Decimal("20"),
                currency="USD",
                tags=["Fixed Expenses"],
            )
        ],
        SubscriptionScheduleRevisionModel: [
            Row(
                id=rev,
                subscription_id=sub,
                effective_from=date(2026, 10, 1),
                effective_until=None,
                timezone="Asia/Hong_Kong",
                frequency="weekly",
                subscription_date=date(2026, 10, 1),
            )
        ],
    }
    return Row(
        ledger=ledger,
        root=root,
        leaf=leaf,
        sub=sub,
        rev=rev,
        rows=rows,
        categories=categories,
        fx=Row(get_rate=AsyncMock(return_value=Decimal("7.8"))),
    )


async def read(i, as_of=TODAY):
    return await load_budget_commitments(
        session=Session(i.rows, i.ledger),
        ledger_id=i.ledger,
        categories=i.categories,
        start=date(2026, 10, 1),
        end=date(2026, 10, 31),
        as_of=as_of,
        current_date=TODAY,
        currency="HKD",
        fx_service=i.fx,
    )


async def test_leaf_grouping_exact_fx_and_paid_date_dedup_across_revisions(inventory):
    i = inventory
    transaction = uuid4()
    i.rows[SubscriptionOccurrenceBindingModel] = [
        Row(
            subscription_id=i.sub,
            due_date=date(2026, 10, 1),
            transaction_id=transaction,
            occurrence_key="old-revision",
        )
    ]
    result = await read(i)
    assert {
        r["business_tag"] for r in result.occurrences if r["category_id"] == str(i.root)
    } == {"Fixed Expenses"}
    assert str(transaction) in result.fixed_transaction_ids
    assert [
        r["due_date"].day for r in result.occurrences if r["category_id"] == str(i.root)
    ] == [8, 15, 22, 29]
    assert sum(
        r["amount"] for r in result.occurrences if r["category_id"] == str(i.root)
    ) == Decimal("624.0")
    i.fx.get_rate.assert_awaited_once()
    assert i.fx.get_rate.call_args.kwargs["as_of"] == TODAY


async def test_posted_identity_suppresses_pending_even_if_not_bound_yet(inventory):
    i = inventory
    key = f"subscription:{i.sub}:{i.rev}:2026-10-22"
    i.rows[CurrentTransactionModel] = [Row(id=uuid4(), external_ref=key)]
    result = await read(i)
    assert 22 not in [
        r["due_date"].day for r in result.occurrences if r["category_id"] == str(i.root)
    ]


async def test_pause_removes_payable_obligations(inventory):
    i = inventory
    i.rows[SubscriptionPauseModel] = [
        Row(subscription_id=i.sub, paused_from=date(2026, 10, 10), resumed_on=None)
    ]
    result = await read(i)
    assert result.occurrences == []


async def test_resume_does_not_resurrect_retired_unpaid_dates(inventory):
    i = inventory
    i.rows[SubscriptionPauseModel] = [
        Row(
            subscription_id=i.sub,
            paused_from=date(2026, 10, 2),
            resumed_on=date(2026, 10, 16),
        )
    ]
    result = await read(i)
    assert [
        r["due_date"].day for r in result.occurrences if r["category_id"] == str(i.root)
    ] == [22, 29]


async def test_historical_query_does_not_backfill_current_schedule(inventory):
    result = await read(inventory, date(2026, 10, 10))
    assert not result.available
    assert result.occurrences == []


async def test_missing_fx_is_unavailable_not_zero(inventory):
    i = inventory
    i.fx.get_rate.side_effect = MissingFxRatesError([{"from": "USD", "to": "HKD"}])
    result = await read(i)
    assert result.occurrences
    assert all(
        r["category_id"] == str(i.root) and r["amount"] is None and r["due_date"]
        for r in result.occurrences
    )


async def test_installment_principal_uses_schedule_paid_counter_and_occurrence_identity(
    inventory,
):
    i = inventory
    i.rows[SubscriptionModel] = []
    installment = uuid4()
    i.rows[InstallmentModel] = [
        Row(
            id=installment,
            category_id=i.leaf,
            status="active",
            installments_paid=1,
            installments_total=3,
            currency="HKD",
            tags=["Daily Expenses"],
            exclude_from_budget=False,
            total_amount=Decimal("330"),
            fee_total=Decimal("30"),
            schedule_snapshot=[
                {
                    "sequence": n,
                    "due_date": f"2026-10-{n * 7:02}",
                    "principal": "100",
                    "fee": "10",
                    "total": "110",
                }
                for n in range(1, 4)
            ],
        )
    ]
    i.rows[CurrentTransactionModel] = [
        Row(id=uuid4(), external_ref=f"installment:{installment}:2")
    ]
    result = await read(i)
    principal = [r for r in result.occurrences if r["category_id"] == str(i.root)]
    assert len(principal) == 1
    assert principal[0]["amount"] == 100
    assert principal[0]["due_date"].day == 21
    assert principal[0]["occurrence_key"] == f"installment:{installment}:3:2026-10-21"
    assert {
        row["occurrence_key"]
        for row in result.occurrences
        if row["category_id"] is None
    } == {
        f"installment:{installment}:2:2026-10-14:fee",
        f"installment:{installment}:3:2026-10-21:fee",
    }
    assert (
        sum(
            item["amount"] for item in result.occurrences if item["category_id"] is None
        )
        == 20
    )
    assert all(
        item["business_tag"] is None
        for item in result.occurrences
        if item["category_id"] is None
    )
    i.rows[InstallmentModel][0].exclude_from_budget = True
    excluded = await read(i)
    assert all(r["category_id"] is None for r in excluded.occurrences)
    assert sum(item["amount"] for item in excluded.occurrences) == 20


async def test_repair_required_schedule_marks_category_unavailable(inventory):
    i = inventory
    i.rows[InstallmentModel] = [Row(category_id=i.leaf, status="needs_repair", tags=[])]
    result = await read(i)
    assert any(
        r["category_id"] == str(i.root)
        and r["due_date"] is None
        and r["amount"] is None
        for r in result.occurrences
    )


def test_category_identity_never_matches_flat_names_or_cycles(inventory):
    i = inventory
    assert category_root(uuid4(), i.categories) is None
    i.categories[i.root].parent_id = i.leaf
    assert category_root(i.leaf, i.categories) is None


async def test_snapshot_reuses_outer_transaction_without_reconfiguring_it(monkeypatch):
    from vestry.ledger.db import ledger_read_snapshot_scope, ledger_unit_of_work_scope

    initialize = AsyncMock(side_effect=AssertionError("must not own a new transaction"))
    monkeypatch.setattr("vestry.ledger.db.initialize_ledger_engine", initialize)
    outer = Row()
    with ledger_unit_of_work_scope(outer):
        async with ledger_read_snapshot_scope(reuse_existing=True) as snapshot:
            assert snapshot is outer
    initialize.assert_not_awaited()


@pytest.mark.asyncio
async def test_uncategorized_commitments_remain_in_total_and_keep_business_tag(
    inventory,
):
    inventory.rows[SubscriptionModel][0].category_id = None
    inventory.rows[SubscriptionModel][0].tags = ["Daily Expenses", "custom-label"]
    result = await read(inventory)
    assert all(r["category_id"] is None for r in result.occurrences)
    assert len([r for r in result.occurrences if r["category_id"] is None]) == 5
    assert {
        item["business_tag"]
        for item in result.occurrences
        if item["category_id"] is None
    } == {"Daily Expenses"}
    assert sum(
        item["amount"] for item in result.occurrences if item["category_id"] is None
    ) == Decimal("780")


async def test_future_horizon_respects_resume_and_installment_end(inventory):
    i = inventory
    i.rows[SubscriptionPauseModel] = [
        Row(
            subscription_id=i.sub,
            paused_from=date(2026, 10, 10),
            resumed_on=date(2026, 11, 15),
        )
    ]
    i.rows[InstallmentModel] = [
        Row(
            id=uuid4(),
            category_id=i.leaf,
            status="active",
            installments_paid=0,
            installments_total=2,
            currency="HKD",
            tags=[],
            exclude_from_budget=False,
            total_amount=Decimal("516.50"),
            fee_total=Decimal(0),
            schedule_snapshot=[
                {
                    "sequence": n,
                    "due_date": f"2026-{month}-15",
                    "principal": "258.25",
                    "fee": "0",
                    "total": "258.25",
                }
                for n, month in enumerate(("11", "12"), 1)
            ],
        )
    ]
    result = await load_budget_commitments(
        session=Session(i.rows, i.ledger),
        ledger_id=i.ledger,
        categories=i.categories,
        start=date(2026, 10, 1),
        end=date(2027, 1, 31),
        as_of=TODAY,
        current_date=TODAY,
        currency="HKD",
        fx_service=i.fx,
    )
    assert result.available
    pending = [r for r in result.occurrences if r["category_id"] == str(i.root)]
    subscriptions = [x for x in pending if x["source"] == "subscription"]
    assert subscriptions[0]["due_date"] == date(2026, 11, 19)
    assert all(x["due_date"] >= date(2026, 11, 15) for x in subscriptions)
    installments = [x for x in pending if x["source"] == "installment"]
    assert [x["due_date"] for x in installments] == [
        date(2026, 11, 15),
        date(2026, 12, 15),
    ]
    assert sum(x["amount"] for x in installments) == Decimal("516.50")


async def test_annual_subscription_missing_fx_only_affects_its_month_category_and_tag(
    inventory,
):
    from vestry.ledger.repositories.budget import LedgerBudgetRepository
    from vestry.ledger.spending_forecast import SpendingHistoryMonth, month_end

    i = inventory
    revision = i.rows[SubscriptionScheduleRevisionModel][0]
    revision.effective_from = revision.subscription_date = date(2027, 1, 5)
    revision.frequency = "yearly"
    i.fx.get_rate.side_effect = MissingFxRatesError([{"from": "USD", "to": "HKD"}])
    today = date(2026, 11, 17)
    commitments = await load_budget_commitments(
        session=Session(i.rows, i.ledger),
        ledger_id=i.ledger,
        categories=i.categories,
        start=today.replace(day=1),
        end=date(2027, 4, 30),
        as_of=today,
        current_date=today,
        currency="HKD",
        fx_service=i.fx,
    )
    assert [row["due_date"] for row in commitments.occurrences] == [date(2027, 1, 5)]
    history = []
    for month in (8, 9, 10):
        day = date(2026, month, 1)
        zeros = (Decimal(0),) * month_end(day).day
        history.append(SpendingHistoryMonth(day, zeros, zeros))
    for start, expected in [
        (date(2026, 12, 1), 0),
        (date(2027, 1, 1), None),
        (date(2027, 2, 1), 0),
    ]:
        result = LedgerBudgetRepository._forecast_scopes(
            rows=[],
            history=history,
            commitments=commitments,
            period_start=start,
            period_end=month_end(start),
            as_of=today,
            currency="HKD",
            category_allocations={str(i.root): Decimal(0)},
            tag_allocations={
                "Fixed Expenses": Decimal(0),
                "Daily Expenses": Decimal(0),
            },
            total_allocation=Decimal(0),
        )
        for item in [
            result["total"],
            result["categories"][str(i.root)],
            result["tags"]["Fixed Expenses"],
        ]:
            assert item["projected_month_end_amount"] == expected
        assert result["tags"]["Daily Expenses"]["projected_month_end_amount"] == 0
