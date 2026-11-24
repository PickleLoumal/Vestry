"""A reused relation keeps the original facts, formulas and source proofs."""

from types import SimpleNamespace

import pytest

from tests.vql.test_domain_protocol import engine, materialize, restored_rows
from vestry.attribution.authoring import EvidenceAuthoringResolver
from vestry.attribution.compiler import AnswerAttributor
from vestry.attribution.contracts import AttributionRunSnapshot, EvidenceReference
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import ToolResultSnapshot
from vestry.orchestrator.vql_runtime import prepare_vql
from vestry.vql.results import result_observations


def proof(bundle, call_id):
    return ToolResultSnapshot.capture(
        interaction_id="vql-test",
        user_id="user",
        session_id="vql-session",
        run_id="vql-test",
        call_id=call_id,
        tool_name="vql",
        arguments={},
        payload=bundle,
    )


async def reuse(service, snapshot, proofs, program):
    async def resolve(refs):
        return tuple(proofs[ref.call_id] for ref in refs)

    prepared = await prepare_vql(
        program,
        SimpleNamespace(
            evidence_resolver=EvidenceAuthoringResolver.from_snapshot(snapshot),
            attribution_run=AttributionRun.from_snapshot(snapshot),
            resolve_source_snapshots=resolve,
        ),
        engine=service,
    )
    return await service.execute_prepared(prepared.handler_arguments["query"])


@pytest.mark.asyncio
async def test_2000_rows_reuse_original_evidence_across_ten_persisted_calls():
    service, calls = engine(n=2000)
    bundle = await service.execute(
        {
            "queries": [{"name": "rows", "domain": "transaction"}],
            "outputs": ["rows"],
        }
    )
    snapshot, model = materialize(bundle)
    initial = snapshot
    original_refs = [row["amount"]["ref"] for row in restored_rows(model, "rows")]
    proofs = {"query": proof(bundle, "query")}
    for i in range(10):
        bundle = await reuse(
            service,
            snapshot,
            proofs,
            {
                "reuse": [
                    {"name": "rows", "result_id": model["items"]["rows"]["result_id"]}
                ],
                "outputs": ["rows"],
            },
        )
        observations = result_observations(bundle)
        assert sum(isinstance(o, EvidenceReference) for o in observations) == 10000
        assert len(observations) == 10002  # Fields, result identity and row count.
        call_id = f"reuse-{i}"
        proofs[call_id] = proof(bundle, call_id)
        snapshot, model = materialize(
            bundle,
            call_id=call_id,
            run=AttributionRun.from_snapshot(snapshot),
        )
        snapshot = AttributionRunSnapshot.model_validate_json(
            snapshot.model_dump_json()
        )
        assert len(snapshot.evidence) == len(initial.evidence)
        assert snapshot.evidence[: len(initial.evidence)] == initial.evidence
        assert [
            row["amount"]["ref"] for row in restored_rows(model, "rows")
        ] == original_refs
        assert len(snapshot.formulas) == 0
    assert len(calls) == 1
    answer = AnswerAttributor.compile_results(
        references=(model["items"]["rows"]["ref"],),
        evidence=snapshot,
    )
    assert len(answer.document.blocks[0].rows) == 2000
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=tuple(proofs.values())
    )
    assert checked.status == "passed", [
        e.model_dump(mode="json") for e in checked.evidence if e.status != "passed"
    ]


@pytest.mark.asyncio
async def test_repeated_program_references_owned_evidence_before_reconstruction():
    from unittest.mock import patch

    from tests.support.vql_projection import runtime_result
    from vestry.attribution.tool_evidence import EvidenceObservation
    from vestry.query_session import QuerySession, query_session_scope
    from vestry.vql.results import bind_captured_evidence

    service, calls = engine(n=2000)
    program = {"queries": [{"name": "rows", "domain": "transaction"}]}
    run = AttributionRun.open(run_id="vql-test", session_id="vql-session")
    with query_session_scope(QuerySession(), "ledger"):
        first = await service.execute(program)
        original, _ = materialize(first, run=run)
        repeated = bind_captured_evidence(
            await service.execute(program), run.evidence_id_for_source
        )
        with patch.object(
            EvidenceObservation,
            "model_validate",
            wraps=EvidenceObservation.model_validate,
        ) as reconstruct:
            observations = result_observations(repeated)
        assert reconstruct.call_count == 0
        assert len(observations) == 10002
        assert all(isinstance(o, EvidenceReference) for o in observations)
        snapshot, _ = materialize(repeated, call_id="repeat", run=run)
    assert len(calls) == 1
    assert snapshot.evidence == original.evidence
    assert runtime_result(repeated, run=run) == runtime_result(first, run=run)
    assert repeated["sources"] is first["sources"]
    assert not first.get("evidence_bindings")
    answer = AnswerAttributor.compile_results(
        references=(runtime_result(repeated, run=run)["items"]["rows"]["ref"],),
        evidence=snapshot,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof(first, "query"),)
    )
    assert len(answer.document.blocks[0].rows) == 2000
    assert checked.status == "passed"


