import json
from decimal import Decimal

import pytest
from sqlalchemy import Integer, Numeric, String, cast, column, null, select, values

from tests.support.vql_database import relational_session
from vestry.vql.contracts import Join, View
from vestry.vql.native_plan import NativePlan, NativeSource
from vestry.vql.observation_storage import observation_records


async def bind_plan(plan, *, engine, prepared, sources, streams):
    from vestry.vql.results import seal_result

    output = {
        "protocol": "vql/1",
        "sources": [],
        "items": {},
        "observations": [],
        "plan": prepared.program.model_dump(mode="json"),
        "outputs": list(prepared.plan.outputs),
        "read_sources": [],
    }
    observations = {}
    await plan.bind(
        engine=engine,
        prepared=prepared,
        sources=sources,
        streams=streams,
        output=output,
        observations=observations,
        captured={},
    )
    return seal_result(output, observations)


def source(rows):
    relation = values(
        column("id", Integer),
        column("group_name", String),
        column("amount", Numeric),
        name="fixture",
    ).data(rows)
    return NativeSource(select(relation), ("id",), lambda rows: {"items": rows})


@pytest.mark.asyncio
async def test_native_capture_reuses_aliases_and_invalidates_writes():
    from dataclasses import replace

    from tests.vql.test_domain_protocol import engine
    from vestry.query_session import QuerySession, query_session_scope, writing_scope
    from vestry.vql.catalog import Catalog

    service, _ = engine()
    captures = []

    def capture(rows):
        captures.append(rows)
        return {
            "items": [{**row, "currency": "HKD"} for row in rows],
            "query_scope": {"ledger_id": "L1"},
        }

    async def read(_parameters):
        return replace(source([(1, "a", 5), (2, "b", 7)]), capture=capture)

    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                execute=read,
                columns={"id": {"type": "integer"}, "amount": {"type": "quantity"}},
                keys=("id",),
                default_columns=("amount",),
            )
        ]
    )

    async def query(name, *, selected_id=None):
        return await service.execute(
            {
                "queries": [{"name": name, "domain": "transaction"}],
                **(
                    {
                        "views": [
                            {
                                "name": "selected",
                                "source": name,
                                "where": [
                                    {"field": "id", "op": "eq", "value": selected_id}
                                ],
                            }
                        ],
                        "outputs": ["selected"],
                    }
                    if selected_id is not None
                    else {}
                ),
            }
        )

    with query_session_scope(QuerySession(), ("user", "ledger")):
        first = await query("first")
        renamed = await query("renamed")
        assert len(captures) == 1
        assert first["sources"][0]["capture_id"] == renamed["sources"][0]["capture_id"]
        assert {
            o["metadata"]["source_identity"]
            for o in observation_records(first)
            if o["locator"].startswith("sources.")
        } == {
            o["metadata"]["source_identity"]
            for o in observation_records(renamed)
            if o["locator"].startswith("sources.")
        }

        def identities(bundle):
            return {
                o["locator"]: o["metadata"]["source_identity"]
                for o in observation_records(bundle)
                if o["locator"].startswith("sources.")
            }

        selected = await query("subset", selected_id=2)
        assert len(captures) == 2
        assert len(selected["sources"][0]["data"]["items"]) == 1
        assert (
            identities(selected)["sources.0.data.items.0.amount"]
            == identities(first)["sources.0.data.items.1.amount"]
        )
        assert (
            identities(first)["sources.0.data.items.0.amount"]
            != identities(first)["sources.0.data.items.1.amount"]
        )
        with writing_scope():
            pass
        refreshed = await query("first")
        assert len(captures) == 3
        assert (
            refreshed["sources"][0]["capture_id"] != first["sources"][0]["capture_id"]
        )
        assert (
            identities(refreshed)["sources.0.data.items.0.amount"]
            != identities(first)["sources.0.data.items.0.amount"]
        )


