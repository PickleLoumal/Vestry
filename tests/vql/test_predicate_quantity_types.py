"""A SQL equality predicate refines surviving quantity coordinates."""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine
from tests.vql.test_quantity_derivations import quantities_engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.vql.catalog import Catalog
from vestry.vql.native_plan import NativeSource
from vestry.vql.sources import DatabaseReader


@pytest.mark.parametrize("native", [False, True, "pushed"])
@pytest.mark.parametrize("currency", ["HKD", "CNY"])
@pytest.mark.parametrize("include_source", [False, True])
async def test_filtered_grouping_retains_fixed_currency_without_grouping_it(
    native, currency, include_source
):
    service, _ = engine()
    original = service.catalog.resolve("transaction")
    records = [
        {"transaction_id": f"t{i}", "amount": Decimal(10), "currency": currency}
        for i, currency in enumerate(("HKD", "HKD", "CNY", "CNY"))
    ]

    async def read(_parameters, *, selection=None, **_kwargs):
        if not native:
            return {"items": records, "query_scope": {"ledger_id": "L1"}}
        entries = values(
            column("transaction_id", String),
            column("amount", Numeric),
            column("currency", String),
            name="filtered_entries",
        ).data([(r["transaction_id"], r["amount"], r["currency"]) for r in records])
        statement = select(entries)
        if selection:
            statement = selection.project(statement).columns(*entries.c)
        return NativeSource(
            statement,
            ("transaction_id",),
            lambda rows: {"items": rows, "query_scope": {"ledger_id": "L1"}},
        )

    service.catalog = Catalog(
        [
            replace(
                original,
                execute=DatabaseReader(
                    load=None,
                    fields={"currency": lambda table: table.currency},
                    relation=read,
                )
                if native == "pushed"
                else read,
                execution="relation" if native else "snapshot",
                columns={
                    "transaction_id": {"type": "string"},
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency_field": "currency",
                    },
                    "currency": {"type": "string"},
                },
                default_columns=("amount",),
            ),
        ]
    )
    result = await service.execute(
        {
            "queries": [{"name": "t", "domain": "transaction"}],
            "views": [
                {
                    "name": "groups",
                    "source": "t",
                    "where": [{"field": "currency", "value": currency}],
                    "group_by": ["amount"],
                    "aggregates": [{"name": "n", "op": "count"}],
                    "having": [{"field": "n", "op": "gt", "value": 1}],
                },
                {
                    "name": "excess",
                    "source": "groups",
                    "derive": [
                        {
                            "name": "amount_extra",
                            "op": "expression",
                            "expression": "amount * (n - 1)",
                        }
                    ],
                },
            ],
            "metrics": [{"name": "total", "expression": "sum(excess.amount_extra)"}],
            "outputs": ["total", "t"] if include_source else ["total"],
        }
    )
    assert Decimal(scalar_datasets(result)["total"]["rows"][0]["value"]) == 10
    if include_source:
        assert len(scalar_datasets(result)["t"]["rows"]) == 4
    answer = assert_proof(result, "total")
    assert {
        evidence.quantity.currency
        for evidence in answer.attribution.evidence
        if evidence.quantity and evidence.quantity.currency
    } == {currency}


@pytest.mark.asyncio
@pytest.mark.parametrize("derived", [False, True])
@pytest.mark.parametrize("negate", [False, True])
@pytest.mark.parametrize("selected", ["HKD", "USD", "t1", "t0", None])
async def test_selected_currency_composes_with_converted_currency(
    derived, selected, negate
):
    service, reads = quantities_engine()
    original = service.catalog.resolve("transaction")

    async def read(parameters):
        data = await original.execute(parameters)
        for index, row in enumerate(data["items"]):
            row["currency"] = "HKD" if index % 2 else "USD"
        return data

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=read,
                columns={
                    **relation.columns,
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency_field": "currency",
                        "per_unit": "month",
                    },
                },
            )
            if relation is original
            else relation
            for relation in service.catalog._relations.values()
        ]
    )
    selector = "transaction_id" if selected in {"t0", "t1"} else "currency"
    request = {
        "queries": [
            {"name": "t", "domain": "transaction"},
            {"name": "fx", "domain": "financial", "view": "fx"},
        ],
        "views": [
            {
                "name": "local",
                "source": "t",
                "where": [{"field": selector, "value": selected, "negate": negate}]
                if selected
                else [],
                "group_by": ["currency"],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            },
            {
                "name": "foreign",
                "source": "t",
                "where": [{"field": "currency", "value": "USD"}],
                "derive": [
                    {
                        "name": "converted",
                        "op": "expression",
                        "expression": "convert_currency(amount, 'HKD', fx)",
                    }
                ],
                "aggregates": [{"name": "total", "op": "sum", "field": "converted"}],
            },
        ],
        "metrics": [
            {
                "name": "total",
                "expression": (
                    "sum(local.total*2)+sum(foreign.total)"
                    if derived
                    else "sum(local.total)+sum(foreign.total)"
                ),
            }
        ],
        "outputs": ["total"],
    }
    compatible = selected == "USD" if negate else selected in {"HKD", "t1"}
    if not compatible:
        error = (
            "compatible typed quantities"
            if selected is None or (negate and selected in {"t0", "t1"})
            else "different identities"
        )
        with pytest.raises(ValueError, match=error):
            await service.execute(request)
        assert len(reads) == 1
        return
    result = await service.execute(request)
    value = scalar_datasets(result)["total"]["rows"][0]["value"]
    local = Decimal("20") if selected == "t1" else Decimal("206.50")
    assert Decimal(value) == local * (2 if derived else 1) + (
        Decimal("39.99") * Decimal("7.846")
    )
    assert len(reads) == 1
    assert_proof(result, "total")
