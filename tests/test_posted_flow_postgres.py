"""Canonical economic selections execute on stored journal postings."""

import os
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from vestry.ledger.db import session_scope
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.services.posted_flow import posted_flow_relation

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_sql_selects_budget_ei_tags_and_dates_before_returning_rows(card_case):
    case = card_case
    for label, amount, changes in (
        ("budget", "35.5", {"exclude_from_budget": True, "tags": ["Daily Expenses"]}),
        ("ei", "12", {"exclude_from_ei": True, "tags": ["Fixed Expenses"]}),
        ("outside", "99", {"date": "2026-10-02", "tags": ["Daily Expenses"]}),
    ):
        await case["transactions"].create(
            {
                "type": "expense",
                "category_id": case["expense_category"],
                "source_account_id": case["cash"],
                "amount": amount,
                "currency": "HKD",
                "date": "2026-09-21",
                "description": label,
                **changes,
            }
        )
    # A transfer fee is an economic expense even when the transfer has only a user label.
    await case["transactions"].create(
        {
            "type": "transfer",
            "source_account_id": case["cash"],
            "destination_account_id": case["card"],
            "amount": "100",
            "currency": "HKD",
            "date": "2026-09-21",
            "description": "visible",
            "fx_fee_amount": "20",
            "fx_fee_currency": "HKD",
            "tags": ["project"],
        }
    )
    repo = LedgerAnalyticsRepository(
        ledger_id=str(case["ledger"]),
        market_data_provider=case["transactions"]._market_data_provider,
    )
    common = {
        "ledger_id": case["ledger"],
        "base_currency": "HKD",
        "end_bound": date(2026, 9, 30),
        "tx_type": "expense",
    }
    async with session_scope() as session:
        budget = await repo.load_posted_flow_rows(
            session=session, **common, respect_budget_exclusion=True
        )
        ei = await repo.load_posted_flow_rows(
            session=session, **common, respect_ei_exclusion=True
        )
        untagged = await repo.load_posted_flow_rows(
            session=session, **common, tag="__untagged__"
        )
        tagged = await repo.load_posted_flow_rows(
            session=session, **common, tag=["Daily Expenses", "Fixed Expenses"]
        )
        excluded = await repo.load_posted_flow_rows(
            session=session, **common, tag="Daily Expenses", tag_operator="not"
        )
    assert {r["description"] for r in budget} == {"ei", "visible"}
    assert {r["description"] for r in ei} == {"budget", "visible"}
    assert [r["description"] for r in untagged] == ["visible"]
    assert {r["description"] for r in tagged} == {"budget", "ei"}
    assert {r["description"] for r in excluded} == {"ei", "visible"}


@pytest.mark.parametrize("excluded", [False, True])
async def test_transfer_principal_never_enters_economic_aggregate(card_case, excluded):
    case = card_case
    await case["transactions"].create(
        {
            "type": "transfer",
            "source_account_id": case["cash"],
            "destination_account_id": case["card"],
            "amount": "100",
            "currency": "HKD",
            "date": "2026-09-21",
            "description": "Transfer with fee",
            "fx_fee_amount": "3",
            "fx_fee_currency": "HKD",
            "exclude_from_budget": excluded,
        }
    )
    async with session_scope() as session:
        relation = posted_flow_relation(
            ledger_id=case["ledger"],
            economic_only=True,
            respect_budget_exclusion=True,
        ).subquery()
        rows = (await session.execute(select(relation))).mappings().all()
        total = await session.scalar(select(func.sum(relation.c.amount_signed)))
    assert total == (None if excluded else Decimal(-3))
    assert [row["posting_role"] for row in rows] == (
        [] if excluded else ["transfer_fee"]
    )


async def test_only_current_posted_revision_is_in_native_relation(card_case):
    case = card_case
    result = await case["transactions"].create(
        {
            "type": "expense",
            "category_id": case["expense_category"],
            "tags": ["Daily Expenses"],
            "source_account_id": case["cash"],
            "amount": "5",
            "currency": "HKD",
            "date": "2026-09-21",
            "description": "Revision",
        }
    )
    identifier = result["transaction"]["id"]
    await case["transactions"].revise(identifier, {"amount": "9"})
    async with session_scope() as session:
        relation = posted_flow_relation(
            ledger_id=case["ledger"], economic_only=True
        ).subquery()
        assert await session.scalar(
            select(func.sum(relation.c.amount_signed))
        ) == Decimal(-9)
    await case["transactions"].void(identifier)
    async with session_scope() as session:
        relation = posted_flow_relation(
            ledger_id=case["ledger"], economic_only=True
        ).subquery()
        assert await session.scalar(select(func.count()).select_from(relation)) == 0
