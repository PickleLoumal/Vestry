"""The production transaction relation never loads a paginated financial DTO."""

import asyncio
import json
import os
import time
from decimal import Decimal

import pytest
from sqlalchemy import event

from tests.support.vql_projection import scalar_datasets
from tests.test_credit_card_lifecycle_postgres import TODAY
from tests.test_credit_card_lifecycle_postgres import card_case as _card_case
from tests.vql.test_native_sources_postgres import replay
from tests.vql.test_reconciliation_batch_postgres import (
    service as reconciliation_service,
)
from tests.vql.test_transaction_batch_postgres import payload, write
from vestry.application.services.vql import build_domain_engine
from vestry.ledger.db import initialize_ledger_engine
from vestry.ledger.repositories.category import LedgerCategoryRepository
from vestry.vql.observation_storage import observation_records


async def test_reconciliation_exposes_contra_identity_without_inferring_from_names(
    card_case,
):
    await reconciliation_service(card_case).apply_target_balances(
        [
            {
                "account_id": card_case["card"],
                "target_balance": "-2345.67",
                "transaction_date": TODAY,
            },
        ]
    )
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    bundle = await engine.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "adjustments",
                    "source": "tx",
                    "where": [
                        {"field": "entry_kind", "op": "eq", "value": "reconciliation"}
                    ],
                }
            ],
            "outputs": ["adjustments"],
        }
    )
    rows = scalar_datasets(bundle)["adjustments"]["rows"]
    assert len(rows) == 1
    row = rows[0]
    contra = next(
        side for side in ("source", "destination") if row[f"{side}_account_is_system"]
    )
    assert row[f"{contra}_account_system_purpose"] == "reconciliation_contra"
    assert row[f"{contra}_account_linked_account_id"] == card_case["card"]
    amount = next(
        o
        for o in observation_records(bundle)
        if o["locator"].endswith(".amount") and o.get("numeric_value") is not None
    )
    assert amount["metadata"][f"{contra}_account_is_system"] is True
    replay(bundle)


card_case = _card_case
pytestmark = pytest.mark.skipif(
    not os.getenv("VESTRY_TEST_POSTGRES_DSN"), reason="Requires isolated PostgreSQL"
)


@pytest.mark.parametrize(
    ("operation", "expected"),
    [("sum", "7"), ("min", "2"), ("max", "5"), ("mean", "3.5")],
)
async def test_native_count_reduction_keeps_decimal_quantity_and_members(
    card_case, operation, expected
):
    await write(
        card_case,
        [
            payload(card_case, i, date="2026-09-21" if i < 2 else "2026-09-22")
            for i in range(7)
        ],
    )
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    bundle = await engine.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "days",
                    "source": "tx",
                    "group_by": ["transaction_date"],
                    "aggregates": [{"name": "n", "op": "count"}],
                }
            ],
            "metrics": [{"name": "total", "expression": f"{operation}(days.n)"}],
            "outputs": ["total"],
        }
    )
    result = scalar_datasets(bundle)["total"]["rows"][0]["value"]
    assert Decimal(result) == Decimal(expected)
    assert len(bundle["sources"][0]["data"]["items"]) == 7
    replay(bundle)


