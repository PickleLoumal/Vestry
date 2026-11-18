"""Category hierarchy, visibility and statistics execute in the ledger database."""

import os
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import event

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import initialize_ledger_engine, session_scope
from vestry.ledger.models import CategoryModel
from vestry.ledger.repositories.category import LedgerCategoryRepository

card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


async def categories(case):
    async with session_scope() as session:
        a = CategoryModel(
            ledger_id=case["ledger"],
            name="A",
            type="expense",
            sort_order=1,
            color="#112233",
        )
        b = CategoryModel(
            ledger_id=case["ledger"], name="B", type="expense", sort_order=0
        )
        internal = CategoryModel(
            ledger_id=case["ledger"],
            name=" FX_FEE ",
            type="expense",
            is_budgetable=False,
        )
        session.add_all([a, b, internal])
        await session.flush()
        leaf = CategoryModel(
            ledger_id=case["ledger"], name="餐饮", type="expense", parent_id=a.id
        )
        archived = CategoryModel(
            ledger_id=case["ledger"],
            name="Archived",
            type="expense",
            parent_id=b.id,
            archived_at=datetime.now(UTC),
        )
        session.add_all([leaf, archived])
        await session.flush()
        return {
            "a": str(a.id),
            "b": str(b.id),
            "leaf": str(leaf.id),
            "archived": str(archived.id),
        }


async def test_category_list_excludes_internal_fx_fee_and_preserves_full_hierarchy(
    card_case,
):
    ids = await categories(card_case)
    repository = LedgerCategoryRepository()
    rows = await repository.list_categories()
    assert not any(row["name"].strip().casefold() == "fx_fee" for row in rows)
    selected = {row["id"]: row for row in rows if row["id"] in ids.values()}
    assert ids["archived"] not in selected
    assert selected[ids["leaf"]]["full_path"] == "A / 餐饮"
    assert selected[ids["leaf"]]["depth"] == 1
    assert selected[ids["leaf"]]["is_leaf"]
    assert not selected[ids["a"]]["is_leaf"]
    assert selected[ids["b"]]["is_leaf"]
    assert ids["archived"] in {
        row["id"] for row in await repository.list_categories(include_archived=True)
    }


async def test_category_list_includes_real_stats_and_sort_order_in_one_select(
    card_case,
):
    ids = await categories(card_case)
    await write(
        card_case, [payload(card_case, i, category_id=ids["a"]) for i in range(3)]
    )
    statements = []
    engine = await initialize_ledger_engine()

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        if (
            "visible_categories" in statement
            or "GROUP BY current_transactions.category_id" in statement
        ):
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        rows = await LedgerCategoryRepository().list_categories()
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", capture)
    assert len(statements) == 1
    assert "JOIN" in statements[0] and "count(" in statements[0]
    assert [row["name"] for row in rows if row["id"] in (ids["a"], ids["b"])] == [
        "B",
        "A",
    ]
    row = next(row for row in rows if row["id"] == ids["a"])
    assert row["color"] == "#112233" and row["sort_order"] == 1
    assert row["transaction_count"] == 3
    assert row["last_applied_at"] == datetime.combine(
        date(2026, 9, 21), datetime.min.time(), UTC
    )


async def test_vql_filters_computed_category_path_in_postgres(card_case):
    from tests.vql.test_domain_protocol import materialize
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
    from vestry.vql.results import result_observations

    ids = await categories(card_case)

    result = await build_domain_engine(None).execute(
        {
            "queries": [{"name": "categories", "domain": "category"}],
            "views": [
                {
                    "name": "leaves",
                    "source": "categories",
                    "where": [
                        {"field": "full_path", "op": "contains", "value": "A / 餐饮"}
                    ],
                }
            ],
            "outputs": ["leaves"],
        }
    )
    rows = scalar_datasets(result)["leaves"]["rows"]
    assert len(rows) == 1
    assert rows[0]["id"] == ids["leaf"]
    assert rows[0]["full_path"] == "A / 餐饮"
    assert rows[0]["depth"] == "1"
    assert rows[0]["sort_order"] == "0"
    assert rows[0]["transaction_count"] == "0"
    assert len(result["sources"][0]["data"]["items"]) == 1
    assert set(rows[0]) == set(result["items"]["leaves"]["columns"])
    snapshot, projected = materialize(result)
    answer = AnswerAttributor.compile_results(
        references=(projected["items"]["leaves"]["ref"],),
        evidence=snapshot,
    )
    source = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments=result["plan"],
        payload=materialize_tool_evidence(
            "vql", result, ToolEvidenceSpec(extractors=(result_observations,))
        ).payload,
    )
    report = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(source,)
    )
    assert report.status == "passed", report.model_dump(mode="json")


@pytest.mark.parametrize(
    "domain,parameters",
    [
        ("account", {}),
        ("subscription", {"as_of": "2026-10-03"}),
        ("installment", {}),
        ("goal", {}),
    ],
)
async def test_domain_identity_predicates_are_executed_before_enrichment(
    card_case, domain, parameters
):
    result = await build_domain_engine(
        card_case["transactions"]._market_data_provider
    ).execute(
        {
            "queries": [{"name": "source", "domain": domain, "parameters": parameters}],
            "views": [
                {
                    "name": "empty",
                    "source": "source",
                    "where": [{"field": "id", "value": "absent"}],
                }
            ],
            "outputs": ["empty"],
        }
    )
    assert scalar_datasets(result)["empty"]["rows"] == []


@pytest.mark.parametrize("detail", ["name", "full_path"])
async def test_category_id_filters_and_projects_one_stored_identity(card_case, detail):
    ids = await categories(card_case)
    engine = build_domain_engine(None)
    relation = engine.catalog.resolve("category")
    assert relation.describe()["grain"] == ["category_id"]
    assert "category_id" in relation.describe()["default_columns"]
    program = {
        "queries": [{"name": "tree", "domain": "category"}],
        "views": [
            {
                "name": "leaf",
                "source": "tree",
                "where": [{"field": "category_id", "value": ids["leaf"]}],
                "columns": ["category_id", "id", detail],
            }
        ],
        "outputs": ["leaf"],
    }
    result = await engine.execute(program)
    assert scalar_datasets(result)["leaf"]["rows"] == [
        {
            "category_id": ids["leaf"],
            "id": ids["leaf"],
            detail: "餐饮" if detail == "name" else "A / 餐饮",
        }
    ]
    cells = result["items"]["leaf"]["rows"][0]["cells"]
    assert cells["id"] == cells["category_id"]
    capture = result["sources"][0]["data"]["items"]
    assert len(capture) == 1 and capture[0]["id"] == ids["leaf"]
    assert "category_id" not in capture[0]