@pytest.mark.asyncio
async def test_new_calculation_uses_original_inputs_and_import_keeps_table_closure():
    service, calls = engine()
    bundle = await service.execute(
        {"queries": [{"name": "rows", "domain": "transaction"}]}
    )
    original, model = materialize(bundle)
    proofs = {"query": proof(bundle, "query")}
    calculated = await reuse(
        service,
        original,
        proofs,
        {
            "reuse": [
                {"name": "rows", "result_id": model["items"]["rows"]["result_id"]}
            ],
            "views": [
                {
                    "name": "total",
                    "source": "rows",
                    "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
                }
            ],
            "outputs": ["rows", "total"],
        },
    )
    snapshot, model = materialize(
        calculated, call_id="sum", run=AttributionRun.from_snapshot(original)
    )
    proofs["sum"] = proof(calculated, "sum")
    formula = snapshot.formulas[0]
    amounts = {
        item.evidence_id
        for item in original.evidence
        if item.locator.endswith(".amount")
    }
    assert set(formula.input_evidence_ids) == amounts
    # Import only the two table roots. Their source fields and formula operands
    # are dependencies, including references owned by an earlier invocation.
    resolver = EvidenceAuthoringResolver.from_snapshot(snapshot)
    ids = tuple(
        resolver.evidence_for_reference(model["items"][name]["ref"]).evidence_id
        for name in ("rows", "total")
    )
    imported = AttributionRun.open(run_id="next", session_id="vql-session")
    imported.import_snapshot(snapshot, evidence_ids=ids)
    restored = AttributionRunSnapshot.model_validate_json(
        imported.freeze().model_dump_json()
    )
    answer = AnswerAttributor.compile_results(
        references=tuple(model["items"][name]["ref"] for name in ("rows", "total")),
        evidence=restored,
    )
    assert [len(block.rows) for block in answer.document.blocks] == [4, 1]
    checked = verify_answer_snapshot(
        answer, interaction_id="next", source_snapshots=tuple(proofs.values())
    )
    assert checked.status == "passed", [
        e.model_dump(mode="json") for e in checked.evidence if e.status != "passed"
    ]
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_incremental_source_import_reuses_existing_source_and_calculation_nodes():
    from vestry.vql.results import reuse_results, seal_result

    service, _ = engine()
    bundle = await service.execute(
        {
            "queries": [{"name": "rows", "domain": "transaction"}],
            "views": [
                {
                    "name": "total",
                    "source": "rows",
                    "aggregates": [{"name": "amount", "op": "sum", "field": "amount"}],
                }
            ],
            "outputs": ["rows", "total"],
        }
    )
    output = {
        "protocol": "vql/1",
        "sources": [],
        "items": {},
        "outputs": ["a", "b", "c"],
    }
    observations = {}
    reuse_results(output, observations, {"a": (bundle, "rows")})
    reuse_results(output, observations, {"b": (bundle, "total")})
    reuse_results(output, observations, {"c": (bundle, "total")})
    assert len(output["sources"]) == 2
    assert len({s["capture_id"] for s in output["sources"]}) == 2
    assert output["items"]["b"]["rows"] == output["items"]["c"]["rows"]
    imported = seal_result(output, observations)
    snapshot, projection = materialize(imported)
    answer = AnswerAttributor.compile_results(
        references=tuple(projection["items"][name]["ref"] for name in ("a", "b", "c")),
        evidence=snapshot,
    )
    checked = verify_answer_snapshot(
        answer, interaction_id="vql-test", source_snapshots=(proof(imported, "query"),)
    )
    assert checked.status == "passed", checked


@pytest.mark.asyncio
async def test_published_account_column_survives_a_catalog_rename():
    from tests.support.vql_database import relational_session
    from vestry.application.services.vql import build_catalog
    from vestry.vql.engine import DomainQueryEngine

    previous, calls = engine(n=1)
    bundle = await previous.execute(
        {
            "queries": [{"name": "tx", "domain": "transaction"}],
            "views": [
                {"name": "rows", "source": "tx", "columns": ["account_id", "amount"]}
            ],
            "outputs": ["rows"],
        }
    )
    snapshot, model = materialize(bundle)
    current = DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    assert "account_id" not in current.catalog.resolve("transaction").columns
    reused = await reuse(
        current,
        snapshot,
        {"query": proof(bundle, "query")},
        {
            "reuse": [
                {"name": "saved", "result_id": model["items"]["rows"]["result_id"]}
            ],
            "views": [
                {
                    "name": "original",
                    "source": "saved",
                    "columns": ["account_id", "amount"],
                }
            ],
            "outputs": ["original"],
        },
    )
    assert reused["reads"]["executed"] == 0
    restored, published = materialize(
        reused, call_id="reuse", run=AttributionRun.from_snapshot(snapshot)
    )
    (row,) = restored_rows(published, "original")
    (original,) = restored_rows(model, "rows")
    assert row["account_id"]["value"] == original["account_id"]["value"] == "a1"
    assert row["amount"]["value"] == original["amount"]["value"]
    answer = AnswerAttributor.compile_results(
        references=(published["items"]["original"]["ref"],), evidence=restored
    )
    checked = verify_answer_snapshot(
        answer,
        interaction_id="vql-test",
        source_snapshots=(proof(bundle, "query"), proof(reused, "reuse")),
    )
    assert checked.status == "passed", checked
    assert len(calls) == 1