async def test_posted_source_join_group_and_projection_use_one_sql_with_full_proof(
    card_case, monkeypatch
):
    case = card_case
    category = await LedgerCategoryRepository().create_many(
        [{"name": "Recorded category", "category_type": "expense"}]
    )
    category_id = str(category[0]["id"])
    await write(
        case,
        [
            payload(
                case,
                i,
                category_id=category_id,
                notes=":meal's 中文" if i % 100 == 0 else "not selected",
                tags=["Daily Expenses", "设备"],
            )
            for i in range(2000)
        ],
    )

    await LedgerCategoryRepository().update(category_id, name="Current category")

    def forbidden(*_args, **_kwargs):
        raise AssertionError(
            "A native source cannot execute a paged read or rebind rows"
        )

    for path in (
        "vestry.application.services.ledger_reads.LedgerReadService.query_transactions",
        "vestry.ledger.repositories.transaction.LedgerTransactionRepository.query_transactions",
        "vestry.postgres_relations.PostgresRelations.bind_values",
    ):
        monkeypatch.setattr(path, forbidden)
    engine = build_domain_engine(case["transactions"]._market_data_provider)
    db = await initialize_ledger_engine()
    statements = []

    def observed(_conn, _cursor, sql, _params, _context, _many):
        statements.append(sql)

    event.listen(db.sync_engine, "before_cursor_execute", observed)
    started = time.perf_counter()
    try:
        bundle = await engine.execute(
            {
                "queries": [
                    {
                        "name": "tx",
                        "domain": "transaction",
                        "parameters": {"as_of": "2026-10-03"},
                    },
                    {"name": "categories", "domain": "category"},
                ],
                "joins": [
                    {
                        "name": "joined",
                        "left": "tx",
                        "right": "categories",
                        "on": {"category_id": "category_id"},
                        "cardinality": "many_to_one",
                    }
                ],
                "views": [
                    {
                        "name": "selected",
                        "source": "joined",
                        "where": [
                            {
                                "field": "left.notes",
                                "op": "contains",
                                "value": ":MEAL'S 中文",
                            }
                        ],
                    },
                    {
                        "name": "totals",
                        "source": "selected",
                        "group_by": ["left.currency", "right.name"],
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "left.amount"},
                            {"name": "count", "op": "count"},
                        ],
                    },
                    {
                        "name": "shown",
                        "source": "selected",
                        "columns": [
                            "left.transaction_id",
                            "left.description",
                            "left.source_account",
                            "left.amount",
                            "left.category",
                        ],
                        "order_by": [{"field": "left.description"}],
                    },
                ],
                "outputs": ["totals", "shown"],
            }
        )
    finally:
        event.remove(db.sync_engine, "before_cursor_execute", observed)
    elapsed_ms = (time.perf_counter() - started) * 1000
    rows = scalar_datasets(bundle)
    assert rows["totals"]["rows"] == [
        {
            "left.currency": "HKD",
            "right.name": "Current category",
            "amount": "24.6000",
            "count": "20",
        }
    ]
    assert len(rows["shown"]["rows"]) == 20
    assert all(
        row["left.category"] == "Recorded category" for row in rows["shown"]["rows"]
    )
    tx_source = next(
        s for s in bundle["sources"] if s.get("producer") == "transactions"
    )
    assert len(tx_source["data"]["items"]) == 20
    assert all(r["source_account_type"] == "asset" for r in tx_source["data"]["items"])
    assert all(
        r["tags"] == ["Daily Expenses", "设备"] for r in tx_source["data"]["items"]
    )
    assert (
        not {"match_frontier", "source_revision", "period_totals", "date_totals"}
        & tx_source["data"].keys()
    )
    source_sql = [s for s in statements if s.startswith("WITH source_")]
    assert len(source_sql) == 1
    assert "journal_entries" in source_sql[0] and "postings" in source_sql[0]
    assert "current_transactions" not in source_sql[0]
    assert "UNNEST" not in source_sql[0]
    proof = replay(bundle)
    print(
        json.dumps(
            {
                "input_rows": 2000,
                "captured_transactions": 20,
                "elapsed_ms": elapsed_ms,
                "source_sql": source_sql,
                "proof": proof.model_dump(mode="json"),
            },
            ensure_ascii=False,
        )
    )


