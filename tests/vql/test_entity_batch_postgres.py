"""Native set commands preserve domain semantics and return bound records."""

import os
from collections import Counter
from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import event, func, select

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import materialize
from vestry.application.services.vql import build_vql_engines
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
                "commands": [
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
                ]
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


async def test_account_write_receipt_and_both_read_paths_share_fields(
    card_case, monkeypatch
):
    from vestry.ledger.repositories.account import LedgerAccountRepository

    query, commands = build_vql_engines(
        card_case["transactions"]._market_data_provider, None
    )
    result = await commands.execute(
        {
            "commands": [
                {
                    "domain": "account",
                    "action": "insert",
                    "parameters": {
                        "rows": [
                            {
                                "name": "EUR test wallet",
                                "account_type": "asset",
                                "currency_code": "EUR",
                                "opening_balance": "123.45",
                                "opening_balance_as_of": "2026-10-01",
                                "notes": "receipt only",
                            }
                        ]
                    },
                }
            ]
        }
    )
    receipt = scalar_datasets(result)["written"]
    (row,) = receipt["rows"]
    assert row["notes"] == "receipt only"
    assert "type" not in row and "current_balance_reporting" not in receipt["columns"]

    def unexpected_profile(*_args, **_kwargs):
        pytest.fail("A native-currency position requested presentation-only card data")

    monkeypatch.setattr(
        LedgerAccountRepository, "_serialize_credit_card_profile", unexpected_profile
    )
    fields = ["id", "account_type", "currency_code", "opening_balance_as_of"]
    where = [
        {"field": "account_type", "value": "asset"},
        {"field": "currency_code", "value": "EUR"},
        {"field": "opening_balance_as_of", "op": "gte", "value": "2026-10-01"},
    ]
    for columns in (fields, [*fields, "posted_balance", "current_balance"]):
        found = await query.execute(
            {
                "queries": [{"name": "accounts", "domain": "account"}],
                "views": [
                    {
                        "name": "matched",
                        "source": "accounts",
                        "where": where,
                        "columns": columns,
                    }
                ],
            }
        )
        table = scalar_datasets(found)["matched"]
        (matched,) = table["rows"]
        assert matched == {key: row[key] for key in columns}
    assert row["account_type"] == "asset" and row["currency_code"] == "EUR"
    assert str(row["opening_balance_as_of"]) == "2026-10-01"
    assert receipt["columns"]["opening_balance_as_of"]["format"] == "date"
    for name in ("posted_balance", "current_balance"):
        assert Decimal(row[name]) == Decimal("123.45")
        for shape in (
            commands.commands["account", "insert"],
            query.catalog.resolve("account"),
        ):
            assert shape.columns[name]["currency_field"] == "currency_code"


async def test_category_sets_preserve_hierarchy_and_rollback_together(card_case):
    case = card_case
    executor = build_command_executor(case["transactions"]._market_data_provider)

    async def insert(rows):
        return await executor.execute(
            {"commands": [{"domain": "category", "action": "insert", "parameters": {"rows": rows}}]}
        )

    root = await insert([{"name": "Food"}, {"name": "Travel"}])
    roots = root["sources"][0]["data"]["items"]
    result = await insert([{"name": "Dining", "parent_id": row["id"]} for row in roots])
    rows = result["sources"][0]["data"]["items"]
    assert [row["full_path"] for row in rows] == ["Food / Dining", "Travel / Dining"]
    category_ids = select(CategoryModel.id).where(
        CategoryModel.ledger_id == case["ledger"]
    )
    async with session_scope() as session:
        before = set(await session.scalars(category_ids))
    with pytest.raises(ValueError, match="unique within the same parent"):
        await insert([{"name": "New"}, {"name": "Dining", "parent_id": roots[0]["id"]}])
    async with session_scope() as session:
        assert set(await session.scalars(category_ids)) == before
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
                "commands": [
                    {
                        "domain": "account",
                        "action": "insert",
                        "parameters": {
                            "rows": [{"name": "Rolled back", "currency_code": "USD"}]
                        },
                    }
                ]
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
            "commands": [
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
            ]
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
