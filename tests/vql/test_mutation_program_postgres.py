"""Dependent domain commands use one transaction, typed fields and one proof."""

import os

import pytest
from sqlalchemy import event, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import AccountModel, CategoryModel, CurrentTransactionModel

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


def program(count=1):
    return {
        "commands": [
            {
                "name": "transactions",
                "domain": "transaction",
                "action": "insert",
                "parameters": {
                    "rows": [
                        {
                            "type": "expense",
                            "source_account_id": "pending",
                            "category_id": "pending",
                            "date": "2026-09-21",
                            "amount": "1.23",
                            "currency": "HKD",
                            "description": f"Atomic row {i}",
                        }
                        for i in range(count)
                    ]
                },
                "bindings": {
                    **{
                        f"/rows/{i}/source_account_id": "vql://steps/accounts#/rows/0/id"
                        for i in range(count)
                    },
                    **{
                        f"/rows/{i}/category_id": "vql://steps/categories#/rows/0/id"
                        for i in range(count)
                    },
                },
            },
            {
                "name": "accounts",
                "domain": "account",
                "action": "insert",
                "parameters": {
                    "rows": [
                        {
                            "name": "Atomic account",
                            "currency_code": "HKD",
                            "opening_balance": "10000",
                        }
                    ]
                },
            },
            {
                "name": "categories",
                "domain": "category",
                "action": "insert",
                "parameters": {"rows": [{"name": "Atomic category"}]},
            },
        ]
    }


@pytest.mark.parametrize("count", [1, 2000])
async def test_dependent_set_commands_commit_once_with_sources(card_case, count):
    from time import perf_counter

    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    db = await initialize_ledger_engine()
    commits = []

    def commit(_conn):
        commits.append(True)

    event.listen(db.sync_engine, "commit", commit)
    start = perf_counter()
    try:
        result = await executor.execute(program(count))
    finally:
        event.remove(db.sync_engine, "commit", commit)
    print({"rows": count, "seconds": perf_counter() - start, "commits": len(commits)})
    assert len(commits) == 1
    assert len(result["sources"]) == 3
    assert len(result["items"]["transactions"]["rows"]) == count
    account = result["sources"][0]["data"]["accounts"][0]["id"]
    category = result["sources"][1]["data"]["items"][0]["id"]
    assert all(
        row["account_id"] == account and row["category_id"] == category
        for row in result["sources"][2]["data"]["items"]
    )
    assert_proof(result, "transactions")
    from decimal import Decimal

    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.vql import build_domain_engine

    service = build_domain_engine(card_case["transactions"]._market_data_provider)
    query_started = perf_counter()
    analysis = await service.execute(
        {
            "queries": [
                {
                    "name": "posted",
                    "domain": "transaction",
                    "parameters": {"as_of": "2026-09-21"},
                }
            ],
            "windows": [
                {
                    "name": "running",
                    "source": "posted",
                    "order_by": [{"field": "transaction_id"}],
                    "functions": [
                        {"name": "running_amount", "op": "sum", "field": "amount"},
                        {"name": "running_count", "op": "count"},
                    ],
                }
            ],
            "views": [
                {
                    "name": "last",
                    "source": "running",
                    "order_by": [{"field": "transaction_id", "descending": True}],
                    "limit": 1,
                    "columns": ["running_amount", "running_count"],
                }
            ],
        }
    )
    print({"rows": count, "running_query_seconds": perf_counter() - query_started})
    row = scalar_datasets(analysis)["last"]["rows"][0]
    assert Decimal(row["running_amount"]) == Decimal("1.23") * count
    assert Decimal(row["running_count"]) == count
    assert_proof(analysis, "last")


async def test_dependent_failure_rolls_back_all_prior_domains(card_case):
    request = program()
    request["commands"][0]["parameters"]["rows"][0]["currency"] = "USD"
    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    with pytest.raises(ValueError):
        await executor.execute(request)
    async with session_scope() as session:
        assert not (
            await session.scalars(
                select(AccountModel).where(AccountModel.name == "Atomic account")
            )
        ).all()
        assert not (
            await session.scalars(
                select(CategoryModel).where(CategoryModel.name == "Atomic category")
            )
        ).all()
        assert not (
            await session.scalars(
                select(CurrentTransactionModel).where(
                    CurrentTransactionModel.description == "Atomic row 0"
                )
            )
        ).all()


async def test_cancelled_program_rolls_back_every_completed_command(card_case):
    import asyncio
    from contextlib import asynccontextmanager
    from dataclasses import replace

    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    original = executor.commands["transaction", "insert"]
    pending = asyncio.Event()

    @asynccontextmanager
    async def pause(parameters):
        async with original.execute(parameters) as data:
            pending.set()
            await asyncio.Event().wait()
            yield data

    executor.commands["transaction", "insert"] = replace(original, execute=pause)
    task = asyncio.create_task(executor.execute(program()))
    await pending.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    async with session_scope() as session:
        assert not (
            await session.scalars(
                select(AccountModel).where(AccountModel.name == "Atomic account")
            )
        ).all()
        assert not (
            await session.scalars(
                select(CategoryModel).where(CategoryModel.name == "Atomic category")
            )
        ).all()
        assert not (
            await session.scalars(
                select(CurrentTransactionModel).where(
                    CurrentTransactionModel.description == "Atomic row 0"
                )
            )
        ).all()


async def test_dependency_cycle_and_invalid_coordinates_do_not_start_transaction(
    card_case,
):
    from graphlib import CycleError

    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    request = program()
    request["commands"][1]["bindings"] = {
        "/rows/0/name": "vql://steps/transactions#/rows/0/description"
    }
    with pytest.raises(CycleError):
        await executor.execute(request)
    request = program()
    request["commands"][0]["bindings"]["/rows/0/category_id"] = (
        "vql://steps/categories#/rows/-1/id"
    )
    with pytest.raises(ValueError, match="zero-based"):
        await executor.execute(request)