@pytest.mark.asyncio
async def test_overlapping_native_results_keep_fact_identity_and_complete_proofs():
    from dataclasses import replace

    from tests.support.vql_projection import inspect_publication
    from tests.support.vql_publication import NativeRuntime
    from tests.vql.test_domain_protocol import engine
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.query_session import (
        QuerySession,
        query_session_scope,
        read_version_scope,
    )
    from vestry.vql.catalog import Catalog
    from vestry.vql.parameters import Parameters

    class Snapshot(Parameters):
        as_of: str = "2026-10-26"
        currency: str = "HKD"

    async def read(parameters):
        return replace(
            source([(1, "a", 5), (2, "b", 5)]),
            capture=lambda rows: {
                "items": [{**row, "currency": parameters.currency} for row in rows],
                "query_scope": {"ledger_id": "L1", **parameters.model_dump()},
            },
        )

    service, _ = engine()
    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                parameters=Snapshot,
                execute=read,
                columns={"id": {"type": "integer"}, "amount": {"type": "quantity"}},
                keys=("id",),
                default_columns=("amount",),
            )
        ]
    )
    runtime = NativeRuntime(service)

    async def query(*, subset=False, parameters=None, total=False):
        result = await runtime.query(
            {
                "queries": [
                    {
                        "name": "tx",
                        "domain": "transaction",
                        "parameters": parameters or {},
                    }
                ],
                "views": [
                    {
                        "name": "selected",
                        "source": "tx",
                        **(
                            {"where": [{"field": "id", "op": "eq", "value": 2}]}
                            if subset
                            else {}
                        ),
                        **(
                            {
                                "aggregates": [
                                    {"name": "total", "op": "sum", "field": "amount"}
                                ]
                            }
                            if total
                            else {}
                        ),
                    }
                ],
                "outputs": ["selected"],
            }
        )
        return inspect_publication(result)["items"]["selected"]

    with query_session_scope(QuerySession(), "L1"):
        with read_version_scope(1):
            selected = await query(subset=True)
            complete = await query()
            total = await query(total=True)
            other_date = await query(parameters={"as_of": "2026-10-25"})
            other_currency = await query(parameters={"currency": "CNY"})
        with read_version_scope(2):
            revised = await query()

    def refs(table):
        return [row["amount"]["ref"] for row in table["rows"]]

    assert refs(selected) == [refs(complete)[1]]
    assert refs(complete)[0] != refs(complete)[1]  # Equal amounts, different records.
    for different in (other_date, other_currency, revised):
        assert set(refs(different)).isdisjoint(refs(complete))
    assert Decimal(total["rows"][0]["total"]["value"]) == 10
    answer = AnswerAttributor.compile_results(
        references=tuple(table["ref"] for table in (selected, complete, total)),
        evidence=runtime.run.freeze(),
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert verification.status == "passed"


@pytest.mark.asyncio
async def test_native_selection_aggregation_reads_only_contributing_source_rows():
    plan = NativePlan()
    plan.source("entries", source([(1, "a", 5), (2, "a", 7), (3, "b", 100)]))
    plan.view(
        View.model_validate(
            {
                "name": "selected",
                "source": "entries",
                "where": [{"field": "amount", "op": "lt", "value": 50}],
            }
        )
    )
    plan.view(
        View.model_validate(
            {
                "name": "totals",
                "source": "selected",
                "group_by": ["group_name"],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            }
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["totals"])
    assert sorted(r["id"] for r in result["rows_entries"]) == [1, 2]
    assert result["rows_totals"][0]["a0"] == Decimal(12)
    assert len(result["edges_totals_selected"]) == 2
    assert "UNNEST" not in plan.postgres.compile_results(plan.streams(["totals"])).sql()


@pytest.mark.asyncio
async def test_native_join_members_retain_bag_multiplicity_and_source_once():
    plan = NativePlan()
    plan.source("entries", source([(1, "a", 5), (2, "b", 7)]))
    plan.source("labels", source([(11, "a", 0), (12, "a", 0)]))
    plan.join(
        Join.model_validate(
            {
                "name": "joined",
                "left": "entries",
                "right": "labels",
                "on": {"group_name": "group_name"},
                "how": "inner",
                "cardinality": "one_to_many",
            }
        )
    )
    plan.view(
        View.model_validate(
            {
                "name": "totals",
                "source": "joined",
                "aggregates": [{"name": "total", "op": "sum", "field": "left.amount"}],
            }
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["totals"])
    assert result["rows_totals"][0]["a0"] == Decimal(10)
    assert len(result["edges_totals_joined"]) == 2
    assert len(result["rows_entries"]) == 1
    assert len(result["rows_labels"]) == 2


@pytest.mark.asyncio
async def test_native_having_null_groups_and_empty_count():
    plan = NativePlan()
    plan.source("entries", source([(1, None, 5), (2, None, 7), (3, "b", 1)]))
    plan.view(
        View.model_validate(
            {
                "name": "totals",
                "source": "entries",
                "group_by": ["group_name"],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                "having": [{"field": "total", "op": "gte", "value": 10}],
            }
        )
    )
    plan.view(
        View.model_validate(
            {
                "name": "empty",
                "source": "entries",
                "where": [{"field": "id", "op": "eq", "value": 100}],
                "aggregates": [{"name": "count", "op": "count"}],
            }
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["totals", "empty"])
    assert result["rows_totals"][0]["g0"] is None
    assert result["rows_totals"][0]["a0"] == Decimal(12)
    assert len(result["edges_totals_entries"]) == 2
    assert result["rows_empty"][0]["a0"] == 0
    assert result["edges_empty_entries"] == []


@pytest.mark.asyncio
async def test_native_projected_outer_join_retains_immediate_records_and_nulls():
    plan = NativePlan()
    plan.source("entries", source([(1, "a", 5), (2, "b", 7)]))
    plan.source("labels", source([(11, "a", 0), (12, "a", 0)]))
    plan.view(View(name="left", source="entries", columns=["id", "group_name"]))
    plan.join(
        Join(
            name="joined",
            left="left",
            right="labels",
            on={"group_name": "group_name"},
            how="left",
            cardinality="one_to_many",
        )
    )
    plan.view(View(name="shown", source="joined", columns=["left.id", "right.id"]))
    async with relational_session() as session:
        result = await plan.execute(session, ["shown"])
    assert len(result["rows_shown"]) == 3
    assert {row["__left"] for row in result["rows_joined"]} == {
        row["__row"] for row in result["rows_left"]
    }
    assert sum(row["__right"] is None for row in result["rows_joined"]) == 1
    assert {
        row["__right"] for row in result["rows_joined"] if row["__right"] is not None
    } == {row["__row"] for row in result["rows_labels"]}
    assert sorted(row["id"] for row in result["rows_entries"]) == [1, 2]
    assert sorted(row["id"] for row in result["rows_labels"]) == [11, 12]


@pytest.mark.asyncio
async def test_native_self_join_keeps_both_operand_occurrences():
    plan = NativePlan()
    plan.source("entries", source([(1, "a", 5), (2, "a", 7)]))
    plan.join(
        Join(
            name="pairs",
            left="entries",
            right="entries",
            on={"group_name": "group_name"},
            cardinality="many_to_many",
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["pairs"])
    assert len(result["rows_pairs"]) == 4
    identities = {row["__row"] for row in result["rows_entries"]}
    assert {(row["__left"], row["__right"]) for row in result["rows_pairs"]} == {
        (left, right) for left in identities for right in identities
    }
    assert len(result["rows_entries"]) == 2


@pytest.mark.asyncio
async def test_native_outputs_keep_requested_source_and_selected_members():
    plan = NativePlan()
    plan.source("entries", source([(1, "a", 5), (2, "a", 7), (3, "b", 100)]))
    plan.view(
        View.model_validate(
            {
                "name": "small",
                "source": "entries",
                "where": [{"field": "amount", "op": "lt", "value": 50}],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            }
        )
    )
    plan.view(
        View.model_validate(
            {
                "name": "large",
                "source": "entries",
                "where": [{"field": "amount", "op": "gte", "value": 50}],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
            }
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["entries", "small", "large"])
    assert len(result["rows_entries"]) == 3
    assert result["rows_small"][0]["a0"] == 12
    assert result["rows_large"][0]["a0"] == 100
    assert len(result["edges_small_entries"]) == 2
    assert len(result["edges_large_entries"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", [None, 7])
async def test_native_sql_members_bind_existing_full_evidence_and_replay(limit):
    from dataclasses import replace

    from tests.support.vql_projection import scalar_datasets
    from tests.vql.test_domain_protocol import engine, materialize
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.vql.catalog import Catalog
    from vestry.vql.contracts import Program

    service, calls = engine()
    original = service.catalog.resolve("transaction")
    service.catalog = Catalog(
        [
            replace(
                original,
                columns={
                    "id": {"type": "integer"},
                    "group_name": {"type": "string"},
                    "amount": {"type": "quantity"},
                    "currency": {"type": "string"},
                },
                keys=("id",),
                default_columns=("group_name", "amount"),
            )
        ]
    )
    request = Program.model_validate(
        {
            "queries": [{"name": "entries", "domain": "transaction"}],
            "views": [
                {
                    "name": "selected",
                    "source": "entries",
                    "where": [{"field": "group_name", "value": "selected"}],
                    "order_by": [{"field": "id"}],
                    "limit": limit,
                },
                {
                    "name": "total",
                    "source": "selected",
                    "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
                },
            ],
        }
    )
    prepared = service.prepare(request)
    sql_source = source(
        [
            (index, "selected" if index % 100 == 0 else "other", Decimal("1.23"))
            for index in range(2000)
        ]
    )
    sql_source = replace(
        sql_source,
        capture=lambda rows: {
            "items": [{**row, "currency": "HKD"} for row in rows],
            "query_scope": {"ledger_id": "fixture", "as_of": "2026-10-17"},
        },
    )
    plan = NativePlan()
    plan.source("entries", sql_source)
    for operation in prepared.plan.operators:
        plan.view(operation)
    async with relational_session() as session:
        streams = await plan.execute(session, prepared.plan.outputs)
    bundle = await bind_plan(
        plan,
        engine=service,
        prepared=prepared,
        sources={"entries": sql_source},
        streams=streams,
    )
    assert calls == []  # The complete-result Python producer never runs.
    count = 20 if limit is None else limit
    assert len(bundle["sources"][0]["data"]["items"]) == count
    assert (
        Decimal(scalar_datasets(bundle)["total"]["rows"][0]["amount"])
        == Decimal("1.23") * count
    )
    snapshot, projection = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projection["items"]["total"]["ref"],),
        evidence=snapshot,
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    verification = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verification.status == "passed", verification
    assert len(answer.attribution.formulas[0].input_evidence_ids) == count


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,expected_ids", [(0, []), (1, [3]), (None, [1, 2, 3])])
async def test_native_group_limit_retains_only_selected_group_members(
    limit, expected_ids
):
    plan = NativePlan()
    plan.source(
        "entries", source([(1, "a", 5), (2, "a", 7), (3, "b", 100), (4, "c", 1)])
    )
    plan.view(
        View.model_validate(
            {
                "name": "totals",
                "source": "entries",
                "group_by": ["group_name"],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                "having": [{"field": "total", "op": "gte", "value": 10}],
                "order_by": [{"field": "total", "descending": True}],
                "limit": limit,
            }
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["totals"])
    assert sorted(row["id"] for row in result["rows_entries"]) == expected_ids
    assert [row["a0"] for row in result["rows_totals"]] == (
        [] if limit == 0 else [100] if limit == 1 else [100, 12]
    )
    assert len(result["edges_totals_entries"]) == len(expected_ids)


@pytest.mark.asyncio
@pytest.mark.parametrize("grouped", [False, True])
@pytest.mark.parametrize("chained", [False, True])
async def test_native_date_bucket_is_computed_in_sql_and_its_proof_replays(
    monkeypatch, grouped, chained
):
    from dataclasses import replace
    from datetime import date

    from pydantic_core import to_jsonable_python
    from sqlalchemy import Date

    from tests.support.vql_projection import runtime_datasets
    from tests.vql.test_domain_protocol import engine, materialize
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.vql.catalog import Catalog
    from vestry.vql.contracts import Program

    service, calls = engine()
    original = service.catalog.resolve("transaction")
    service.catalog = Catalog(
        [
            replace(
                original,
                columns={
                    "id": {"type": "integer"},
                    "date": {"type": "string", "format": "date"},
                    "amount": {"type": "quantity"},
                    "currency": {"type": "string"},
                },
                keys=("id",),
                default_columns=("date", "amount"),
            )
        ]
    )
    request = Program.model_validate(
        {
            "queries": [{"name": "entries", "domain": "transaction"}],
            "views": [
                {
                    "name": "dated",
                    "source": "entries",
                    "derive": [
                        {
                            "name": "month",
                            "op": "date_bucket",
                            "field": "date",
                            "unit": "month",
                        }
                    ],
                    **(
                        {
                            "group_by": ["month"],
                            "aggregates": [
                                {"name": "amount", "op": "sum", "field": "amount"}
                            ],
                        }
                        if grouped
                        else {"columns": ["month", "amount"]}
                    ),
                }
            ],
        }
    )
    if chained:
        request.views.append(
            View.model_validate(
                {
                    "name": "filtered",
                    "source": "dated",
                    "derive": [
                        {
                            "name": "year",
                            "op": "date_bucket",
                            "field": "month",
                            "unit": "year",
                        }
                    ],
                    "where": [{"field": "month", "value": "2024-02-01"}],
                }
            )
        )
        request.outputs = ["filtered"]
    relation = values(
        column("id", Integer),
        column("date", Date),
        column("amount", Numeric),
        name="dates",
    ).data(
        [
            (1, date(2024, 2, 29), Decimal("1.23")),
            (2, date(2024, 2, 1), Decimal("2.34")),
            (3, None, Decimal("4.56")),
        ]
    )
    source = NativeSource(
        select(
            relation.c.id, relation.c.date.cast(Date).label("date"), relation.c.amount
        ),
        ("id",),
        lambda rows: {
            "items": to_jsonable_python([{**row, "currency": "HKD"} for row in rows]),
            "query_scope": {"ledger_id": "L1", "as_of": "2026-10-17"},
        },
    )
    prepared = service.prepare(request)
    plan = NativePlan()
    plan.source("entries", source)
    for operation in prepared.plan.operators:
        plan.view(operation)
    async with relational_session() as session:
        streams = await plan.execute(session, prepared.plan.outputs)
    with monkeypatch.context() as patch:

        def repeated_calculation(*_args):
            raise AssertionError("SQL date values must not be recalculated in Python")

        patch.setattr("vestry.attribution.temporal.date_buckets", repeated_calculation)
        bundle = await bind_plan(
            plan,
            engine=service,
            prepared=prepared,
            sources={"entries": source},
            streams=streams,
        )
    assert calls == []
    result_name = "filtered" if chained else "dated"
    observations = {o["locator"]: o for o in observation_records(bundle)}
    for observation in observations.values():
        derivation = observation.get("derivation")
        if derivation and derivation.get("kind") == "date_bucket":
            original = observations[derivation["inputs"][0]["locator"]]
            assert (
                observation["metadata"]["scope_payload"]
                == original["metadata"]["scope_payload"]
            )
            assert (
                observation["metadata"]["scope_fingerprint"]
                == original["metadata"]["scope_fingerprint"]
            )
    rows = runtime_datasets(bundle)[result_name]["rows"]
    assert {row["month"]["value"] for row in rows} == (
        {"2024-02-01"} if chained else {"2024-02-01", None}
    )
    if chained:
        assert {row["year"]["value"] for row in rows} == {"2024-01-01"}
    assert sorted(Decimal(row["amount"]["value"]) for row in rows) == (
        ([Decimal("3.57")] if grouped else [Decimal("1.23"), Decimal("2.34")])
        + ([] if chained else [Decimal("4.56")])
    )
    snapshot, projection = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projection["items"][result_name]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verified.status == "passed", verified.model_dump_json()


@pytest.mark.asyncio
async def test_native_repeating_mean_retains_exact_arithmetic_proof():
    from dataclasses import replace

    from tests.vql.test_domain_protocol import engine, materialize
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.vql.catalog import Catalog
    from vestry.vql.contracts import Program

    service, _ = engine()
    original = service.catalog.resolve("transaction")
    service.catalog = Catalog(
        [
            replace(
                original,
                columns={
                    "id": {"type": "integer"},
                    "amount": {"type": "quantity"},
                },
                keys=("id",),
                default_columns=("amount",),
            )
        ]
    )
    prepared = service.prepare(
        Program.model_validate(
            {
                "queries": [{"name": "entries", "domain": "transaction"}],
                "views": [
                    {
                        "name": "average",
                        "source": "entries",
                        "aggregates": [
                            {"name": "amount", "op": "mean", "field": "amount"},
                        ],
                    }
                ],
            }
        )
    )
    sql_source = replace(
        source(
            [(1, "a", Decimal("1")), (2, "a", Decimal("0")), (3, "a", Decimal("0"))]
        ),
        capture=lambda rows: {
            "items": [{**row, "currency": "HKD"} for row in rows],
            "query_scope": {"ledger_id": "L1", "as_of": "2026-10-17"},
        },
    )
    plan = NativePlan()
    plan.source("entries", sql_source)
    plan.view(prepared.plan.operators[0])
    async with relational_session() as session:
        streams = await plan.execute(session, prepared.plan.outputs)
    bundle = await bind_plan(
        plan,
        engine=service,
        prepared=prepared,
        sources={"entries": sql_source},
        streams=streams,
    )
    snapshot, projection = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projection["items"]["average"]["ref"],), evidence=snapshot
    )
    proof = ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id="query",
        tool_name="vql",
        arguments={},
        payload=bundle,
    )
    verified = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof,)
    )
    assert verified.status == "passed", verified.model_dump_json()


@pytest.mark.asyncio
@pytest.mark.parametrize("empty", [False, True])
@pytest.mark.parametrize("grouped", [False, True])
async def test_native_empty_aggregate_keeps_declared_schema(empty, grouped):
    from dataclasses import replace

    from tests.support.vql_projection import runtime_datasets
    from tests.vql.test_domain_protocol import engine, extractor
    from vestry.vql.catalog import Catalog
    from vestry.vql.contracts import Program

    service, calls = engine()
    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                keys=("id",),
                columns={
                    "id": {"type": "integer"},
                    "group_name": {"type": "string"},
                    "amount": {"type": "quantity", "nullable": True},
                },
                default_columns=("amount",),
                extractors=(
                    lambda data: extractor(
                        {"items": [r for r in data["items"] if r["amount"] is not None]}
                    ),
                ),
            )
        ]
    )
    prepared = service.prepare(
        Program.model_validate(
            {
                "queries": [{"name": "entries", "domain": "transaction"}],
                "views": [
                    {
                        "name": "total",
                        "source": "entries",
                        "where": [{"field": "id", "op": "eq", "value": 100}]
                        if empty
                        else [],
                        "group_by": ["group_name"] if grouped else [],
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "amount"},
                            {"name": "count", "op": "count"},
                        ],
                        "columns": ["amount", "count"],
                    }
                ],
            }
        )
    )
    sql_source = replace(
        source([(1, "a", cast(null(), Numeric))]),
        capture=lambda rows: {
            "items": rows,
            "query_scope": {"ledger_id": "L1"},
        },
    )
    plan = NativePlan()
    plan.source("entries", sql_source)
    plan.view(prepared.plan.operators[0])
    async with relational_session() as session:
        streams = await plan.execute(session, prepared.plan.outputs)
    bundle = await bind_plan(
        plan,
        engine=service,
        prepared=prepared,
        sources={"entries": sql_source},
        streams=streams,
    )
    result = runtime_datasets(bundle)["total"]
    assert list(result["columns"]) == ["amount", "count"]
    assert result["row_count"] == (0 if empty and grouped else 1)
    for row in result["rows"]:
        assert row["amount"]["value"] is None
        assert row["count"]["value"] == str(0 if empty else 1)
    assert calls == []


