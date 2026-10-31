"""Period conversion composes in the existing SQL and source-proof graph."""

from dataclasses import replace
from decimal import Decimal

import pytest

from tests.support.vql_projection import scalar_datasets
from tests.support.vql_publication import NativeRuntime
from tests.vql.test_domain_protocol import materialize
from tests.vql.test_native_compounding import assumption
from tests.vql.test_native_sources_postgres import replay
from tests.vql.test_quantity_derivations import quantities_engine
from vestry.vql.catalog import Catalog


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "expression",
    [
        "sum(period_equivalent(rows.amount, 'year'))",
        "period_equivalent(sum(rows.amount), 'year')",
        "period_equivalent(sum(rows.amount * 2), 'year') / 2",
        "sum(period_equivalent(rows.amount * 2, 'year') / 2)",
        "period_equivalent(period_equivalent(sum(rows.amount), 'quarter'), 'year')",
    ],
)
async def test_conversion_inside_and_outside_reduction(expression):
    service, calls = quantities_engine()
    result = await service.execute(
        {
            "queries": [{"name": "rows", "domain": "transaction"}],
            "metrics": [{"name": "annual", "expression": expression}],
        }
    )
    assert Decimal(scalar_datasets(result)["annual"]["rows"][0]["value"]) == Decimal(
        "2957.88"
    )
    assert len(calls) == 1
    replay(result)
    snapshot, _ = materialize(result)
    cell = result["items"]["annual"]["rows"][0]["cells"]["value"]
    fact = next(e for e in snapshot.evidence if e.locator == cell)
    assert fact.quantity.currency == "USD"
    assert fact.quantity.per_unit == "year"


@pytest.mark.asyncio
@pytest.mark.parametrize("columns", [["value"], None])
async def test_row_conversion_composes_without_publishing_temporaries(
    columns,
):
    service, calls = quantities_engine()
    result = await service.execute(
        {
            "queries": [{"name": "rows", "domain": "transaction"}],
            "views": [
                {
                    "name": "annual",
                    "source": "rows",
                    "derive": [
                        {
                            "name": "double",
                            "op": "expression",
                            "expression": "amount * 2",
                        },
                        {
                            "name": "value",
                            "op": "expression",
                            "expression": "period_equivalent(double, 'year') / 2",
                        },
                    ],
                    "columns": columns,
                }
            ],
        }
    )
    assert [Decimal(r["value"]) for r in scalar_datasets(result)["annual"]["rows"]] == [
        Decimal(v) * 12 for v in ("20", "20", "13.49", "186.50", "6.50")
    ]
    assert not any(
        k.startswith("__expr_") for k in result["items"]["annual"]["columns"]
    )
    if columns is not None:
        assert set(result["items"]["annual"]["columns"]) == {"value"}
    assert len(calls) == 1
    replay(result)


@pytest.mark.asyncio
async def test_mixed_periods_normalize_before_reduction_in_one_native_source(
    monkeypatch,
):
    from sqlalchemy import Numeric, String, column, select, values

    from tests.vql.test_domain_protocol import engine
    from vestry.vql.native_plan import NativePlan, NativeSource
    from vestry.vql.parameters import Parameters

    service, _ = engine(n=2000)
    relation = service.catalog.resolve("transaction")
    data = await relation.execute(Parameters())
    for i, row in enumerate(data["items"]):
        row.update(amount="120", currency="HKD", cadence="year" if i % 2 else "month")
    table = values(
        column("transaction_id", String),
        column("amount", Numeric),
        column("currency", String),
        column("cadence", String),
        name="periods",
    ).data(
        [
            (r["transaction_id"], Decimal(r["amount"]), r["currency"], r["cadence"])
            for r in data["items"]
        ]
    )
    reads = []

    async def read(parameters):
        reads.append(parameters)
        return NativeSource(
            select(table),
            ("transaction_id",),
            lambda rows: {"items": rows, "query_scope": data["query_scope"]},
        )

    def extract(payload):
        return [
            o.model_copy(update={"per_unit": r["cadence"]})
            for o, r in zip(
                relation.extractors[0](payload), payload["items"], strict=True
            )
        ]

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=read,
                extractors=(extract,),
                columns={
                    "transaction_id": {"type": "string"},
                    "currency": {"type": "string"},
                    "cadence": {"type": "string"},
                    "amount": {
                        "type": "quantity",
                        "currency_field": "currency",
                        "per_unit_field": "cadence",
                        "per_unit_values": {"year": "year", "month": "month"},
                    },
                },
                default_columns=("amount",),
            )
        ]
    )
    views = []
    original = NativePlan.view

    def measured(self, operation):
        views.append(operation.name)
        return original(self, operation)

    monkeypatch.setattr(NativePlan, "view", measured)
    result = await service.execute(
        {
            "queries": [{"name": "rows", "domain": "transaction"}],
            "metrics": [
                {
                    "name": "monthly",
                    "expression": "sum(period_equivalent(rows.amount, 'month'))",
                },
                {
                    "name": "double",
                    "expression": "sum(period_equivalent(rows.amount, 'month')) * 2",
                },
            ],
        }
    )
    data = scalar_datasets(result)
    assert Decimal(data["monthly"]["rows"][0]["value"]) == 130000
    assert Decimal(data["double"]["rows"][0]["value"]) == 260000
    assert len(reads) == len(views) == 1
    assert len(result["sources"][0]["data"]["items"]) == 2000
    replay(result)


@pytest.mark.asyncio
async def test_scalar_nominal_rate_retains_assumption_and_converts_before_compounding():
    from tests.vql.test_domain_protocol import engine

    service, calls = engine()
    native = NativeRuntime(service)
    publication = await native.query(
        {
            "inputs": [
                assumption("annual", "12", "percent/year"),
                assumption("month", "1", "month"),
                assumption("capital", "10000", "HKD"),
            ],
            "metrics": [
                {"name": "monthly", "expression": "period_equivalent(annual, 'month')"},
                {
                    "name": "future",
                    "expression": (
                        "capital * (1 + percent_to_ratio("
                        "period_equivalent(annual, 'month')) * month) ** 2"
                    ),
                },
                {
                    "name": "annual_again",
                    "expression": "period_equivalent(monthly, 'year')",
                },
            ],
            "outputs": ["monthly", "future", "annual_again"],
        }
    )
    result = publication.bundle
    data = scalar_datasets(result)
    assert Decimal(data["monthly"]["rows"][0]["value"]) == 1
    assert Decimal(data["future"]["rows"][0]["value"]) == 10201
    assert Decimal(data["annual_again"]["rows"][0]["value"]) == 12
    assert calls == []
    replay(result)


@pytest.mark.asyncio
async def test_calendar_rates_do_not_assume_a_fixed_days_per_month():
    service, _ = quantities_engine()
    with pytest.raises(ValueError, match="Calendar and fixed-day"):
        await service.execute(
            {
                "queries": [{"name": "rows", "domain": "transaction"}],
                "metrics": [
                    {
                        "name": "daily",
                        "expression": "period_equivalent(sum(rows.amount), 'day')",
                    }
                ],
            }
        )