async def test_native_tags_preserve_parent_revision_and_positions(card_case):
    case = card_case
    await write(
        case,
        [
            payload(case, 0, tags=["设备", "Daily Expenses"]),
            payload(
                case, 1, type="income", category_id=case["income_category"], tags=[]
            ),
        ],
    )
    engine = build_domain_engine(case["transactions"]._market_data_provider)
    bundle = await engine.execute(
        {
            "queries": [
                {
                    "name": "tags",
                    "domain": "transaction",
                    "view": "tags",
                    "parameters": {"as_of": "2026-10-03"},
                }
            ],
            "views": [
                {
                    "name": "shown",
                    "source": "tags",
                    "columns": [
                        "transaction_id",
                        "journal_entry_id",
                        "tag",
                        "position",
                    ],
                    "order_by": [{"field": "position"}],
                }
            ],
        }
    )
    rows = scalar_datasets(bundle)["shown"]["rows"]
    assert [r["tag"] for r in rows] == ["设备", "Daily Expenses"]
    assert [Decimal(r["position"]) for r in rows] == [1, 2]
    assert len({r["transaction_id"] for r in rows}) == 1
    assert all(r["journal_entry_id"] for r in rows)
    replay(bundle)


async def test_posted_contract_links_and_all_fields_replay_without_label_rewrites(
    card_case,
):
    from datetime import date
    from uuid import UUID, uuid4

    from vestry.ledger.db import session_scope
    from vestry.ledger.models import InstallmentModel, SubscriptionModel

    case = card_case
    sid, iid = uuid4(), uuid4()
    async with session_scope() as session:
        session.add(
            SubscriptionModel(
                id=sid,
                ledger_id=case["ledger"],
                name="Linked subscription",
                amount=Decimal("12"),
                currency="HKD",
                account_id=UUID(case["cash"]),
                tags=[],
            )
        )
        session.add(
            InstallmentModel(
                id=iid,
                ledger_id=case["ledger"],
                name="Phone",
                currency="HKD",
                account_id=UUID(case["card"]),
                total_amount=Decimal("120"),
                original_amount=Decimal("120"),
                input_amount=Decimal("120"),
                installment_amount=Decimal("10"),
                installments_total=12,
                start_date=date(2026, 9, 21),
                next_due_date=date(2026, 10, 21),
            )
        )
    await write(
        case,
        [
            payload(
                case,
                0,
                sources=[],
                source_type="subscription",
                source_id=str(sid),
                source_occurrence_id="subscription-occurrence",
                entry_kind="subscription_charge",
            ),
            payload(
                case,
                1,
                sources=[],
                source_type="installment",
                source_id=str(iid),
                source_occurrence_id="installment-occurrence",
                entry_kind="installment_charge",
                source_account_id=case["card"],
                external_ref=f"installment:{iid}:1",
                description="Installment: Phone (1/12)",
            ),
            payload(case, 2, description="Same expense without linked contract"),
        ],
    )
    engine = build_domain_engine(case["transactions"]._market_data_provider)
    queries, views = [], []
    for domain, view in [
        ("transaction", "default"),
        ("subscription", "charges"),
        ("installment", "charges"),
    ]:
        queries.append(
            {
                "name": domain,
                "domain": domain,
                "view": view,
                "parameters": {"as_of": "2026-10-03"},
            }
        )
        views.append(
            {
                "name": domain + "_shown",
                "source": domain,
                "columns": list(engine.catalog.resolve(domain, view).columns),
            }
        )
    bundle = await engine.execute({"queries": queries, "views": views})
    rows = scalar_datasets(bundle)
    assert len(rows["transaction_shown"]["rows"]) == 3
    subscription = rows["subscription_shown"]["rows"]
    assert len(subscription) == 1 and subscription[0]["subscription_id"] == str(sid)
    installment = rows["installment_shown"]["rows"]
    assert len(installment) == 1
    assert installment[0]["installment_plan_id"] == str(iid)
    assert installment[0]["source_account_type"] == "credit_card"
    assert installment[0]["installment_kind"] == "charge"
    assert Decimal(installment[0]["installment_payment_number"]) == 1
    assert Decimal(installment[0]["installment_payments_total"]) == 12
    assert installment[0]["description"] == "Installment: Phone (1/12)"
    for view in views:
        assert all(
            set(row) == set(view["columns"]) for row in rows[view["name"]]["rows"]
        )
    replay(bundle)


