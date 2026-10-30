from dataclasses import replace
from decimal import Decimal, localcontext

import pytest
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine
from tests.vql.test_native_sources_postgres import replay
from vestry.vql.catalog import Catalog
from vestry.vql.metric_expression import bind_expression
from vestry.vql.native_plan import NativeSource
from vestry.vql.parameters import Parameters


def test_reduction_binds_a_column_expression_before_scalar_composition():
    expression = bind_expression("sum(rows.amount * (rows.n - 1)) / totals.value")
    assert expression.expression == "x0 / x1"
    reduced, scalar = expression.operands.values()
    assert [o.source for o in reduced.argument.references] == ["rows", "rows"]
    assert [o.field for o in reduced.argument.references] == ["amount", "n"]
    assert reduced.argument.expression == "x0 * (x1 - 1)"
    assert reduced.operation == "sum"
    assert scalar.source == "totals"


def test_named_scalar_and_field_address_share_one_operand():
    expression = bind_expression("balance + balance.value")
    assert expression.expression == "x0 + x0"
    assert len(expression.operands) == 1
    assert expression.operands["balance.value"].source == "balance"
    assert expression.operands["balance.value"].field == "value"


@pytest.mark.parametrize(
    "expression", ["sum(a.amount * b.amount)", "sum(a.amount * sum(a.amount))"]
)
def test_column_reduction_does_not_invent_a_join_or_nested_group(expression):
    with pytest.raises(ValueError, match="one relation"):
        bind_expression(expression)


async def native_engine(n=4):
    service, calls = engine(n=n)
    original = service.catalog.resolve("transaction")
    data = await original.execute(Parameters())
    calls.clear()
    table = values(
        column("transaction_id", String),
        column("amount", Numeric),
        column("currency", String),
        name="column_expression_source",
    ).data(
        [
            (r["transaction_id"], Decimal(r["amount"]), r["currency"])
            for r in data["items"]
        ]
    )

    async def read(_):
        return NativeSource(
            select(table),
            ("transaction_id",),
            lambda rows: {"items": rows, "query_scope": data["query_scope"]},
        )

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                columns={
                    k: original.columns[k]
                    for k in ("transaction_id", "amount", "currency")
                },
                default_columns=("amount",),
            )
        ]
    )
    return service, calls


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [False, True])
async def test_named_scalar_does_not_select_a_row_from_a_grouped_column(native):
    from asyncpg import CardinalityViolationError

    service, _ = await native_engine() if native else engine()
    with pytest.raises(CardinalityViolationError, match="more than one row"):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "views": [
                    {
                        "name": "groups",
                        "source": "tx",
                        "group_by": ["transaction_id"],
                        "aggregates": [
                            {"name": "value", "op": "sum", "field": "amount"}
                        ],
                    }
                ],
                "metrics": [{"name": "invalid", "expression": "groups * 2"}],
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "expression,error",
    [("absent * 2", "Unknown relation"), ("tx * 2", "Unknown VQL field")],
)
async def test_named_scalar_uses_existing_dependency_and_field_resolution(
    expression, error
):
    service, _ = await native_engine()
    with pytest.raises(ValueError, match=error):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "metrics": [{"name": "invalid", "expression": expression}],
            }
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("native", [False, True])
@pytest.mark.parametrize(
    "expression,expected",
    [
        ("sum(tx.amount * 2)", Decimal(20)),
        ("sum(abs(-tx.amount))", Decimal(10)),
        ("mean(tx.amount / 2)", Decimal("1.25")),
        ("sum(round(tx.amount / 2))", Decimal(5)),
        ("count(tx.amount * 2)", Decimal(4)),
        ("max(tx.amount * 2)", Decimal(8)),
        ("sum(ln(tx.amount / tx.amount))", Decimal(0)),
        ("sum(exp(tx.amount / tx.amount - 1))", Decimal(4)),
    ],
)
async def test_sql_column_reduction_and_independent_proof(native, expression, expected):
    service, _ = await native_engine() if native else engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [{"name": "result", "expression": expression}],
        }
    )
    assert Decimal(scalar_datasets(bundle)["result"]["rows"][0]["value"]) == expected
    replay(bundle)


@pytest.mark.asyncio
async def test_native_column_arithmetic_keeps_all_2000_input_proofs():
    service, calls = await native_engine(n=2000)
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [{"name": "total", "expression": "sum(tx.amount * 2)"}],
        }
    )
    assert Decimal(scalar_datasets(bundle)["total"]["rows"][0]["value"]) == 4002000
    assert len(bundle["sources"][0]["data"]["items"]) == 2000
    assert calls == []
    replay(bundle)


@pytest.mark.asyncio
async def test_numeric_sum_keeps_exact_input_precision_through_proof():
    service, _ = await native_engine(n=52)
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "metrics": [{"name": "total", "expression": "sum(tx.amount / 3)"}],
        }
    )
    with localcontext() as context:
        context.prec = 38
        terms = [Decimal(n) / 3 for n in range(1, 53)]
        context.prec = 76
        expected = sum(terms, Decimal(0))
    assert Decimal(scalar_datasets(bundle)["total"]["rows"][0]["value"]) == expected
    replay(bundle)


@pytest.mark.asyncio
async def test_column_division_by_zero_is_not_an_unavailable_observation():
    from asyncpg import DivisionByZeroError

    service, _ = await native_engine()
    with pytest.raises(DivisionByZeroError, match="division by zero"):
        await service.execute(
            {
                "queries": [{"name": "tx", "domain": "transaction"}],
                "metrics": [{"name": "total", "expression": "sum(tx.amount / 0)"}],
            }
        )


@pytest.mark.asyncio
async def test_native_reduction_of_group_expression_shares_projection_and_all_evidence(
    monkeypatch,
):
    service, calls = await native_engine(n=2000)
    projections = []
    from vestry.vql.native_plan import NativePlan

    original = NativePlan.view

    def measured(self, operation):
        projections.append(operation.name)
        return original(self, operation)

    monkeypatch.setattr(NativePlan, "view", measured)
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "groups",
                    "source": "tx",
                    "group_by": ["currency"],
                    "aggregates": [
                        {"name": "n", "op": "count"},
                        {"name": "amount", "op": "sum", "field": "amount"},
                    ],
                }
            ],
            "metrics": [
                {"name": "total", "expression": "sum(groups.amount * (groups.n - 1))"},
                {
                    "name": "half",
                    "expression": "sum(groups.amount * (groups.n - 1)) / 2",
                },
            ],
        }
    )
    assert (
        Decimal(scalar_datasets(bundle)["total"]["rows"][0]["value"])
        == Decimal(2001000) * 1999
    )
    assert len(projections) == 2  # One group and one shared projection/reduction.
    assert "groups" in projections
    assert len(bundle["sources"][0]["data"]["items"]) == 2000
    assert calls == []
    replay(bundle)
