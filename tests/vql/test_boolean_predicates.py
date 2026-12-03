"""Boolean selections keep SQL NULL semantics and exact evidence membership."""

from dataclasses import replace
from decimal import Decimal

import pytest
from pydantic_core import to_jsonable_python
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_publication import NativeRuntime
from tests.vql.test_native_sources_postgres import replay
from tests.vql.test_quantity_derivations import quantities_engine
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import View
from vestry.vql.native_plan import NativeSource
from vestry.vql.quantity_types import filtered_columns


def engine():
    service, _ = quantities_engine(per_unit=None)
    relation = service.catalog.resolve("transaction")
    captures = []

    async def read(_):
        table = values(
            column("transaction_id", String),
            column("amount", Numeric),
            column("currency", String),
            column("category", String),
            name="boolean_source",
        ).data(
            [
                ("classified", Decimal(10), "HKD", "Dining"),
                ("unknown", Decimal(20), "HKD", None),
                ("excluded", Decimal(100), "HKD", "Transfer"),
            ]
        )

        def capture(rows):
            captures.extend(rows)
            return {
                "items": to_jsonable_python(rows),
                "query_scope": {"ledger_id": "L1"},
            }

        return NativeSource(
            select(table), ("transaction_id",), capture, constants={"currency": "HKD"}
        )

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=read,
                columns={
                    "transaction_id": {"type": "string"},
                    "amount": {"type": "quantity", "currency_field": "currency"},
                    "currency": {"type": "string"},
                    "category": {"type": "string", "nullable": True},
                },
                default_columns=("amount",),
            )
        ]
    )
    return NativeRuntime(service), captures


EXCLUDED = {"field": "category", "op": "in", "value": ["Transfer"], "negate": True}
UNKNOWN = {"field": "category", "op": "is_null"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "condition,expected",
    [
        (EXCLUDED, {"classified"}),
        ({"op": "or", "predicates": [EXCLUDED, UNKNOWN]}, {"classified", "unknown"}),
        (
            {"op": "or", "predicates": [EXCLUDED, UNKNOWN], "negate": True},
            {"excluded"},
        ),
        (
            {
                "op": "and",
                "predicates": [
                    {"op": "or", "predicates": [EXCLUDED, UNKNOWN]},
                    {"field": "amount", "op": "gte", "value": 15},
                ],
            },
            {"unknown"},
        ),
        ({"op": "and", "predicates": []}, {"classified", "unknown", "excluded"}),
    ],
)
async def test_public_selection_and_aggregate_share_exact_native_members(
    condition, expected
):
    native, captures = engine()
    result = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {"name": "selected", "source": "tx", "where": [condition]},
                {
                    "name": "total",
                    "source": "selected",
                    "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
                },
            ],
            "outputs": ["selected", "total"],
        }
    )
    items = result.result["items"]
    assert {r["transaction_id"]["value"] for r in items["selected"]["rows"]} == expected
    assert {r["transaction_id"] for r in captures} == expected
    assert Decimal(items["total"]["rows"][0]["amount"]["value"]) == sum(
        r["amount"] for r in captures
    )
    replay(native.bundles[-1])


@pytest.mark.asyncio
async def test_nested_having_uses_aggregate_fields():
    native, _ = engine()
    result = await native.query(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "groups",
                    "source": "tx",
                    "group_by": ["category"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                    "having": [
                        {
                            "op": "or",
                            "predicates": [
                                UNKNOWN,
                                {"field": "total", "op": "lt", "value": 15},
                            ],
                        }
                    ],
                }
            ],
        }
    )
    assert sorted(
        Decimal(r["total"]["value"]) for r in result.result["items"]["groups"]["rows"]
    ) == [10, 20]
    replay(native.bundles[-1])


@pytest.mark.parametrize(
    "condition,currency",
    [
        (
            {
                "op": "and",
                "predicates": [{"field": "currency", "value": "HKD"}, UNKNOWN],
            },
            "HKD",
        ),
        (
            {
                "op": "or",
                "predicates": [
                    {"field": "currency", "value": "HKD"},
                    {"field": "currency", "value": "HKD"},
                ],
            },
            "HKD",
        ),
        (
            {
                "op": "or",
                "predicates": [
                    {"field": "currency", "value": "HKD"},
                    {"field": "currency", "value": "USD"},
                ],
            },
            None,
        ),
        (
            {
                "op": "or",
                "predicates": [{"field": "currency", "value": "HKD"}, UNKNOWN],
            },
            None,
        ),
        (
            {
                "op": "and",
                "predicates": [{"field": "currency", "value": "HKD"}],
                "negate": True,
            },
            None,
        ),
    ],
)
def test_currency_refinement_requires_all_surviving_branches(condition, currency):
    request = View(name="filtered", source="tx", where=[condition])
    result = filtered_columns(
        {"amount": {"type": "quantity", "currency_field": "currency"}}, request.where
    )
    assert result["amount"].get("currency") == currency
    assert ("currency_field" in result["amount"]) == (currency is None)