@pytest.mark.asyncio
async def test_native_mean_matches_captured_decimal_result_and_proof():
    from dataclasses import replace

    from tests.support.vql_projection import scalar_datasets
    from tests.vql.test_domain_protocol import engine
    from vestry.vql.catalog import Catalog

    service, _ = engine()
    relation = service.catalog.resolve("transaction")
    data = {
        "items": [
            {"transaction_id": str(i), "amount": str(amount), "currency": "HKD"}
            for i, amount in enumerate((1, 2, 2))
        ],
        "query_scope": {"ledger_id": "fixture", "as_of": "2026-10-17"},
    }

    async def captured(_):
        return data

    sql = values(
        column("transaction_id", String),
        column("amount", Numeric),
        column("currency", String),
        name="mean_fixture",
    ).data(
        [
            (row["transaction_id"], Decimal(row["amount"]), "HKD")
            for row in data["items"]
        ]
    )

    async def native(_):
        return NativeSource(
            select(sql),
            ("transaction_id",),
            lambda rows: {"items": rows, "query_scope": data["query_scope"]},
        )

    request = {
        "queries": [{"name": "source", "domain": "transaction"}],
        "views": [
            {
                "name": "average",
                "source": "source",
                "aggregates": [{"name": "amount", "op": "mean", "field": "amount"}],
            }
        ],
    }
    service.catalog = Catalog([replace(relation, execute=captured)])
    expected = await service.execute(request)
    service.catalog = Catalog([replace(relation, execute=native)])
    actual = await service.execute(request)
    assert (
        scalar_datasets(actual)["average"]["rows"]
        == scalar_datasets(expected)["average"]["rows"]
    )
    from tests.vql.test_native_sources_postgres import replay

    replay(actual)


