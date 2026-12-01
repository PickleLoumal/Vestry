"""Evidence work follows retained coordinates, while source facts stay complete."""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import Numeric, String, column, select, values

from tests.support.vql_projection import scalar_datasets
from tests.vql.test_domain_protocol import engine
from tests.vql.test_set_analysis_postgres import assert_proof
from vestry.vql.catalog import Catalog
from vestry.vql.native_plan import NativePlan, NativeSource
from vestry.vql.observation_storage import observation_records


@pytest.mark.asyncio
async def test_group_literals_materialize_only_referenced_rows(monkeypatch):
    import vestry.vql.results as results

    service, _ = engine()
    relation = service.catalog.resolve("transaction")
    data = values(
        column("transaction_id", String),
        column("amount", Numeric),
        column("currency", String),
        column("category", String),
        column("description", String),
        name="group_materialization",
    ).data([(str(i), Decimal(i), "HKD", str(i % 4), "selected") for i in range(1000)])

    async def source(_parameters):
        return NativeSource(
            select(data),
            ("transaction_id",),
            lambda rows: {"items": rows, "query_scope": {"ledger_id": "L1"}},
        )

    service.catalog = Catalog(
        [
            replace(
                relation,
                execute=source,
                execution="relation",
                columns={**relation.columns, "category": {"type": "string"}},
            )
        ]
    )
    constructed = []
    original = results.EvidenceObservation

    def observe(**kwargs):
        if literal := kwargs.get("literal"):
            constructed.append(literal.semantic_key.field_id)
        return original(**kwargs)

    monkeypatch.setattr(results, "EvidenceObservation", observe)
    physical = {}
    original_streams = NativePlan.streams

    def streams(plan, outputs):
        selected = original_streams(plan, outputs)
        physical.update(selected)
        return selected

    monkeypatch.setattr(NativePlan, "streams", streams)
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "filtered",
                    "source": "tx",
                    "where": [
                        {"field": "description", "op": "contains", "value": "selected"}
                    ],
                },
                {
                    "name": "totals",
                    "source": "filtered",
                    "group_by": ["category", "currency"],
                    "aggregates": [{"name": "sum", "op": "sum", "field": "amount"}],
                    "order_by": [{"field": "category"}],
                },
            ],
            "outputs": ["totals"],
        }
    )
    assert constructed.count("category") == 4
    assert constructed.count("currency") == 4
    assert "description" not in constructed
    monkeypatch.setattr(results, "EvidenceObservation", original)
    assert "rows_filtered" not in physical
    assert "edges_totals_filtered" in physical
    assert len(bundle["sources"][0]["data"]["items"]) == 1000
    assert all(
        row["description"] == "selected"
        for row in bundle["sources"][0]["data"]["items"]
    )
    actual = scalar_datasets(bundle)["totals"]["rows"]
    assert [Decimal(row["sum"]) for row in actual] == [
        sum(Decimal(i) for i in range(group, 1000, 4)) for group in range(4)
    ]
    assert len(observation_records(bundle)) == 1014
    assert_proof(bundle, "totals")


async def test_deferred_literal_keeps_origins_from_all_source_views():
    service, _ = engine(n=1)
    source = service.catalog.resolve("transaction")
    alias = replace(source, view="alias", meaning="Another view of the same source")
    service.catalog = Catalog([source, alias])
    bundle = await service.execute(
        {
            "queries": [
                {"name": "first", "domain": "transaction"},
                {"name": "second", "domain": "transaction", "view": "alias"},
            ]
        }
    )
    locator = bundle["items"]["first"]["rows"][0]["cells"]["description"]
    assert locator == bundle["items"]["second"]["rows"][0]["cells"]["description"]
    literal = next(
        row for row in observation_records(bundle) if row["locator"] == locator
    )
    assert {origin["view"] for origin in literal["metadata"]["field_origins"]} == {
        "default",
        "alias",
    }
    assert_proof(bundle, "first")
    assert_proof(bundle, "second")


@pytest.mark.parametrize(
    "how,expected", [("semi", ["t1", "t2", "t3"]), ("anti", ["t0"])]
)
async def test_group_members_do_not_shrink_another_branches_selection_scope(
    how, expected
):
    service, _ = engine(n=4, currencies=["HKD", "USD"])
    bundle = await service.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "selected",
                    "source": "tx",
                    "where": [{"field": "amount", "op": "gte", "value": "2"}],
                },
                {
                    "name": "totals",
                    "source": "selected",
                    "group_by": ["currency"],
                    "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                    "order_by": [{"field": "currency"}],
                    "limit": 1,
                },
                {
                    "name": "matches",
                    "source": "joined",
                    "columns": ["left.transaction_id"],
                },
            ],
            "joins": [
                {
                    "name": "joined",
                    "left": "tx",
                    "right": "selected",
                    "on": {"transaction_id": "transaction_id"},
                    "how": how,
                    "cardinality": "many_to_many",
                }
            ],
            "outputs": ["totals", "matches"],
        }
    )
    data = scalar_datasets(bundle)
    assert (
        sorted(row["left.transaction_id"] for row in data["matches"]["rows"])
        == expected
    )
    assert Decimal(data["totals"]["rows"][0]["total"]) == 3
    assert_proof(bundle, "totals")
    assert_proof(bundle, "matches")


async def test_migrated_observations_replay_and_feed_new_calculations():
    from vestry.infrastructure.runtime_store.vql_observation_migration import (
        convert_observations,
    )
    from vestry.vql.contracts import Program, validate_bundle

    service, _ = engine(n=4)
    original = await service.execute(
        {"queries": [{"name": "tx", "domain": "transaction"}]}
    )
    legacy = {**original, "observations": observation_records(original)}
    assert convert_observations(legacy)
    legacy = validate_bundle(legacy)
    assert_proof(legacy, "tx")
    prepared = service.prepare(
        Program.model_validate(
            {
                "reuse": [{"name": "saved", "result_id": "historical"}],
                "views": [
                    {
                        "name": "totals",
                        "source": "saved",
                        "aggregates": [
                            {"name": "total", "op": "sum", "field": "amount"}
                        ],
                    }
                ],
                "outputs": ["totals"],
            }
        ),
        reused={"saved": (legacy, "tx")},
    )
    current = await service.execute_prepared(prepared)
    assert Decimal(scalar_datasets(current)["totals"]["rows"][0]["total"]) == 10
    assert_proof(current, "totals")
