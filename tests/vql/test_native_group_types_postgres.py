from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.vql.catalog import Catalog
from vestry.vql.native_plan import NativeSource


@pytest.mark.asyncio
@pytest.mark.parametrize("include_sibling", [False, True])
async def test_grouped_amount_uses_filtered_type_from_the_sql_node(include_sibling):
    service, _ = engine()
    relation = service.catalog.resolve("transaction")
    entries = values(
        column("transaction_id", String),
        column("description", String),
        column("amount", Numeric),
        column("currency", String),
        column("account_id", String),
        name="entries",
    ).data(
        [
            (f"t{i}", "Meal", Decimal(i), currency, "a")
            for i, currency in enumerate(["HKD", "USD", "HKD", "USD"], 1)
        ]
    )

    async def source(_parameters):
        return NativeSource(
            select(entries),
            ("transaction_id",),
            lambda rows: {"items": rows, "query_scope": {"ledger_id": "L1"}},
        )

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=source,
                execution="relation",
                columns={
                    **relation.columns,
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency_field": "currency",
                        "measure": "cash_flow_amount",
                    },
                },
            )
        ]
    )
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "hkd",
                    "source": "tx",
                    "columns": ["amount", "n"],
                    "where": [{"field": "currency", "op": "eq", "value": "HKD"}],
                    "group_by": ["amount"],
                    "aggregates": [{"name": "n", "op": "count"}],
                },
                {
                    "name": "usd",
                    "source": "tx",
                    "columns": ["amount"],
                    "where": [{"field": "currency", "op": "eq", "value": "USD"}],
                },
            ],
            "outputs": ["hkd", *(["usd"] if include_sibling else [])],
        }
    )
    rows = scalar_datasets(bundle)["hkd"]["rows"]
    assert sorted(Decimal(row["amount"]) for row in rows) == [1, 3]
    assert all(Decimal(row["n"]) == 1 for row in rows)
    assert bundle["items"]["hkd"]["columns"]["amount"]["currency"] == "HKD"
    assert_proof(bundle, "hkd")
    if include_sibling:
        sibling = scalar_datasets(bundle)["usd"]["rows"]
        assert sorted(Decimal(row["amount"]) for row in sibling) == [2, 4]
        assert_proof(bundle, "usd")


@pytest.mark.asyncio
@pytest.mark.parametrize("aggregate_first", [False, True])
async def test_sealing_sibling_outputs_does_not_relabel_source_coordinates(
    aggregate_first,
):
    service, _ = engine(currencies=["HKD", "USD"])
    relation = service.catalog.resolve("transaction")
    service.catalog = Catalog(
        [
            replace(
                relation,
                columns={
                    **relation.columns,
                    "amount": {
                        "type": "quantity",
                        "unit": "currency",
                        "currency_field": "currency",
                    },
                },
            )
        ]
    )
    names = ["totals", "rows"] if aggregate_first else ["rows", "totals"]
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "totals",
                    "source": "tx",
                    "group_by": ["description"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                },
                {
                    "name": "rows",
                    "source": "tx",
                    "columns": ["description", "amount", "currency"],
                },
            ],
            "outputs": names,
        }
    )
    assert bundle["items"]["rows"]["columns"]["currency"]["label"] == "Currency"
    assert (
        bundle["items"]["totals"]["columns"]["__aggregate_0_currency"]["label"]
        == "  aggregate 0 currency"
    )
    assert_proof(bundle, "rows")
    assert_proof(bundle, "totals")
