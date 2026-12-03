"""Independent native inserts fuse into one set without losing step identities."""

import json
import os
from collections import Counter
from decimal import Decimal
from time import perf_counter

import pytest
from sqlalchemy import event, func, select

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.application.services.vql_commands import build_command_executor
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import AccountModel, CategoryModel, CurrentTransactionModel

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize("domain", ["account", "category", "transaction"])
@pytest.mark.parametrize("count", [2, 2000])
async def test_many_steps_share_one_committed_set_and_exact_sources(
    card_case, domain, count
):
    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    engine = await initialize_ledger_engine()
    calls, commits = [], []
    native = executor.commands[domain, "insert"].execute
    from contextlib import asynccontextmanager
    from dataclasses import replace

    @asynccontextmanager
    async def observed(values):
        calls.append(len(values.rows))
        async with native(values) as result:
            yield result

    executor.commands[domain, "insert"] = replace(
        executor.commands[domain, "insert"], execute=observed
    )
    statements = Counter()

    def observe(_conn, _cursor, sql, *_args):
        statements[sql.split()[0].upper()] += 1

    def committed(_conn):
        commits.append(True)

    commands = []
    for i in range(count):
        if domain == "account":
            row = {
                "name": f"Fused {i}",
                "currency_code": "HKD",
                "opening_balance": "1.23",
            }
        elif domain == "category":
            row = {"name": f"Fused {i}"}
        else:
            row = {
                "type": "expense",
                "source_account_id": card_case["cash"],
                "date": "2026-09-21",
                "description": f"Fused {i}",
                "amount": "1.23",
                "currency": "HKD",
                "category_id": card_case["expense_category"],
                "tags": ["Daily Expenses", f"tag-{i}"],
                "sources": [
                    {
                        "provider": "fusion-test",
                        "external_id": str(i),
                        "data": {"ordinal": i},
                    }
                ],
            }
        commands.append(
            {
                "name": f"step{i}",
                "domain": domain,
                "action": "insert",
                "parameters": {"rows": [row]},
            }
        )
    event.listen(engine.sync_engine, "before_cursor_execute", observe)
    event.listen(engine.sync_engine, "commit", committed)
    started = perf_counter()
    try:
        bundle = await executor.execute(
            {
                "commands": commands,
                "outputs": [
                    "step0",
                    f"step{count - 1}",
                    *(
                        [
                            "step0_tags",
                            f"step{count - 1}_tags",
                            "step0_sources",
                            f"step{count - 1}_sources",
                        ]
                        if domain == "transaction"
                        else []
                    ),
                ],
            }
        )
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observe)
        event.remove(engine.sync_engine, "commit", committed)
    elapsed = perf_counter() - started
    print(
        {"domain": domain, "steps": count, "seconds": elapsed, "sql": dict(statements)}
    )
    assert calls == [count]
    assert len(commits) == 1
    assert len(bundle["sources"]) == 1
    datasets = scalar_datasets(bundle)
    for i in [0, count - 1]:
        rows = datasets[f"step{i}"]["rows"]
        assert len(rows) == 1
        assert (
            rows[0]["description" if domain == "transaction" else "name"]
            == f"Fused {i}"
        )
        assert_proof(bundle, f"step{i}")
        if domain == "transaction":
            assert datasets[f"step{i}_tags"]["rows"] == [
                {"transaction_id": rows[0]["transaction_id"], "tag": "Daily Expenses"},
                {"transaction_id": rows[0]["transaction_id"], "tag": f"tag-{i}"}
            ]
            sources = datasets[f"step{i}_sources"]["rows"]
            assert len(sources) == 1 and sources[0]["external_id"] == str(i)
            assert sources[0]["transaction_id"] == rows[0]["transaction_id"]
            assert json.loads(sources[0]["data_json"]) == {"ordinal": i}
    if domain == "category":
        assert statements["INSERT"] == 1
    elif domain == "account":
        # SQLAlchemy's ordinary insertmanyvalues uses 1,000-row pages.
        # This is two set inserts, not a return to one INSERT per account.
        assert statements["INSERT"] <= 2
    async with session_scope() as session:
        model = {
            "account": AccountModel,
            "category": CategoryModel,
            "transaction": CurrentTransactionModel,
        }[domain]
        predicate = (
            model.description.like("Fused %")
            if domain == "transaction"
            else model.name.like("Fused %")
        )
        assert (
            await session.scalar(
                select(func.count()).select_from(model).where(predicate)
            )
            == count
        )
    if domain == "transaction":
        cash = await card_case["accounts"].get_account_by_id(card_case["cash"])
        assert (
            Decimal(str(cash["current_balance"]))
            == Decimal("5000") - Decimal("1.23") * count
        )


async def test_failed_member_rolls_back_the_fused_set(card_case):
    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    with pytest.raises(ValueError, match="unique within the same parent"):
        await executor.execute(
            {
                "commands": [
                    {
                        "name": name,
                        "domain": "category",
                        "action": "insert",
                        "parameters": {"rows": [{"name": "Duplicate fused"}]},
                    }
                    for name in ("first", "second")
                ]
            }
        )
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(CategoryModel)
                .where(CategoryModel.name == "Duplicate fused")
            )
            == 0
        )


async def test_2000_steps_fuse_after_resolving_account_and_category_dependencies(
    card_case,
):
    from contextlib import asynccontextmanager
    from dataclasses import replace

    from tests.vql.test_mutation_program_postgres import program

    request = program(2000)
    template = request["commands"].pop(0)
    for index, row in enumerate(template["parameters"]["rows"]):
        request["commands"].append(
            {
                "name": f"row{index}",
                "domain": "transaction",
                "action": "insert",
                "parameters": {"rows": [row]},
                "bindings": {
                    "/rows/0/" + field: template["bindings"][f"/rows/{index}/{field}"]
                    for field in ("source_account_id", "category_id")
                },
            }
        )
    request["outputs"] = ["accounts", "categories", "row0", "row1999"]
    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    command = executor.commands["transaction", "insert"]
    calls = []

    @asynccontextmanager
    async def observed(values):
        calls.append(len(values.rows))
        async with command.execute(values) as data:
            yield data

    executor.commands["transaction", "insert"] = replace(command, execute=observed)
    bundle = await executor.execute(request)
    assert calls == [2000]
    assert len(bundle["sources"]) == 3
    data = scalar_datasets(bundle)
    account = data["accounts"]["rows"][0]["id"]
    category = data["categories"]["rows"][0]["category_id"]
    for name in ("row0", "row1999"):
        row = data[name]["rows"][0]
        assert row["source_account_id"] == account and row["category_id"] == category
        assert_proof(bundle, name)
    assert len(bundle["sources"][2]["data"]["items"]) == 2000
