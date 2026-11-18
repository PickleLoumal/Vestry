import pytest

from tests.support.vql_projection import inspect_publication
from tests.support.vql_publication import NativeRuntime, returned_item
from tests.vql.test_domain_protocol import engine
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.query_session import QuerySession, query_session_scope


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [0, 2, 2000])
async def test_postgres_result_identity_survives_alias_and_batch_changes(count):
    from dataclasses import replace

    from tests.vql.test_native_plan import source
    from vestry.query_session import writing_scope
    from vestry.vql.catalog import Catalog

    service, _ = engine()

    async def read(_parameters):
        from sqlalchemy import false

        native = source([(i, "a", i + 1) for i in range(count)] or [(0, "a", 1)])
        return replace(
            native,
            statement=native.statement if count else native.statement.where(false()),
            capture=lambda rows: {
                "items": [{**row, "currency": "HKD"} for row in rows],
                "query_scope": {"ledger_id": "L1"},
            },
        )

    relation = replace(
        service.catalog.resolve("transaction"),
        execute=read,
        columns={"id": {"type": "integer"}, "amount": {"type": "quantity"}},
        keys=("id",),
        default_columns=("amount",),
    )
    service.catalog = Catalog([relation])
    runtime = NativeRuntime(service)
    with query_session_scope(QuerySession(), "ledger"):
        first = await runtime.query(
            {"queries": [{"name": "first", "domain": "transaction"}]}
        )
        aliased = await runtime.query(
            {"queries": [{"name": "renamed", "domain": "transaction"}]}
        )
        assert (
            inspect_publication(first)["items"]["first"]
            == inspect_publication(aliased)["items"]["renamed"]
        )
        assert len(runtime.proofs) == 1
        assert list(returned_item(aliased, "renamed")["columns"]) == ["id", "amount"]
        mixed = await runtime.query(
            {
                "queries": [{"name": "again", "domain": "transaction"}],
                "views": [
                    {
                        "name": "subset",
                        "source": "again",
                        "where": [{"field": "id", "op": "eq", "value": 0}],
                    }
                ],
                "outputs": ["again", "subset"],
            }
        )
        assert (
            inspect_publication(first)["items"]["first"]
            == inspect_publication(mixed)["items"]["again"]
        )
        assert len(inspect_publication(mixed)["items"]["subset"]["rows"]) == min(
            count, 1
        )
        assert (
            inspect_publication(mixed)["items"]["subset"]["ref"]
            != inspect_publication(first)["items"]["first"]["ref"]
        )
        assert list(returned_item(mixed, "again")["columns"]) == ["id", "amount"]
        with writing_scope():
            pass
        after_write = await runtime.query(
            {"queries": [{"name": "first", "domain": "transaction"}]}
        )
        assert (
            inspect_publication(after_write)["items"]["first"]["ref"]
            != inspect_publication(first)["items"]["first"]["ref"]
        )
    answer = AnswerAttributor.compile_results(
        references=(
            inspect_publication(first)["items"]["first"]["ref"],
            inspect_publication(mixed)["items"]["subset"]["ref"],
        ),
        evidence=runtime.run.freeze(),
    )
    assert verify_answer_snapshot(
        answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    ).status == ("passed" if count else "not_applicable")


@pytest.mark.asyncio
async def test_renamed_result_keeps_original_proof_without_publication():
    service, calls = engine(n=1)
    runtime = NativeRuntime(service)
    with query_session_scope(QuerySession(), "ledger"):
        first = await runtime.query(
            {"queries": [{"name": "first", "domain": "transaction"}]}
        )
        second = await runtime.query(
            {"queries": [{"name": "renamed", "domain": "transaction"}]}
        )
    assert len(calls) == 1
    assert len(runtime.proofs) == 1
    assert (
        inspect_publication(first)["items"]["first"]
        == inspect_publication(second)["items"]["renamed"]
    )
    assert len(returned_item(second, "renamed")["rows"]) == 1
    assert "rows" not in second.receipt["result"]["items"]["renamed"]


