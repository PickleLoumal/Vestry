"""Timestamp grouping uses PostgreSQL calendars and preserves source instants."""

from dataclasses import replace
from datetime import datetime

import pytest
from pydantic_core import to_jsonable_python
from sqlalchemy import DateTime, Integer, column, select, text, values

from tests.support.vql_database import relational_session
from tests.support.vql_projection import runtime_datasets
from tests.vql.test_domain_protocol import engine, materialize
from tests.vql.test_native_plan import bind_plan
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.vql.catalog import Catalog
from vestry.vql.contracts import Program
from vestry.vql.native_plan import NativePlan, NativeSource
from vestry.vql.observation_storage import observation_records


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "instant,zone,unit,expected",
    [
        ("2024-03-01T00:30:00+00:00", "America/Los_Angeles", "month", "2024-02-01"),
        ("2024-03-01T00:30:00+00:00", "Asia/Hong_Kong", "month", "2024-03-01"),
        ("2024-03-10T09:59:00+00:00", "America/Los_Angeles", "day", "2024-03-10"),
        ("2024-03-10T10:01:00+00:00", "America/Los_Angeles", "day", "2024-03-10"),
        ("2024-01-01T01:00:00+00:00", "America/Los_Angeles", "week", "2023-12-25"),
        ("2024-01-01T09:00:00+08:00", "America/Los_Angeles", "year", "2023-01-01"),
        ("2024-03-01T00:30:00", "America/Los_Angeles", "month", "2024-03-01"),
    ],
)
async def test_timestamp_calendar_bucket_is_native_and_source_bound(
    monkeypatch, instant, zone, unit, expected
):
    service, reads = engine()
    service.catalog = Catalog(
        [
            replace(
                service.catalog.resolve("transaction"),
                columns={
                    "id": {"type": "integer"},
                    "recorded_at": {"type": "string", "format": "date-time"},
                },
                keys=("id",),
                default_columns=("recorded_at",),
                extractors=(),
            )
        ]
    )
    prepared = service.prepare(
        Program.model_validate(
            {
                "queries": [{"name": "entries", "domain": "transaction"}],
                "views": [
                    {
                        "name": "buckets",
                        "source": "entries",
                        "derive": [
                            {
                                "name": "bucket",
                                "op": "date_bucket",
                                "field": "recorded_at",
                                "unit": unit,
                                "timezone": zone,
                            }
                        ],
                        "columns": ["recorded_at", "bucket"],
                        "order_by": [{"field": "id"}],
                    }
                ],
                "outputs": ["buckets"],
            }
        )
    )
    value = datetime.fromisoformat(instant)
    timestamps = values(
        column("id", Integer),
        column("recorded_at", DateTime(timezone=value.tzinfo is not None)),
        name="instants",
    ).data([(1, value), (2, None)])
    source = NativeSource(
        select(timestamps.c.id, timestamps.c.recorded_at),
        ("id",),
        lambda rows: {
            "items": to_jsonable_python(rows),
            "query_scope": {"ledger_id": "L1"},
        },
    )
    plan = NativePlan()
    plan.source("entries", source)
    for operation in prepared.plan.operators:
        plan.view(operation)
    async with relational_session() as session:
        # An unrelated database session timezone must not affect the bucket.
        await session.execute(text("SET LOCAL TIME ZONE 'Pacific/Auckland'"))
        streams = await plan.execute(session, prepared.plan.outputs)
    with monkeypatch.context() as patch:

        def repeated_calculation(*_args):
            raise AssertionError("The SQL calendar must not be recomputed in Python")

        patch.setattr("vestry.attribution.temporal.date_buckets", repeated_calculation)
        bundle = await bind_plan(
            plan,
            engine=service,
            prepared=prepared,
            sources={"entries": source},
            streams=streams,
        )
    assert reads == []
    rows = runtime_datasets(bundle)["buckets"]["rows"]
    assert [row["bucket"]["value"] for row in rows] == [expected, None]
    derivations = [
        observation["derivation"]
        for observation in observation_records(bundle)
        if observation.get("derivation", {}).get("kind") == "date_bucket"
    ]
    assert len(derivations) == 2
    assert all(d["timezone"] == zone for d in derivations)
    snapshot, projection = materialize(bundle)
    answer = AnswerAttributor.compile_results(
        references=(projection["items"]["buckets"]["ref"],), evidence=snapshot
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
