"""Production source SELECTs execute with their complete selected provenance."""

import json
import os
import time
from decimal import Decimal

import pytest
from sqlalchemy import event

from tests.support.vql_projection import runtime_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_domain_protocol import materialize
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.category import LedgerCategoryRepository

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


def replay(bundle):
    snapshot, projection = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=tuple(item["ref"] for item in projection["items"].values()),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    report = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )

    expected = (
        "passed"
        if any(
            binding.value_mention_ids
            for edge in answer.attribution.edges
            for binding in edge.bindings
        )
        else "not_applicable"
    )
    assert report.status == expected, report.model_dump(mode="json")
    return report


async def test_production_join_aggregate_pushes_into_source_and_keeps_all_members(
    card_case, monkeypatch
):
    case = card_case
    await write(
        case,
        [
            payload(
                case,
                i,
                sources=[
                    {
                        "provider": "statement",
                        "external_id": f"row-{i}",
                        "data": {
                            "original": f"原始 {i}",
                            "nested": [None, {"amount": "1.23"}],
                        },
                    }
                ],
            )
            for i in range(2000)
        ],
    )
    repo = LedgerCategoryRepository()
    await repo.create_many(
        [{"name": f"row-{i}", "category_type": "expense"} for i in range(0, 2000, 10)]
    )
    service = build_domain_engine(case["transactions"]._market_data_provider)
    db = await initialize_ledger_engine()
    statements = []

    def observe(_conn, _cursor, sql, _parameters, _context, _many):
        statements.append(sql)

    def no_materialized_source(*_args, **_kwargs):
        raise AssertionError("Source rows must not be rebound as value arrays")

    monkeypatch.setattr(
        "vestry.postgres_relations.PostgresRelations.bind_values",
        no_materialized_source,
    )
    event.listen(db.sync_engine, "before_cursor_execute", observe)
    started = time.perf_counter()
    try:
        bundle = await service.execute(
            {
                "queries": [
                    {"name": "sources", "domain": "transaction", "view": "sources"},
                    {"name": "categories", "domain": "category"},
                ],
                "joins": [
                    {
                        "name": "matched",
                        "left": "sources",
                        "right": "categories",
                        "on": {"external_id": "name"},
                        "cardinality": "one_to_one",
                    }
                ],
                "views": [
                    {
                        "name": "selected",
                        "source": "matched",
                        "where": [
                            {
                                "field": "right.name",
                                "op": "in",
                                "value": [f"row-{i}" for i in range(0, 2000, 100)],
                            }
                        ],
                        "group_by": ["right.category_type"],
                        "aggregates": [{"name": "records", "op": "count"}],
                    }
                ],
                "outputs": ["selected"],
            }
        )
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observe)
    elapsed = (time.perf_counter() - started) * 1000
    data = runtime_datasets(bundle)
    assert Decimal(data["selected"]["rows"][0]["records"]["value"]) == 20
    captures = {source["producer"]: source for source in bundle["sources"]}
    assert len(captures["transaction.sources"]["data"]["items"]) == 20
    assert len(captures["categories"]["data"]["items"]) == 20
    for row in captures["transaction.sources"]["data"]["items"]:
        assert json.loads(row["data_json"])["nested"] == [None, {"amount": "1.23"}]
    sql = [s for s in statements if "ROW_TO_JSON" in s.upper()]
    assert len(sql) == 1
    assert "GROUP BY" in sql[0] and "JOIN" in sql[0] and "WHERE" in sql[0]
    assert "UNNEST" not in sql[0]
    report = replay(bundle)
    print(
        json.dumps(
            {
                "source_rows": 2000,
                "selected_rows": 20,
                "query_ms": elapsed,
                "sql_count": len(statements),
                "source_sql": sql,
                "proof": report.model_dump(mode="json"),
            },
            ensure_ascii=False,
        )
    )


async def test_native_source_aliases_share_capture_and_metric_consumes_sql_reduction(
    card_case,
):
    repo = LedgerCategoryRepository()
    await repo.create_many(
        [
            {"name": "Native A", "category_type": "expense"},
            {"name": "Native B", "category_type": "expense"},
            {"name": "Native C", "category_type": "expense"},
        ]
    )
    service = build_domain_engine(card_case["transactions"]._market_data_provider)
    bundle = await service.execute(
        {
            "queries": [{"name": n, "domain": "category"} for n in ("a", "b")],
            "views": [
                {
                    "name": "first",
                    "source": "a",
                    "where": [{"field": "name", "value": "Native A"}],
                },
                {
                    "name": "second",
                    "source": "b",
                    "where": [{"field": "name", "value": "Native B"}],
                },
            ],
            "metrics": [
                {
                    "name": "total",
                    "expression": "count(first.category_id)+count(second.category_id)",
                }
            ],
            "outputs": ["first", "second", "total"],
        }
    )
    captures = [
        source for source in bundle["sources"] if source["producer"] == "categories"
    ]
    assert len(captures) == 1
    assert {r["name"] for r in captures[0]["data"]["items"]} == {"Native A", "Native B"}
    assert Decimal(runtime_datasets(bundle)["total"]["rows"][0]["value"]["value"]) == 2
    replay(bundle)
