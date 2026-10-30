"""Native currency values and selected proof members share one PostgreSQL plan."""

from dataclasses import replace
from decimal import Decimal

import pytest
from pydantic_core import to_jsonable_python
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_quantity_derivations import quantities_engine
from vestry.vql.catalog import Catalog
from vestry.vql.native_plan import NativeSource


@pytest.mark.asyncio
@pytest.mark.parametrize("currency", ["HKD", "USD"])
@pytest.mark.parametrize(
    "expression",
    [
        "balance.value / (total.amount / months.value)",
        "balance.value * months.value / total.amount",
        "months.value * (balance.value / total.amount)",
    ],
)
async def test_native_constant_currency_is_bound_before_compound_metrics(
    currency, expression
):
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_native_compounding import assumption
    from tests.vql.test_native_sources_postgres import replay

    service, _ = quantities_engine(per_unit=None)
    original = service.catalog.resolve("transaction")

    async def read(_):
        table = values(
            column("transaction_id", String),
            column("amount", Numeric),
            column("currency", String),
            name="source",
        ).data([("a", Decimal(10), "HKD"), ("b", Decimal(20), "HKD")])
        return NativeSource(
            select(table),
            ("transaction_id",),
            lambda rows: {
                "items": to_jsonable_python(rows),
                "query_scope": {"ledger_id": "L1"},
            },
            constants={"currency": "HKD"},
        )

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=read,
                columns={
                    "transaction_id": {"type": "string"},
                    "amount": {"type": "quantity", "currency_field": "currency"},
                    "currency": {"type": "string"},
                },
                default_columns=("amount",),
            )
        ]
    )
    native = NativeRuntime(service)
    request = {
        "queries": [{"name": "tx", "domain": "transaction"}],
        "views": [
            {
                "name": "total",
                "source": "tx",
                "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
            }
        ],
        "inputs": [
            assumption("balance", "100", currency),
            assumption("months", "6", "month"),
        ],
        "metrics": [{"name": "runway", "expression": expression}],
        "outputs": ["runway"],
    }
    if currency != "HKD":
        with pytest.raises(ValueError, match="Unresolved product units"):
            await native.query(request)
        return
    result = await native.query(request)
    assert Decimal(result.result["items"]["runway"]["rows"][0]["value"]["value"]) == 20
    assert result.result["items"]["runway"]["columns"]["value"]["unit"] == "month"
    replay(native.bundles[-1])


@pytest.mark.asyncio
@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("mode", ["direct", "inverse", "cross", "identity"])
async def test_native_currency_filters_and_aggregates_before_capture(
    mode, monkeypatch, grouped
):
    service, _ = quantities_engine()
    tx = service.catalog.resolve("transaction")
    fx = service.catalog.resolve("financial", "fx")
    captures = []
    currency = "HKD" if mode == "identity" else "USD"
    pairs = {
        "direct": [("USD", "HKD", Decimal("7.846"))],
        "inverse": [("HKD", "USD", Decimal("0.125"))],
        "cross": [("USD", "EUR", Decimal("0.9")), ("EUR", "HKD", Decimal("8.7"))],
        "identity": [],
    }[mode]

    async def transactions(_):
        t = values(
            column("transaction_id", String),
            column("amount", Numeric),
            column("currency", String),
            name="tx",
        ).data(
            [("selected", Decimal("20"), currency), ("excluded", Decimal("999"), "GBP")]
        )

        def capture(rows):
            captures.extend(rows)
            return {
                "items": to_jsonable_python(rows),
                "query_scope": {"ledger_id": "L1"},
            }

        return NativeSource(select(t), ("transaction_id",), capture)

    async def rates(_):
        # Keep an unrelated observation so even the identity plan has a valid
        # source relation; it must not be captured in the selected proof.
        t = values(
            column("base_currency", String),
            column("quote_currency", String),
            column("rate", Numeric),
            name="fx",
        ).data([*pairs, ("JPY", "HKD", Decimal("0.05"))])

        def capture(rows):
            return {
                "rates": [
                    {
                        **row,
                        "rate": str(row["rate"]),
                        "observed_at": "2026-10-19",
                        "source": "fixture",
                    }
                    for row in rows
                ],
                "query_scope": {"reporting_currency": "HKD", "ledger_id": "L1"},
            }

        return NativeSource(
            select(t),
            ("base_currency", "quote_currency"),
            capture,
            scope={"reporting_currency": "HKD"},
        )

    service.catalog = Catalog(
        [
            replace(
                tx,
                execute=transactions,
                columns={
                    "transaction_id": {"type": "string"},
                    "amount": {"type": "quantity", "currency_field": "currency"},
                    "currency": {"type": "string"},
                },
                default_columns=("amount",),
            ),
            replace(fx, execute=rates),
        ]
    )

    def no_rebind(*_args, **_kwargs):
        raise AssertionError(
            "Native currency rows must never leave SQL for array rebinding"
        )

    monkeypatch.setattr(
        "vestry.postgres_relations.PostgresRelations.bind_values", no_rebind
    )
    plan = {
        "queries": [
            {"name": "records", "domain": "transaction"},
            {"name": "fx", "domain": "financial", "view": "fx"},
        ],
        "views": [
            {
                "name": "converted",
                "source": "records",
                "derive": [
                    {
                        "name": "hkd",
                        "op": "expression",
                        "expression": "convert_currency(amount, 'HKD', fx)",
                    }
                ],
                "where": [{"field": "transaction_id", "op": "eq", "value": "selected"}],
                "aggregates": [{"name": "amount", "op": "sum", "field": "hkd"}],
            }
        ],
        "outputs": ["converted"],
    }
    if not grouped:
        plan["views"][0].pop("aggregates")
    result = await service.execute(plan)

    assert [row["transaction_id"] for row in captures] == ["selected"]
    expected = {
        "direct": "156.92",
        "inverse": "160",
        "cross": "156.6",
        "identity": "20",
    }[mode]
    assert Decimal(
        scalar_datasets(result)["converted"]["rows"][0]["amount" if grouped else "hkd"]
    ) == Decimal(expected)
    from tests.vql.test_native_sources_postgres import replay

    replay(result)
    fx_rows = next(
        s["data"]["rates"] for s in result["sources"] if s["producer"] == "fx"
    )
    assert len(fx_rows) == len(pairs)