@pytest.mark.asyncio
async def test_native_order_survives_union_transport_and_following_projection():
    plan = NativePlan()
    plan.source(
        "entries", source([(1, "a", 3), (2, "b", None), (3, "c", 7), (4, "d", 1)])
    )
    plan.view(
        View.model_validate(
            {
                "name": "ordered",
                "source": "entries",
                "order_by": [{"field": "amount", "descending": True}],
                "columns": ["id", "amount"],
            }
        )
    )
    plan.view(
        View.model_validate(
            {
                "name": "projected",
                "source": "ordered",
                "where": [{"field": "id", "op": "ne", "value": 4}],
                "columns": ["id"],
            }
        )
    )
    plan.view(
        View.model_validate(
            {
                "name": "counts",
                "source": "entries",
                "group_by": ["group_name"],
                "aggregates": [{"name": "total", "op": "sum", "field": "amount"}],
                "order_by": [{"field": "total"}],
            }
        )
    )
    async with relational_session() as session:
        result = await plan.execute(session, ["ordered", "projected", "counts"])
    assert [int(json.loads(r["__row"])[0]) for r in result["rows_ordered"]] == [
        3,
        1,
        4,
        2,
    ]
    assert [int(json.loads(r["__row"])[0]) for r in result["rows_projected"]] == [
        3,
        1,
        2,
    ]
    assert [r["g0"] for r in result["rows_counts"]] == ["d", "a", "c", "b"]
    compiled = plan.postgres.compile_results(
        plan.streams(["projected"]),
        order_by={"rows_projected": plan.nodes["projected"].order_column},
    )
    assert compiled.args.get("order") is not None


def test_plan_retains_source_lifetime_and_reuses_only_the_same_object():
    import weakref

    plan = NativePlan()
    first = source([(1, "a", 5)])
    reference = weakref.ref(first)
    plan.source("first", first)
    del first
    assert reference() is not None
    plan.source("alias", reference())
    plan.source("second", source([(11, "a", 0)]))
    assert len(plan.postgres.sources) == 2