@pytest.mark.asyncio
async def test_mixed_publication_preserves_old_fields_and_captures_new_result():
    service, calls = engine(n=1)
    runtime = NativeRuntime(service)
    with query_session_scope(QuerySession(), "ledger"):
        first = await runtime.query(
            {"queries": [{"name": "first", "domain": "transaction"}]}
        )
        mixed = await runtime.query(
            {
                "queries": [{"name": "renamed", "domain": "transaction"}],
                "views": [
                    {
                        "name": "total",
                        "source": "renamed",
                        "aggregates": [
                            {"name": "amount", "op": "sum", "field": "amount"}
                        ],
                    }
                ],
                "outputs": ["renamed", "total"],
            }
        )
    assert len(calls) == 1
    assert len(runtime.proofs) == 2
    assert (
        inspect_publication(first)["items"]["first"]
        == inspect_publication(mixed)["items"]["renamed"]
    )
    assert len(returned_item(mixed, "renamed")["rows"]) == 1
    assert inspect_publication(mixed)["items"]["total"]["rows"]
    assert len(returned_item(mixed, "total")["rows"]) == 1
    assert "rows" not in mixed.receipt["result"]["items"]["total"]
    answer = AnswerAttributor.compile_results(
        references=tuple(
            table["ref"] for table in inspect_publication(mixed)["items"].values()
        ),
        evidence=runtime.run.freeze(),
    )
    assert (
        verify_answer_snapshot(
            answer,
            interaction_id="native-test",
            source_snapshots=tuple(runtime.proofs),
        ).status
        == "passed"
    )


@pytest.mark.asyncio
async def test_write_invalidation_publishes_new_source_and_keeps_prior_proof():
    from dataclasses import replace

    from vestry.query_session import writing_scope
    from vestry.vql.catalog import Catalog

    service, calls = engine(n=1)
    relation = service.catalog.resolve("transaction")
    amount = "1"

    async def read(arguments):
        data = await relation.execute(arguments)
        data["items"][0]["amount"] = amount
        return data

    service.catalog = Catalog([replace(relation, execute=read)])
    runtime = NativeRuntime(service)
    program = {"queries": [{"name": "records", "domain": "transaction"}]}
    with query_session_scope(QuerySession(), "ledger"):
        before = await runtime.query(program)
        with writing_scope():
            amount = "9"
        after = await runtime.query(program)
    assert len(calls) == len(runtime.proofs) == 2
    old = inspect_publication(before)["items"]["records"]["rows"][0]["amount"]
    new = inspect_publication(after)["items"]["records"]["rows"][0]["amount"]
    assert old["value"] == "1" and new["value"] == "9"
    assert old["ref"] != new["ref"]
    resolver = EvidenceAuthoringResolver.from_snapshot(runtime.run.freeze())
    for cell in (old, new):
        assert (
            str(resolver.evidence_for_reference(cell["ref"]).quantity.decimal_value)
            == cell["value"]
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, 2000])
async def test_native_result_is_bound_before_code_and_reuses_one_proof(count):
    service, calls = engine(n=count)
    runtime = NativeRuntime(service)
    program = {"queries": [{"name": "records", "domain": "transaction"}]}
    with query_session_scope(QuerySession(), "ledger"):
        first = await runtime.query(program)
        second = await runtime.query(program)
    assert len(calls) == 1
    assert len(runtime.proofs) == 1
    assert first is second
    table = inspect_publication(first)["items"]["records"]
    assert table["row_count"] == count
    assert table["ref"].startswith("v")
    assert not table["ref"].startswith("vql:")
    resolver = EvidenceAuthoringResolver.from_snapshot(runtime.run.freeze())
    for index, row in enumerate(table["rows"]):
        assert row["amount"]["value"] == str(index + 1)
        for cell in row.values():
            assert resolver.evidence_for_reference(cell["ref"]) is not None
    assert len(returned_item(second, "records")["rows"]) == count
    assert "bundle" not in first.receipt
    assert "sources" not in first.receipt
    receipt = returned_item(first, "records")
    assert receipt["columns"] == table["columns"]
    assert "rows" not in first.receipt["result"]["items"]["records"]
    native = AnswerAttributor.compile_results(
        references=(table["ref"],), evidence=runtime.run.freeze()
    )
    assert len(native.document.blocks[0].rows) == count
    replay = verify_answer_snapshot(
        native, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
    )
    assert replay.status == "passed", [
        (item.evidence_id, item.reason_codes)
        for item in replay.evidence
        if item.status != "passed"
    ]
    prose = AnswerAttributor.compile(
        raw_markdown=f"[value:{table['rows'][-1]['amount']['ref']}]",
        evidence=runtime.run.freeze(),
    )
    assert prose.attribution.evidence[0].quantity.decimal_value == count