async def test_sample_bounds_valuation_and_proofs_without_truncating_shared_input(
    card_case, monkeypatch
):
    from sqlalchemy import func, select

    from vestry.ledger.db import session_scope
    from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
    from vestry.query_session import QuerySession, query_session_scope

    await write(card_case, [payload(card_case, i) for i in range(7)])
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    original = LedgerAnalyticsRepository.reporting_rates
    priced = []

    async def measure(self, statement, **kwargs):
        async with session_scope() as db:
            priced.append(
                await db.scalar(select(func.count()).select_from(statement.subquery()))
            )
        return await original(self, statement, **kwargs)

    monkeypatch.setattr(LedgerAnalyticsRepository, "reporting_rates", measure)
    raw = {"queries": [{"name": "tx", "domain": "transaction"}]}
    sample = {
        "name": "example",
        "source": "tx",
        "limit": 2,
        "columns": ["transaction_id", "reporting_amount.amount"],
    }
    with query_session_scope(QuerySession(), "sample-test-ledger"):
        bounded = await engine.execute(
            {**raw, "views": [sample], "outputs": ["example"]}
        )
        assert len(bounded["sources"][0]["data"]["items"]) == 2
        replay(bounded)
        assert priced == [2]
        mixed = await engine.execute(
            {
                **raw,
                "views": [
                    sample,
                    {
                        "name": "counted",
                        "source": "tx",
                        "aggregates": [{"name": "n", "op": "count"}],
                    },
                ],
                "outputs": ["example", "counted"],
            }
        )
        assert len(mixed["items"]["example"]["rows"]) == 2
        assert int(scalar_datasets(mixed)["counted"]["rows"][0]["n"]) == 7
        assert priced == [2, 7]
        replay(mixed)

    # Two names can select different physical reads of a single ledger.
    # The full count does not require a reporting-currency valuation.
    priced.clear()
    aliased = await engine.execute(
        {
            "queries": [*raw["queries"], {"name": "all_tx", "domain": "transaction"}],
            "views": [
                sample,
                {
                    "name": "counted",
                    "source": "all_tx",
                    "aggregates": [{"name": "n", "op": "count"}],
                },
            ],
            "outputs": ["example", "counted"],
        }
    )
    assert len(aliased["items"]["example"]["rows"]) == 2
    assert int(scalar_datasets(aliased)["counted"]["rows"][0]["n"]) == 7
    assert priced == [2]
    replay(aliased)


@pytest.mark.parametrize("effect", ["read", "external"])
async def test_limited_aliases_keep_distinct_predicates_before_sampling(
    card_case, effect
):
    from dataclasses import replace

    from vestry.vql.catalog import Catalog

    await write(card_case, [payload(card_case, i) for i in range(4)])
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    # Exercise both capture lifetimes against the same local relation.
    engine.catalog = Catalog(
        [replace(engine.catalog.resolve("transaction"), effect=effect)]
    )
    result = await engine.execute(
        {
            "queries": [{"name": name, "domain": "transaction"} for name in ("a", "b")],
            "views": [
                {
                    "name": name,
                    "source": source,
                    "columns": ["description"],
                    "limit": 1,
                    "where": [
                        {"field": "description", "op": "contains", "value": pattern}
                    ],
                }
                for name, source, pattern in (
                    ("first", "a", "Source row"),
                    ("fourth", "b", "row 3"),
                )
            ],
            "outputs": ["first", "fourth"],
        }
    )
    data = scalar_datasets(result)
    assert len(data["first"]["rows"]) == 1
    assert data["fourth"]["rows"] == [{"description": "Source row 3"}]
    replay(result)


