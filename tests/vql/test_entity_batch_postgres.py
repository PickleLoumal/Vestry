"""Native set commands preserve domain semantics and return bound records."""

import os
from collections import Counter
from dataclasses import replace

import pytest
from sqlalchemy import event, func, select

from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql_commands import build_command_executor
from vestry.attribution.anchors import result_anchor
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import AccountModel, CategoryModel
from vestry.runtime.loop.execution import _compile_answer_for_delivery

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def test_account_set_is_one_write_with_native_table_evidence(card_case):
    case = card_case
    executor = build_command_executor(case["transactions"]._market_data_provider)
    engine = await initialize_ledger_engine()
    statements = []

    def observe(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement.split()[0].upper())

    event.listen(engine.sync_engine, "before_cursor_execute", observe)
    try:
        result = await executor.execute(
            {
                "domain": "account",
                "action": "insert",
                "parameters": {
                    "rows": [
                        {
                            "name": f"Account {i}",
                            "currency_code": "HKD",
                            "opening_balance": "100.01",
                        }
                        for i in range(100)
                    ]
                },
            }
        )
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", observe)
    counts = Counter(statements)
    assert counts["SELECT"] < 20, counts
    assert counts["INSERT"] == 1, counts
    assert "SAVEPOINT" not in counts
    rows = result["sources"][0]["data"]["accounts"]
    assert len(rows) == 100
    assert all(str(row["current_balance"]) == "100.01" for row in rows)
    snapshot, model = materialize(result)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert len(answer.document.blocks[0].rows) == 100
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings})
        == 400
    )


async def test_category_sets_preserve_hierarchy_and_rollback_together(card_case):
    case = card_case
    executor = build_command_executor(case["transactions"]._market_data_provider)

    async def insert(rows):
        return await executor.execute(
            {"domain": "category", "action": "insert", "parameters": {"rows": rows}}
        )

    root = await insert([{"name": "Food"}, {"name": "Travel"}])
    roots = root["sources"][0]["data"]["items"]
    result = await insert([{"name": "Dining", "parent_id": row["id"]} for row in roots])
    rows = result["sources"][0]["data"]["items"]
    assert [row["full_path"] for row in rows] == ["Food / Dining", "Travel / Dining"]
    with pytest.raises(ValueError, match="unique within the same parent"):
        await insert([{"name": "New"}, {"name": "Dining", "parent_id": roots[0]["id"]}])
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(CategoryModel)
                .where(CategoryModel.ledger_id == case["ledger"])
            )
            == 4
        )
    snapshot, model = materialize(result)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert len(answer.document.blocks[0].rows) == 2
    assert (
        len({b.evidence_id for e in answer.attribution.edges for b in e.bindings}) == 6
    )


async def test_entity_evidence_failure_rolls_back_native_write(card_case):
    case = card_case
    executor = build_command_executor(case["transactions"]._market_data_provider)

    def fail(_data):
        raise ValueError("Cannot construct evidence")

    executor.commands["account", "insert"] = replace(
        executor.commands["account", "insert"], extractors=(fail,)
    )
    with pytest.raises(ValueError, match="Cannot construct evidence"):
        await executor.execute(
            {
                "domain": "account",
                "action": "insert",
                "parameters": {
                    "rows": [{"name": "Rolled back", "currency_code": "USD"}]
                },
            }
        )
    async with session_scope() as session:
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AccountModel)
                .where(
                    AccountModel.ledger_id == case["ledger"],
                    AccountModel.name == "Rolled back",
                )
            )
            == 0
        )


async def test_category_identity_includes_type_and_parent(card_case):
    executor = build_command_executor(card_case["transactions"]._market_data_provider)
    result = await executor.execute(
        {
            "domain": "category",
            "action": "insert",
            "parameters": {
                "rows": [
                    {"name": "Settlement", "category_type": "income"},
                    {"name": "Settlement", "category_type": "expense"},
                ]
            },
        }
    )
    rows = result["sources"][0]["data"]["items"]
    assert {r["type"] for r in rows} == {"income", "expense"}
    assert len({r["id"] for r in rows}) == 2
    snapshot, model = materialize(result)
    answer = _compile_answer_for_delivery(
        draft=result_anchor(model["items"]["written"]["ref"]),
        snapshot=snapshot,
        visibility="user",
    )
    assert len(answer.document.blocks[0].rows) == 2
