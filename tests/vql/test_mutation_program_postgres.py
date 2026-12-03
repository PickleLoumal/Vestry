"""Dependent domain commands use one transaction, typed fields and one proof."""

import os
from decimal import Decimal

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
                            "tags": ["Daily Expenses"],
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
                        f"/rows/{i}/category_id": "vql://steps/categories#/rows/0/category_id"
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
        row["source_account_id"] == account and row["category_id"] == category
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
        "vql://steps/categories#/rows/-1/category_id"
    )
    with pytest.raises(ValueError, match="zero-based"):
        await executor.execute(request)


async def test_cash_income_receipts_and_posted_rows_use_identical_fields(card_case):
    from tests.support.vql_projection import scalar_datasets
    from vestry.application.services.vql import build_domain_engine

    provider = card_case["transactions"]._market_data_provider
    executor = build_command_executor(provider)
    engine = build_domain_engine(provider)
    receipt = executor.commands["transaction", "insert"]
    posted = engine.catalog.resolve("transaction")
    assert receipt.columns == {f: posted.columns[f] for f in receipt.columns}
    rows = [
        {
            "transaction_type": "income",
        "category_id": card_case["income_category"],
            "transaction_date": "2026-10-03",
            "source_account_id": "pending",
            "amount": amount,
            "currency": currency,
            "description": "Cash income",
        }
        for currency, amount in [
            ("EUR", "70"),
            ("EUR", "15"),
            ("EUR", "500"),
            ("GBP", "60"),
        ]
    ]
    result = await executor.execute(
        {
            "commands": [
                {
                    "name": "accounts",
                    "domain": "account",
                    "action": "insert",
                    "parameters": {
                        "rows": [
                            {"name": f"{ccy} cash", "currency_code": ccy}
                            for ccy in ("EUR", "GBP")
                        ]
                    },
                },
                {
                    "name": "income",
                    "domain": "transaction",
                    "action": "insert",
                    "parameters": {"rows": rows},
                    "bindings": {
                        f"/rows/{i}/source_account_id": f"vql://steps/accounts#/rows/{int(row['currency'] == 'GBP')}/id"
                        for i, row in enumerate(rows)
                    },
                },
            ]
        }
    )
    datasets = scalar_datasets(result)
    accounts = {r["currency_code"]: r["id"] for r in datasets["accounts"]["rows"]}
    written = datasets["income"]["rows"]
    assert sorted((r["currency"], Decimal(r["amount"])) for r in written) == sorted(
        (r["currency"], Decimal(r["amount"])) for r in rows
    )
    assert all(r["source_account_id"] == accounts[r["currency"]] for r in written)
    assert all(r["destination_account_id"] is None for r in written)
    query = await engine.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "income",
                    "source": "tx",
                    "where": [{"field": "transaction_type", "value": "income"}],
                    "order_by": [{"field": "transaction_date", "descending": True}],
                    "columns": list(receipt.columns),
                    "limit": 15,
                }
            ],
            "outputs": ["income"],
        }
    )
    read = scalar_datasets(query)["income"]["rows"]
    assert len(read) == len(written) == 4
    assert {r["transaction_id"]: r for r in read} == {
        r["transaction_id"]: r for r in written
    }
    assert_proof(result, "income")
    assert_proof(query, "income")


async def test_recover_committed_write_after_publication_failure_without_another_insert(
    card_case,
):
    from dataclasses import replace
    from unittest.mock import AsyncMock

    from sqlalchemy import func

    from tests.support.vql_publication import NativeRuntime
    from vestry.application.services.vql import build_domain_engine
    from vestry.orchestrator.vql_runtime import CommittedResultError, publish_vql_result
    from vestry.query_session import QuerySession, query_session_scope

    provider = card_case["transactions"]._market_data_provider
    runtime = NativeRuntime(build_domain_engine(provider))
    executor = build_command_executor(provider)
    request = program()
    with query_session_scope(QuerySession(), "ledger"):
        bundle = await executor.execute(request)
        failed = replace(
            runtime.context, publish_result=AsyncMock(side_effect=OSError("offline"))
        )
        with pytest.raises(CommittedResultError) as caught:
            await publish_vql_result(request, bundle, failed)
        assert caught.value.details["committed"]
        saved = caught.value.details["result_ids"]["transactions"]
        recovered = await runtime.query(
            {"reuse": [{"name": "receipt", "result_id": saved}], "outputs": ["receipt"]}
        )
        assert recovered.result["items"]["receipt"]["row_count"]["value"] == "1"
    async with session_scope() as db:
        assert (
            await db.scalar(
                select(func.count())
                .select_from(CurrentTransactionModel)
                .where(
                    CurrentTransactionModel.ledger_id == card_case["ledger"],
                    CurrentTransactionModel.description == "Atomic row 0",
                )
            )
            == 1
        )