async def test_notice_lookup_returns_every_in_window_candidate(card_case, monkeypatch):
    from tests.support.vql_publication import NativeRuntime
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.vql.sdk import ledger_client

    def reject_recompilation(*_args):
        pytest.fail(
            "Native date filters must compile in the consumer's relational graph"
        )

    monkeypatch.setattr(
        "vestry.relational.DatabaseSelection.project", reject_recompilation
    )
    case = card_case
    await write(
        case,
        [
            *(payload(case, i, date="2026-09-22") for i in range(101)),
            payload(
                case, 101, date="2026-09-22", amount="100", description="Octopus A"
            ),
            payload(
                case, 102, date="2026-09-23", amount="100", description="Octopus B"
            ),
            payload(case, 103, date="2026-09-21", amount="100"),
            payload(case, 104, date="2026-09-24", amount="100"),
            payload(
                case,
                105,
                date="2026-09-22",
                amount="100",
                source_account_id=case["card"],
            ),
        ],
    )
    engine = build_domain_engine(case["transactions"]._market_data_provider)
    runtime = NativeRuntime(engine)
    bridge = LedgerExecutionBridge(domain_query=runtime.query)
    monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())

    async def matches(amount):
        return await asyncio.to_thread(
            ledger_client.read,
            "transaction",
            where=[
                {"field": "transaction_date", "op": "gte", "value": "2026-09-22"},
                {"field": "transaction_date", "op": "lte", "value": "2026-09-23"},
                {"field": "source_account_id", "value": case["cash"]},
                {"field": "currency", "value": "HKD"},
                {"field": "amount", "value": amount},
            ],
            columns=["transaction_id", "description"],
        )

    try:
        table = await matches("100")
        assert table["row_count"].value == 2
        assert {row["description"].value for row in table["rows"]} == {
            "Octopus A",
            "Octopus B",
        }
        assert len({row["transaction_id"].value for row in table["rows"]}) == 2
        frequent = await matches("1.23")
        assert frequent["row_count"].value == len(frequent["rows"]) == 101
        absent = await matches("99.99")
        assert absent["row_count"].value == 0
        assert absent["scope"]["operators"][0]["where"][-1]["value"] == "99.99"
        requested = [{"field": "amount", "op": "eq", "value": "100"}]
        preview = await asyncio.to_thread(
            ledger_client.read,
            "transaction",
            where=requested,
            columns=["transaction_id"],
            limit=1,
        )
        (selection,) = preview["scope"]["operators"]
        assert preview["row_count"].value == selection["limit"] == 1
        assert selection["where"] == [{**requested[0], "negate": False}]
        totals = await asyncio.to_thread(
            ledger_client.read,
            "transaction",
            where=[
                {"field": "transaction_date", "op": "gte", "value": "2026-09-22"},
                {"field": "transaction_date", "op": "lt", "value": "2026-09-24"},
            ],
            group_by=["currency", "source_account_id"],
            aggregates=[{"name": "spent", "op": "sum", "field": "amount"}],
        )
        assert {
            (row["source_account_id"].value, row["currency"].value): row["spent"].value
            for row in totals["rows"]
        } == {
            (case["cash"], "HKD"): Decimal("324.23"),
            (case["card"], "HKD"): Decimal("100"),
        }
        bundle = runtime.bundles[-1]
        amount_path = bundle["items"]["selected"]["rows"][0]["cells"]["spent"]
        amount = next(
            o for o in observation_records(bundle) if o["locator"] == amount_path
        )
        dates = amount["metadata"]["scope_payload"]["selection"]["where"]
        assert [(p["op"], p["value"]) for p in dates] == [
            ("gte", "2026-09-22"),
            ("lt", "2026-09-24"),
        ]
        replay(bundle)
    finally:
        await bridge.close()


async def test_income_history_filters_before_applying_the_row_limit(card_case):
    from vestry.ledger.repositories.transaction import LedgerTransactionRepository

    await write(
        card_case,
        [
            payload(
                card_case,
                0,
                type="income",
                category_id=card_case["income_category"],
                tags=[],
                date="2026-09-21",
                description="Cash received",
            ),
            payload(card_case, 1, date="2026-09-22", description="Later expense"),
        ],
    )
    repo = LedgerTransactionRepository(
        ledger_id=str(card_case["ledger"]),
        market_data_provider=card_case["transactions"]._market_data_provider,
    )
    rows = await repo.get_all(
        as_of=TODAY, transaction_type="income", limit=1, max_pages=1
    )
    assert [row.description for row in rows] == ["Cash received"]


