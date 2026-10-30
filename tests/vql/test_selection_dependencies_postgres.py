from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.vql.catalog import Catalog
from vestry.vql.native_plan import NativeSource


@pytest.mark.parametrize("how", ["semi", "anti"])
@pytest.mark.parametrize("empty_right", [False, True])
async def test_selection_retains_aggregated_right_dependency_without_copying_rows(
    how, empty_right
):
    service, _ = engine()
    original = service.catalog.resolve("transaction")
    entries = values(
        column("transaction_id", String),
        column("description", String),
        column("amount", Numeric),
        column("currency", String),
        column("account_id", String),
        name="selection_entries",
    ).data(
        [
            (f"t{i}", "Meal", amount, "HKD", None if i == 4 else "a")
            for i, amount in enumerate([1, 2, 2, 3, 2])
        ]
    )

    async def source(_parameters):
        return NativeSource(
            select(entries),
            ("transaction_id",),
            lambda rows: {"items": rows, "query_scope": {"ledger_id": "L1"}},
        )

    service.catalog = Catalog([replace(original, execute=source, execution="relation")])
    result = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "right_groups",
                    "source": "tx",
                    "where": [
                        {
                            "field": "amount",
                            "op": "eq",
                            "value": 99 if empty_right else 2,
                        }
                    ],
                    "group_by": ["amount", "currency", "account_id"],
                    "aggregates": [{"name": "n", "op": "count"}],
                },
                {
                    "name": "selected",
                    "source": "joined",
                    "columns": ["left.amount"],
                },
                {
                    "name": "totals",
                    "source": "joined",
                    "aggregates": [
                        {"name": "n", "op": "count"},
                        {"name": "amount", "op": "sum", "field": "left.amount"},
                    ],
                },
            ],
            "joins": [
                {
                    "name": "joined",
                    "left": "tx",
                    "right": "right_groups",
                    "on": {
                        "amount": "amount",
                        "currency": "currency",
                        "account_id": "account_id",
                    },
                    "how": how,
                    "cardinality": "many_to_many",
                }
            ],
            "outputs": ["selected", "totals"],
        }
    )
    rows = scalar_datasets(result)["selected"]["rows"]
    expected = (
        ([] if empty_right else [Decimal(2), Decimal(2)])
        if how == "semi"
        else (
            [Decimal(1), Decimal(2), Decimal(2), Decimal(3), Decimal(2)]
            if empty_right
            else [Decimal(1), Decimal(3), Decimal(2)]
        )
    )
    actual = [
        None if row["left.amount"] is None else Decimal(row["left.amount"])
        for row in rows
    ]
    assert sorted(v for v in actual if v is not None) == sorted(
        v for v in expected if v is not None
    )
    assert actual.count(None) == expected.count(None)
    total = scalar_datasets(result)["totals"]["rows"][0]
    assert Decimal(total["n"]) == len(expected)
    assert (None if total["amount"] is None else Decimal(total["amount"])) == (
        sum(v for v in expected if v is not None) if expected else None
    )
    assert result["items"]["selected"]["scope"]["right"]["operators"][0]["where"][0][
        "value"
    ] == (99 if empty_right else 2)
    assert all(
        not field.startswith("right.")
        for field in result["items"]["selected"]["columns"]
    )
    assert_proof(result, "totals")