@pytest.mark.asyncio
async def test_native_publication_reaches_event_frontier_without_outer_evidence_copy():
    from tests.test_assistant_publication_lifecycle import _collector

    context, collector = _collector()
    service, _ = engine(n=4)
    runtime = NativeRuntime(
        service,
        run=collector._attribution_run,
        proof_tasks=collector._source_snapshot_tasks,
    )
    with query_session_scope(QuerySession(), "ledger"):
        for name in ("first", "second"):
            await runtime.query(
                {
                    "queries": [{"name": name, "domain": "transaction"}],
                    "views": [
                        {
                            "name": name + "_sum",
                            "source": name,
                            "aggregates": [
                                {"name": "total", "op": "sum", "field": "amount"}
                            ],
                        }
                    ],
                }
            )
    collector._publish_tool_evidence_frontier()
    frontiers = [
        event
        for event in context.emitter.events
        if event.event == "evidence_frontier_updated"
    ]
    assert len(frontiers) == 2
    assert all(event.proof_status == "available" for event in frontiers)
    assert {e.evidence_id for event in frontiers for e in event.evidence_records.evidence} == {
        e.evidence_id for e in runtime.run.freeze().evidence
    }
    assert {event.cause_call_id for event in frontiers} == {
        proof.call_id for proof in runtime.proofs
    }
    before = len(context.emitter.events)
    collector._publish_tool_evidence_frontier()
    assert len(context.emitter.events) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [2, 20, 2000])
async def test_native_unicode_aliases_reach_sql_and_preserve_proof(count):
    from dataclasses import replace

    from tests.vql.test_native_plan import source
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.vql.catalog import Catalog
    from vestry.vql.coordinates import field_reference

    service, _ = engine()

    async def read(_):
        native = source([(i, "a", i + 1) for i in range(count)])
        return replace(
            native,
            capture=lambda rows: {
                "items": [{**row, "currency": "HKD"} for row in rows],
                "query_scope": {"ledger_id": "L1"},
            },
        )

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
    runtime = NativeRuntime(service)
    result = await runtime.query(
        {
            "queries": [{"name": "旅行_tx", "domain": "transaction"}],
            "views": [
                {
                    "name": "费用",
                    "source": "旅行_tx",
                    "aggregates": [
                        {"name": "金额", "op": "sum", "field": "amount"},
                    ],
                }
            ],
            "metrics": [{"name": "合计", "expression": "费用.金额"}],
            "outputs": ["旅行_tx", "合计"],
        }
    )
    items = inspect_publication(result)["items"]
    assert len(items["旅行_tx"]["rows"]) == count
    assert items["合计"]["rows"][0]["value"]["value"] == str(count * (count + 1) // 2)
    references = ModelEvidenceReferenceIndex.from_snapshot(runtime.run.freeze())
    for table in items.values():
        for index, row in enumerate(table["rows"]):
            for field, cell in row.items():
                assert references.evidence_for_reference(
                    cell["ref"]
                ) == references.evidence_for_reference(
                    field_reference(table["result_id"], index, field)
                )
    answer = AnswerAttributor.compile_results(
        references=tuple(table["ref"] for table in items.values()),
        evidence=runtime.run.freeze(),
    )
    assert (
        verify_answer_snapshot(
            answer, interaction_id="native-test", source_snapshots=tuple(runtime.proofs)
        ).status
        == "passed"
    )
