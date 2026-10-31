"""Financial type parameters remain composable through scalar SQL expressions."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_quantity_derivations import quantities_engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.catalog import Catalog


@pytest.mark.parametrize(
    "unit,currency,expected",
    [
        ("currency", "HKD", "currency"),
        ("percentage_point", None, "percentage_point"),
        ("month", None, "month"),
    ],
)
def test_row_owned_dimension_is_not_inferred_from_nullable_currency(
    unit, currency, expected
):
    from vestry.vql.quantity_types import expression_type

    plan = expression_type(
        "-x0",
        [{"type": "quantity", "unit_field": "unit", "currency_field": "currency"}],
    )
    shape = plan.instantiate([{"type": "quantity", "unit": unit, "currency": currency}])
    assert shape["unit"] == expected
    assert shape.get("currency") == currency


@pytest.mark.parametrize("consumed", [False, True])
@pytest.mark.parametrize(
    "operation", ["fixed - selected.amount", "min(fixed, selected.amount)"]
)
async def test_runtime_currency_parameter_binds_independently_of_metric_position(
    consumed, operation
):
    service, calls = quantities_engine(per_unit=None)
    relation = service.catalog.resolve("transaction")

    async def read(arguments):
        data = await relation.execute(arguments)
        for i, row in enumerate(data["items"]):
            row["currency"] = "HKD" if i % 2 == 0 else "USD"
        return data

    service.catalog = Catalog(
        [
            replace(r, execute=read) if r is relation else r
            for r in service.catalog._relations.values()
        ]
    )
    native = NativeRuntime(service)
    await native.query(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "selected",
                    "source": "t",
                    "where": [{"field": "transaction_id", "value": "t0"}],
                }
            ],
            "inputs": [
                {
                    "name": "fixed",
                    "kind": "assumption",
                    "value": "100",
                    "unit": "HKD",
                    "label": "Scenario amount",
                    "scenario_id": "test",
                }
            ],
            "metrics": [
                {"name": "m", "expression": operation},
                *([{"name": "next", "expression": "m / 2"}] if consumed else []),
            ],
            "outputs": ["next" if consumed else "m"],
        }
    )
    result = native.bundles[-1]
    name = "next" if consumed else "m"
    item = scalar_datasets(result)[name]
    expected = Decimal(80 if operation.startswith("fixed") else 20)
    assert Decimal(item["rows"][0]["value"]) == expected / (2 if consumed else 1)
    assert item["columns"]["value"]["currency"] == "HKD"
    assert len(calls) == 1
    assert_proof(result, name)


@pytest.mark.parametrize("consumed", [False, True])
async def test_unified_currency_parameter_is_instantiated_from_real_source(consumed):
    service, _ = quantities_engine(currency="USD", per_unit=None)
    relation = service.catalog.resolve("transaction")

    async def read(arguments):
        data = await relation.execute(arguments)
        data["items"][-1]["currency"] = "HKD"
        return data

    service.catalog = Catalog(
        [
            replace(r, execute=read) if r is relation else r
            for r in service.catalog._relations.values()
        ]
    )
    native = NativeRuntime(service)
    with pytest.raises(ValueError, match="additive operands have different identities"):
        await native.query(
            {
                "queries": [{"name": "t", "domain": "transaction"}],
                "views": [
                    {
                        "name": "selected",
                        "source": "t",
                        "where": [{"field": "transaction_id", "value": "t0"}],
                    }
                ],
                "inputs": [
                    {
                        "name": "fixed",
                        "kind": "assumption",
                        "value": "100",
                        "unit": "HKD",
                        "label": "Scenario amount",
                        "scenario_id": "test",
                    }
                ],
                "metrics": [
                    {"name": "m", "expression": "fixed - selected.amount"},
                    *([{"name": "next", "expression": "m / 2"}] if consumed else []),
                ],
                "outputs": ["next" if consumed else "m"],
            }
        )


@pytest.mark.parametrize(
    "expression",
    [
        "selected.total*2",
        "2*selected.total",
        "abs(selected.total)",
        "round(selected.total,2)",
        "selected.total+selected.total",
    ],
)
async def test_dynamic_currency_survives_scalar_then_fx(expression):
    service, _ = quantities_engine(currency="USD", per_unit=None)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        for index, row in enumerate(data["items"]):
            row["currency"] = "HKD" if index % 2 else "USD"
        return data

    service.catalog = Catalog(
        [
            replace(r, execute=read) if r is original else r
            for r in service.catalog._relations.values()
        ]
    )
    request = {
        "queries": [
            {"name": "t", "domain": "transaction"},
            {"name": "fx", "domain": "financial", "view": "fx"},
        ],
        "views": [
            {
                "name": "g",
                "source": "t",
                "group_by": ["currency"],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            },
            {
                "name": "selected",
                "source": "g",
                "where": [{"field": "currency", "value": "USD"}],
            },
            {
                "name": "out",
                "source": "m",
                "derive": [
                    {
                        "name": "converted",
                        "op": "expression",
                        "expression": "convert_currency(value, 'HKD', fx)",
                    }
                ],
            },
        ],
        "metrics": [{"name": "m", "expression": expression}],
    }
    result = await service.execute(request)
    expected = (
        Decimal("39.99")
        * (1 if expression.startswith(("abs", "round")) else 2)
        * Decimal("7.846")
    )
    assert Decimal(scalar_datasets(result)["out"]["rows"][0]["converted"]) == expected
    assert_proof(result, "out")


async def test_dynamic_period_cancels_and_restores_amount_without_reading_again():
    service, calls = quantities_engine(currency="USD", per_unit=None)
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        for index, row in enumerate(data["items"]):
            row.update(rate="2", frequency="month" if index % 2 else "year")
        return data

    def extract(data):
        yield from original.extractors[0](data)
        for index, row in enumerate(data["items"]):
            yield EvidenceObservation(
                source="ledger",
                kind="metric",
                label="Rate",
                display_value="2 USD",
                numeric_value=Decimal(row["rate"]),
                unit="currency",
                currency=row["currency"],
                per_unit=row["frequency"],
                measure="cash_flow_amount",
                locator=f"items.{index}.rate",
            )

    service.catalog = Catalog(
        [
            replace(
                r,
                execute=read,
                extractors=(extract,),
                columns={
                    **r.columns,
                    "rate": {"type": "quantity"},
                    "frequency": {"type": "string"},
                },
            )
            if r is original
            else r
            for r in service.catalog._relations.values()
        ]
    )
    result = await service.execute(
        {
            "queries": [
                {"name": "t", "domain": "transaction"},
                {"name": "fx", "domain": "financial", "view": "fx"},
            ],
            "views": [
                {"name": "selected", "source": "t", "limit": 1},
                {
                    "name": "out",
                    "source": "restored",
                    "derive": [
                        {
                            "name": "hkd",
                            "op": "expression",
                            "expression": "convert_currency(value, 'HKD', fx)",
                        }
                    ],
                },
            ],
            "metrics": [
                {"name": "duration", "expression": "selected.amount/selected.rate"},
                {"name": "restored", "expression": "duration.value*selected.rate"},
            ],
        }
    )
    assert len(calls) == 1
    assert Decimal(scalar_datasets(result)["out"]["rows"][0]["hkd"]) == Decimal(
        "20"
    ) * Decimal("7.846")
    assert_proof(result, "out")
