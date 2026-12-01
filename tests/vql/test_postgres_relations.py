"""Native PostgreSQL composition, including the rows needed to replay evidence."""

import os
from decimal import Decimal

import ibis
import pytest
from sqlalchemy import Column, MetaData, Numeric, String, Table, event, select
from sqlalchemy.ext.asyncio import create_async_engine

from vestry.postgres_relations import PostgresRelations
from vestry.relational import filter_relation, unicode_lower
from vestry.vql.contracts import Predicate


@pytest.fixture
async def database():
    dsn = os.getenv("VESTRY_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Requires isolated PostgreSQL")
    engine = create_async_engine(
        dsn.replace("postgresql://", "postgresql+asyncpg://", 1)
    )
    async with engine.begin() as connection:
        yield connection
    await engine.dispose()


async def test_unicode_contract_migrates_transactionally_on_supported_postgres(
    database,
):
    import importlib.util
    from pathlib import Path

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import text

    path = (
        Path(__file__).parents[2] / "alembic/versions/20261116_0134_vql_unicode_text.py"
    )
    spec = importlib.util.spec_from_file_location("vql_unicode_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def round_trip(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration.downgrade()
            migration.upgrade()

    transaction = await database.begin_nested()
    try:
        await database.run_sync(round_trip)
        row = (
            await database.execute(
                text(
                    "SELECT collprovider::text, "
                    "public.vestry_text_lower('ÉCOLE 中文') AS folded "
                    "FROM pg_collation WHERE collname='vestry_unicode'"
                )
            )
        ).one()
        expected = "b" if database.dialect.server_version_info >= (17,) else "i"
        assert row.collprovider == expected
        assert row.folded == "école 中文"
    finally:
        await transaction.rollback()


@pytest.mark.parametrize("bound_values", [False, True])
async def test_unicode_contains_uses_database_contract_and_binary_extrema(
    database, bound_values
):
    from sqlalchemy import column, values

    names = [
        "ÉCOLE 中文",
        "école 中文",
        "MÜNCHEN",
        "МОДЕЛЬ",
        "ΩΜΕΓΑ",
        "東京",
        "100%_plan",
    ]
    plan = PostgresRelations()
    if bound_values:
        table = plan.bind_values("names", {"name": (ibis.dtype("string"), names)})
    else:
        source = values(column("name", String), name="names_input").data(
            [(name,) for name in names]
        )
        table = plan.bind("names", select(source))
    for needle, expected in (
        ("école", names[:2]),
        ("münchen", [names[2]]),
        ("модель", [names[3]]),
        ("ωμεγα", [names[4]]),
        ("東京", [names[5]]),
        ("%_", [names[6]]),
    ):
        selected = filter_relation(
            table,
            [Predicate(field="name", op="contains", value=needle)],
            {"name": table.name},
        )
        actual = await plan.execute(database, selected.order_by("name"))
        assert [row["name"] for row in actual] == expected
    folded = table.select(name=unicode_lower(table.name)).aggregate(
        low=lambda t: t.name.min(), high=lambda t: t.name.max()
    )
    (extrema,) = await plan.execute(database, folded)
    assert extrema == {
        "low": min(name.lower() for name in names),
        "high": max(name.lower() for name in names),
    }


@pytest.mark.asyncio
async def test_source_filter_join_aggregate_and_evidence_execute_as_one_statement(
    database,
):
    metadata = MetaData()
    accounts = Table(
        "vql_test_accounts",
        metadata,
        Column("id", String, primary_key=True),
        Column("ledger_id", String),
        Column("name", String),
        prefixes=["TEMPORARY"],
    )
    transactions = Table(
        "vql_test_transactions",
        metadata,
        Column("id", String, primary_key=True),
        Column("ledger_id", String),
        Column("account_id", String),
        Column("amount", Numeric(24, 4)),
        prefixes=["TEMPORARY"],
    )
    await database.run_sync(metadata.create_all)
    await database.execute(
        accounts.insert(),
        [
            {"id": "a", "ledger_id": "ledger", "name": "Card :with 'quotes' 中文"},
            {"id": "b", "ledger_id": "other", "name": "Invisible"},
        ],
    )
    await database.execute(
        transactions.insert(),
        [
            {
                "id": f"tx-{i}",
                "ledger_id": "ledger",
                "account_id": "a",
                "amount": Decimal(i) / 100,
            }
            for i in range(2000)
        ]
        + [
            {
                "id": "other",
                "ledger_id": "other",
                "account_id": "b",
                "amount": Decimal("99999999"),
            }
        ],
    )
    plan = PostgresRelations()
    account = plan.bind(
        "accounts", select(accounts).where(accounts.c.ledger_id == "ledger")
    )
    transaction = plan.bind(
        "transactions", select(transactions).where(transactions.c.ledger_id == "ledger")
    )
    selected = filter_relation(
        transaction,
        [Predicate(field="amount", op="gte", value="19.80")],
        {"amount": transaction.amount},
    )
    joined = selected.join(account, selected.account_id == account.id).select(
        transaction_id=selected.id,
        account_name=account.name,
        amount=selected.amount,
    )
    totals = joined.group_by("account_name").aggregate(
        amount=joined.amount.sum(),
        count=joined.count(),
        members=joined.transaction_id.collect(order_by=joined.transaction_id),
    )
    statements = []

    def capture(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(database.sync_connection, "before_cursor_execute", capture)
    try:
        result = await plan.execute_results(
            database, {"evidence": joined.order_by("transaction_id"), "totals": totals}
        )
    finally:
        event.remove(database.sync_connection, "before_cursor_execute", capture)
    assert len(statements) == 1
    assert "JOIN" in statements[0] and "SUM(" in statements[0]
    assert "vql_test_transactions" in statements[0]
    assert len(result["evidence"]) == 20
    summary = result["totals"][0]
    assert summary["count"] == 20
    assert summary["amount"] == Decimal("397.9")
    assert summary["amount"] == sum(row["amount"] for row in result["evidence"])
    assert summary["members"] == [row["transaction_id"] for row in result["evidence"]]
    assert summary["account_name"] == "Card :with 'quotes' 中文"


@pytest.mark.asyncio
async def test_native_parameters_retain_types_and_do_not_collide_between_sources(
    database,
):
    from datetime import date

    from sqlalchemy import Date, column, literal, tuple_, values
    from sqlalchemy.dialects.postgresql import JSONB

    day = date(2026, 10, 17)
    payload = {"tags": ["中文", "a:b", "'quoted'"], "enabled": True}
    relation = values(
        column("id", String),
        column("day", Date),
        column("payload", JSONB),
        name="parameter_fixture",
    ).data([("a", day, payload), ("b", day, {"tags": []})])
    plan = PostgresRelations()
    first = plan.bind(
        "first",
        select(relation).where(
            tuple_(relation.c.id, relation.c.day).in_([("a", day)]),
            relation.c.payload.contains({"enabled": True}),
        ),
    )
    second = plan.bind(
        "second",
        select(
            literal(Decimal("0"), Numeric).label("zero"),
            literal("different: '中文'").label("text"),
        ),
    )
    results = await plan.execute_results(database, {"first": first, "second": second})
    assert results["first"] == [{"id": "a", "day": day.isoformat(), "payload": payload}]
    assert results["second"] == [{"zero": Decimal(0), "text": "different: '中文'"}]
    assert isinstance(results["second"][0]["zero"], Decimal)
    sql = plan.compile_results({"first": first, "second": second}).sql(
        dialect="postgres"
    )
    assert "'quoted'" not in sql
    assert "different:" not in sql


def test_source_compilation_does_not_load_an_unused_database_driver(monkeypatch):
    import builtins
    from uuid import UUID

    from sqlalchemy import literal
    from sqlalchemy.dialects.postgresql import ARRAY, JSONB
    from sqlalchemy.dialects.postgresql import UUID as PGUUID

    original_import = builtins.__import__

    def import_active_driver(name, *args, **kwargs):
        if name.split(".")[0] in {"psycopg", "psycopg2"}:
            raise AssertionError("VQL must compile for the active asyncpg driver")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", import_active_driver)
    plan = PostgresRelations()
    source = plan.bind(
        "typed_source",
        select(
            literal({"enabled": True}, JSONB).label("payload"),
            literal(["one", "two"], ARRAY(String)).label("tags"),
            literal(UUID(int=1), PGUUID).label("identity"),
            literal(Decimal("258.25"), Numeric).label("amount"),
        ),
    )
    assert list(source.columns) == ["payload", "tags", "identity", "amount"]
    assert list(plan.parameters.values()) == [
        {"enabled": True},
        ["one", "two"],
        UUID(int=1),
        Decimal("258.25"),
    ]


@pytest.mark.asyncio
async def test_member_propagation_does_not_materialize_unselected_source(database):
    from vestry.vql.contracts import View
    from vestry.vql.native_plan import NativePlan, NativeSource

    metadata = MetaData()
    table = Table(
        "vql_member_pushdown",
        metadata,
        Column("id", String, primary_key=True),
        Column("category", String),
        Column("amount", Numeric(24, 4)),
        prefixes=["TEMPORARY"],
    )
    await database.run_sync(metadata.create_all)
    await database.execute(
        table.insert(),
        [
            {"id": str(i), "category": str(i % 2), "amount": Decimal(i)}
            for i in range(2000)
        ],
    )
    plan = NativePlan()
    plan.source("entries", NativeSource(select(table), ("id",), lambda rows: rows))
    plan.view(View(name="projected", source="entries", columns=["category", "amount"]))
    plan.view(
        View.model_validate(
            {
                "name": "selected",
                "source": "projected",
                "where": [{"field": "amount", "op": "gte", "value": 1980}],
            }
        )
    )
    plan.view(
        View.model_validate(
            {
                "name": "total",
                "source": "selected",
                "group_by": ["category"],
                "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
            }
        )
    )
    sql = plan.postgres._statement(
        plan.postgres.compile_results(plan.streams(["total"]))
    )
    explain = (
        await database.exec_driver_sql("EXPLAIN (ANALYZE, FORMAT JSON) " + str(sql))
    ).scalar_one()[0]

    def walk(node):
        yield node
        for child in node.get("Plans", []):
            yield from walk(child)

    scans = [
        node
        for node in walk(explain["Plan"])
        if node.get("Relation Name") == table.name
    ]
    assert scans
    print(
        {
            "source_scan_rows": [node["Actual Rows"] for node in scans],
            "execution_ms": explain["Execution Time"],
        }
    )
    # Check actual source output, not only final row count or SQL spelling.
    assert all(node["Actual Rows"] <= 20 for node in scans), explain
    result = await plan.execute(database, ["total"])
    assert len(result["rows_entries"]) == 20
    assert len(result["edges_total_selected"]) == 20
    assert sum(row["a0"] for row in result["rows_total"]) == Decimal(39790)


@pytest.mark.asyncio
async def test_captured_values_are_bound_once_with_exact_members_and_no_unused_inputs(
    database,
):
    from ibis.expr import datatypes as dt

    plan = PostgresRelations()
    amounts = [Decimal("9007199254740993.123456789") for _ in range(2000)]
    labels = ["Card :with 'quotes' 中文"] * 2000
    table = plan.bind_values(
        "captured",
        {
            "row_index": (dt.int64, list(range(2000))),
            "amount": (dt.Decimal(), amounts),
            "label": (dt.string, labels),
        },
    )
    plan.bind_values("unused", {"large": (dt.string, ["unneeded"] * 2000)})
    selected = table.filter(table.row_index >= 1980)
    expression = selected.group_by("label").aggregate(
        amount=selected.amount.sum(),
        members=selected.row_index.collect(order_by=selected.row_index),
    )
    statement = plan.statement(expression)
    compiled = statement.compile()
    assert len(compiled.params) == 3
    assert "unused" not in str(statement)
    assert labels[0] not in str(statement)
    assert len(str(statement)) < 3000
    [result] = (await database.execute(statement)).mappings().all()
    assert result["amount"] == Decimal("180143985094819862.469135780")
    assert result["members"] == list(range(1980, 2000))
    assert result["label"] == labels[0]


@pytest.mark.asyncio
async def test_empty_relation_and_numeric_precision_are_preserved(database):
    from sqlalchemy import literal

    plan = PostgresRelations()
    source = plan.bind(
        "input",
        select(
            literal(Decimal("9007199254740993.1234"), Numeric(24, 4)).label("amount")
        ),
    )
    absent = source.filter(source.amount < 0)
    result = await plan.execute_results(
        database,
        {
            "value": source,
            "rows": absent,
            "aggregate": absent.aggregate(
                total=absent.amount.sum(), count=absent.count()
            ),
        },
    )
    assert result["value"] == [{"amount": Decimal("9007199254740993.1234")}]
    assert result["rows"] == []
    assert result["aggregate"] == [{"total": None, "count": 0}]


@pytest.mark.asyncio
async def test_streams_keep_wide_records_names_and_exact_values(database):
    from sqlalchemy import literal

    plan = PostgresRelations()
    fields = {
        f"column {index}: 中文": Decimal("9007199254740993.1234")
        for index in range(110)
    }
    source = plan.bind(
        "wide_source",
        select(
            *(
                literal(value, Numeric(24, 4)).label(name)
                for name, value in fields.items()
            )
        ),
    )
    assert await plan.execute_results(database, {"wide": source}) == {"wide": [fields]}


def test_all_result_streams_share_one_compiler_graph():
    from sqlalchemy import literal

    plan = PostgresRelations()
    source = plan.bind("input", select(literal(1).label("amount")))
    selected = source.filter(source.amount > 0)
    totals = selected.aggregate(total=selected.amount.sum())
    compiled = plan.compile_results({"members": selected, "total": totals})
    # The selected relation is shared by evidence and aggregation. Compiling
    # independent streams would duplicate this predicate in nested SQL trees.
    assert compiled.sql(dialect="postgres").count('"amount" > 0') == 1


@pytest.mark.parametrize(
    "model_name",
    [
        "CurrentTransactionModel",
        "AccountModel",
        "CategoryModel",
        "InstallmentModel",
        "SubscriptionModel",
        "GoalModel",
        "BudgetModel",
    ],
)
def test_native_binding_uses_domain_table_types_without_fetching_rows(model_name):
    from vestry.ledger import models

    model = getattr(models, model_name)
    plan = PostgresRelations()
    relation = plan.bind("source", select(model))
    relation = relation.filter(relation.id.notnull())
    query = relation.aggregate(count=relation.count(), members=relation.id.collect())
    sql = plan.compile(query).sql(dialect="postgres")
    assert model.__tablename__ in sql
    assert "COUNT(" in sql and "ARRAY_AGG(" in sql
    assert "IS NOT NULL" in sql
    assert not isinstance(relation.op(), ibis.expr.operations.InMemoryTable)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "numbers",
    [
        ("1", "2", "2"),
        ("-1", "-2", "-2"),
        ("0", "0"),
        (None, None),
        ("1", None, "0", "0"),
        ("1e-70", "0", "0"),
        ("1e70", "0", "0"),
        ("1.23456789012345678901234567890123456785",),
        ("1.23456789012345678901234567890123456795",),
        ("-1.23456789012345678901234567890123456785",),
        ("9.99999999999999999999999999999999999995",),
        ("1e70", "-1e70", "1"),
    ],
)
async def test_native_decimal_mean_rounds_in_sql_before_having(database, numbers):
    from decimal import localcontext

    from sqlalchemy import column, values

    from vestry.postgres_decimal import decimal_quotient

    native = [Decimal(n) if n is not None else None for n in numbers]
    plan = PostgresRelations()
    rows = values(column("amount", Numeric), name="decimal_cases").data(
        [(v,) for v in native]
    )
    source = plan.bind("source", select(rows.c.amount.cast(Numeric).label("amount")))
    totals = source.aggregate(total=source.amount.sum(), count=source.amount.count())
    result = totals.select(average=decimal_quotient(totals.total, totals["count"]))
    non_null = [n for n in native if n is not None]
    expected = None
    if non_null:
        with localcontext() as context:
            context.prec = 200
            total = sum(non_null)
        with localcontext() as context:
            context.prec = 38
            expected = total / len(non_null)
    selected = (
        result.filter(result.average == ibis.literal(expected))
        if expected is not None
        else result.filter(result.average.isnull())
    )
    output = await plan.execute_results(
        database, {"mean": result, "selected": selected}
    )
    assert len(output["selected"]) == 1
    assert output["mean"][0]["average"] == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("rounding_mode", ["ROUND_HALF_EVEN", "ROUND_HALF_UP"])
@pytest.mark.parametrize(
    "expression",
    [
        "round(((x0 - x1) / x2) / (x0 / x2) * 100, 1)",
        "round((x0 / 9 + x1 / 9 - x2) / (x0 / 9) * 100, 1)",
        "round((x0 + x1) / (x0 / x2) * 100, 1)",
        "round(x0, 2)",
    ],
)
async def test_composed_financial_arithmetic_preserves_canonical_decimal_evidence(
    database, expression, rounding_mode
):
    from ibis.expr import datatypes as dt

    from vestry.attribution.formula_semantics import evaluate_decimal_expression
    from vestry.vql.column_expression import sql_expression

    cases = [
        (Decimal("100000"), Decimal("20000"), Decimal("5000")),
        (Decimal("7.225"), Decimal("1.375"), Decimal("3")),
        (Decimal("-7.225"), Decimal("-1.375"), Decimal("3")),
    ]
    plan = PostgresRelations()
    source = plan.bind_values(
        "numeric_cases",
        {
            field: (dt.decimal, [row[i] for row in cases])
            for i, field in enumerate(("x", "y", "z"))
        },
    )
    value = sql_expression(
        expression,
        [source.x, source.y, source.z],
        rounding_mode=rounding_mode,
    )
    result = source.select(x=source.x, value=value)
    rows = await plan.execute_results(database, {"values": result})
    actual = {row["x"]: row["value"] for row in rows["values"]}
    assert actual == {
        row[0]: evaluate_decimal_expression(
            expression, row, precision=38, rounding_mode=rounding_mode
        )[0]
        for row in cases
    }
