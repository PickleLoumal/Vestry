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
    assert {r["business_tag"] for r in result.by_root[str(i.root)]} == {
        "Fixed Expenses"
    }
    assert str(transaction) in result.fixed_transaction_ids
    assert [r["due_date"].day for r in result.by_root[str(i.root)]] == [8, 15, 22, 29]
    assert sum(r["amount"] for r in result.by_root[str(i.root)]) == Decimal("624.0")
    i.fx.get_rate.assert_awaited_once()
    assert i.fx.get_rate.call_args.kwargs["as_of"] == TODAY


async def test_posted_identity_suppresses_pending_even_if_not_bound_yet(inventory):
    i = inventory
    key = f"subscription:{i.sub}:{i.rev}:2026-10-22"
    i.rows[CurrentTransactionModel] = [Row(id=uuid4(), external_ref=key)]
    result = await read(i)
    assert 22 not in [r["due_date"].day for r in result.by_root[str(i.root)]]


async def test_pause_removes_payable_obligations(inventory):
    i = inventory
    i.rows[SubscriptionPauseModel] = [
        Row(subscription_id=i.sub, paused_from=date(2026, 10, 10), resumed_on=None)
    ]
    result = await read(i)
    assert result.by_root == {}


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
    assert [r["due_date"].day for r in result.by_root[str(i.root)]] == [22, 29]


async def test_historical_query_does_not_backfill_current_schedule(inventory):
    result = await read(inventory, date(2026, 10, 10))
    assert not result.available
    assert result.by_root == {}


async def test_missing_fx_is_unavailable_not_zero(inventory):
    i = inventory
    i.fx.get_rate.side_effect = MissingFxRatesError([{"from": "USD", "to": "HKD"}])
    result = await read(i)
    assert str(i.root) in result.unavailable_roots
    assert result.by_root == {}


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
    assert len(result.by_root[str(i.root)]) == 1
    assert (
        result.by_root[str(i.root)][0]["amount"] == 100
    )  # fee is posted uncategorized
    assert result.by_root[str(i.root)][0]["due_date"].day == 21
    assert sum(item["amount"] for item in result.unscoped) == 20
    assert all(item["business_tag"] is None for item in result.unscoped)
    i.rows[InstallmentModel][0].exclude_from_budget = True
    excluded = await read(i)
    assert not excluded.by_root
    assert sum(item["amount"] for item in excluded.unscoped) == 20


async def test_repair_required_schedule_marks_category_unavailable(inventory):
    i = inventory
    i.rows[InstallmentModel] = [Row(category_id=i.leaf, status="needs_repair")]
    result = await read(i)
    assert str(i.root) in result.unavailable_roots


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
    assert not result.by_root
    assert len(result.unscoped) == 5
    assert {item["business_tag"] for item in result.unscoped} == {"Daily Expenses"}
    assert sum(item["amount"] for item in result.unscoped) == Decimal("780")
