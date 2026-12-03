from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import Integer, Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.vql.catalog import Catalog
from vestry.vql.native_plan import NativeSource


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("distinct", [False, True])
async def test_union_widens_integral_and_fractional_sources(reverse, distinct):
    service, _ = engine()
    original = service.catalog.resolve("transaction")

    def relation(name, public_type, sql_type, amounts):
        table = values(
            column("transaction_id", String),
            column("amount", sql_type),
            name=name,
        ).data([(f"{name}{index}", amount) for index, amount in enumerate(amounts)])

        async def read(_parameters):
            return NativeSource(
                select(table), ("transaction_id",), lambda rows: {"items": rows}
            )

        def observations(data):
            return [
                EvidenceObservation(
                    source="ledger",
                    kind="metric",
                    label="Amount",
                    display_value=str(row["amount"]),
                    numeric_value=Decimal(row["amount"]),
                    locator=f"items.{index}.amount",
                )
                for index, row in enumerate(data["items"])
            ]

        return replace(
            original,
            view=name,
            producer=name,
            execution="relation",
            columns={
                "transaction_id": {"type": "string"},
                "amount": {"type": public_type},
            },
            default_columns=("amount",),
            extractors=(observations,),
            execute=read,
        )

    service.catalog = Catalog(
        [
            relation("integral", "integer", Integer, [1]),
            relation("fractional", "number", Numeric, [Decimal("1.0"), Decimal("2.5")]),
        ]
    )
    sources = ["integers", "decimals"]
    bundle = await service.execute(
        {
            "queries": [
                {"name": "i", "domain": "transaction", "view": "integral"},
                {"name": "d", "domain": "transaction", "view": "fractional"},
            ],
            "views": [
                {"name": "integers", "source": "i", "columns": ["amount"]},
                {"name": "decimals", "source": "d", "columns": ["amount"]},
            ],
            "unions": [
                {
                    "name": "combined",
                    "sources": sources[::-1] if reverse else sources,
                    "distinct": distinct,
                },
            ],
            "outputs": ["combined"],
        }
    )
    rows = scalar_datasets(bundle)["combined"]["rows"]
    assert sorted(Decimal(row["amount"]) for row in rows) == (
        [Decimal(1), Decimal("2.5")]
        if distinct
        else [Decimal(1), Decimal(1), Decimal("2.5")]
    )
    assert bundle["items"]["combined"]["columns"]["amount"]["type"] == "number"
    assert_proof(bundle, "combined")


@pytest.mark.parametrize("selected", [False, True])
async def test_distinct_membership_uses_database_numeric_equality(selected):
    from tests.support.vql_database import relational_session
    from tests.vql.test_native_plan import source
    from vestry.vql.contracts import SetUnion, View
    from vestry.vql.native_plan import NativePlan

    plan = NativePlan()
    for branch, start, one in (("a", 1, "1.0"), ("b", 5, "1.00"), ("c", 9, "1")):
        entries = [
            (start, "selected", Decimal(one)),
            (start + 1, "", None),
            (start + 2, None, None),
            (start + 3, "same scale", Decimal("2.25")),
        ]
        plan.source(branch, source(entries))
        plan.view(
            View(
                name=branch + "_values", source=branch, columns=["amount", "group_name"]
            )
        )
    union = plan.union(
        SetUnion(name="u", sources=["a_values", "b_values", "c_values"], distinct=True),
        ["amount", "group_name"],
    )
    if selected:
        plan.view(
            View(
                name="filtered",
                source="u",
                where=[{"field": "group_name", "op": "eq", "value": "selected"}],
            )
        )
    async with relational_session() as session:
        result = await plan.execute(session, ["filtered" if selected else "u"])

    expected = {
        "selected": (1, 5, 9),
        "": (2, 6, 10),
        None: (3, 7, 11),
        "same scale": (4, 8, 12),
    }
    keys = {r[union.fields["group_name"]]: r["__row"] for r in result["rows_u"]}
    if selected:
        expected = {"selected": expected["selected"]}
    assert keys.keys() == expected.keys()
    for branch, index in (("a_values", 0), ("b_values", 1), ("c_values", 2)):
        assert {
            (edge["result_row"], edge["input_row"])
            for edge in result[f"edges_u_{branch}"]
        } == {(keys[label], f'["{ids[index]}"]') for label, ids in expected.items()}