@pytest.mark.skipif(
    not os.getenv("VQL_DETAIL_BENCHMARK"),
    reason="Explicit comparison with a full, proof-bearing SDK export",
)
async def test_detail_selection_against_full_export(card_case, monkeypatch):
    """Compare typed results on the same ledger, including publication and IPC."""
    from datetime import date
    from statistics import median

    from sqlalchemy import text

    from tests.support.vql_publication import NativeRuntime
    from vestry.analysis_runtime.ledger_bridge import LedgerExecutionBridge
    from vestry.ledger.db import session_scope
    from vestry.vql.sdk import ledger_client

    count = 4139
    day = date(2026, 9, 29)
    columns = [
        "transaction_id",
        "transaction_date",
        "description",
        "source_account",
        "transaction_type",
        "category",
        "amount",
        "currency",
    ]
    for start in range(0, count, 256):
        await write(
            card_case,
            [
                payload(card_case, i, date=day.isoformat() if i < 2 else "2026-09-22")
                for i in range(start, min(count, start + 256))
            ],
        )
    async with session_scope() as session:
        await session.execute(
            text("ANALYZE transactions, journal_entries, postings, accounts")
        )
    engine = build_domain_engine(card_case["transactions"]._market_data_provider)
    predicates = [{"field": "transaction_date", "value": day.isoformat()}]

    async def measure(selection, expected_rows):
        runtime = NativeRuntime(engine)
        bridge = LedgerExecutionBridge(domain_query=runtime.query)
        monkeypatch.setenv("VESTRY_LEDGER_SOCKET", await bridge.start())
        try:
            started = time.perf_counter()
            table = await asyncio.to_thread(
                ledger_client.read, "transaction", columns=columns, **selection
            )
            actual = {
                tuple(row[field].value for field in columns)
                for row in table["rows"]
                if row["transaction_date"].value == day
            }
            elapsed = time.perf_counter() - started
            assert len(actual) == 2
            assert table["row_count"].value == expected_rows
            if expected_rows == 2:
                replay(runtime.bundles[-1])
            return elapsed, actual
        finally:
            await bridge.close()

    from vestry.orchestrator.tools.vql import make_vql_read_tools

    query, _ = make_vql_read_tools(engine, None)

    async def measure_native_tool():
        runtime = NativeRuntime(engine)
        arguments = {"domain": "transaction", "where": predicates, "columns": columns}
        started = time.perf_counter()
        prepared = query.runtime.prepare_arguments(arguments, runtime.context)
        output = await query.handler(prepared.handler_arguments)
        model = query.results.model_projector(output)
        elapsed = time.perf_counter() - started
        table = model["items"]["selected"]
        assert int(table["row_count"]["value"]) == len(table["rows"]) == 2
        assert all(cell["ref"] for row in table["rows"] for cell in row.values())
        return elapsed, {
            tuple(str(row[field]["value"]) for field in columns)
            for row in table["rows"]
        }

    _, expected = await measure({"where": predicates}, 2)
    expected_wire = {tuple(map(str, row)) for row in expected}
    runs = {"export": [], "filtered": [], "native_tool": []}
    for trial in range(3):
        for arm in runs if trial % 2 == 0 else reversed(runs):
            if arm == "native_tool":
                seconds, wire_rows = await measure_native_tool()
                assert wire_rows == expected_wire
            else:
                selected = arm == "filtered"
                seconds, rows = await measure(
                    {"where": predicates} if selected else {"all_rows": True},
                    2 if selected else count,
                )
                assert rows == expected
            runs[arm].append(seconds)
    print(
        json.dumps(
            {
                "seconds": runs,
                "export_to_filtered": median(runs["export"]) / median(runs["filtered"]),
                "export_to_native": median(runs["export"])
                / median(runs["native_tool"]),
            }
        )
    )
