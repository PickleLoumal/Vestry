"""Fixtures for native relation execution and producer-owned evidence."""

from tests.support.vql_database import relational_session
from tests.support.vql_projection import evidence_projection
from tests.support.vql_results import result_contract
from vestry.application.services.vql import build_catalog
from vestry.attribution.contracts import EvidenceDraft
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.attribution.run import AttributionRun
from vestry.orchestrator.tool_contract import ToolEvidenceSpec
from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
from vestry.vql.engine import DomainQueryEngine
from vestry.vql.results import result_observations


def attach_relation_evidence(domain, payload, *, view="default"):
    relation = build_catalog(None).resolve(domain, view)
    return materialize_tool_evidence(
        f"{domain}.{view}", payload, ToolEvidenceSpec(extractors=relation.extractors)
    ).payload


async def execute_vql(program, *, market_data_provider, run_id="native-query"):
    bundle = await DomainQueryEngine(
        build_catalog(market_data_provider), session_scope=relational_session
    ).execute(program)
    materialized = materialize_tool_evidence(
        "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
    )
    attached = materialized.payload
    run = AttributionRun.open(run_id=run_id, session_id="native-query-test")
    run.ingest_tool_result(
        call_id="query",
        tool_name="vql",
        drafts=materialized.drafts,
    )
    snapshot = run.freeze()
    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    projected = evidence_projection(
        {
            **attached,
            "evidence": [
                {
                    "model_ref": refs.reference_for_evidence_id(e.evidence_id),
                    "locator": e.locator,
                    "item": e.model_dump(mode="json"),
                }
                for e in snapshot.evidence
            ],
        }
    )
    return bundle, snapshot, projected


def evidence_cells(snapshot):
    from vestry.attribution.references import model_evidence_cell

    refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    return {
        item.locator: model_evidence_cell(
            refs.reference_for_evidence_id(item.evidence_id),
            item.model_dump(mode="json"),
        )
        for item in snapshot.evidence
    }


async def execute_vql_runtime(program, *, run):
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers

    definition = result_contract(
        DomainQueryEngine(build_catalog(None), session_scope=relational_session)
    )
    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={definition.name: definition.handler},
        tool_defs=(definition,),
        attribution_run=run,
    )
    outcome = await handlers[definition.name](program, call_id="query")
    assert outcome.kind.value == "succeeded", outcome.public_payload()
    return outcome.public_payload()


def materialize_relation(domain, payload, *, view="default", run_id="domain-evidence"):
    attached = attach_relation_evidence(domain, payload, view=view)
    run = AttributionRun.open(run_id=run_id, session_id=run_id)
    run.ingest_tool_result(
        call_id="query",
        tool_name=f"{domain}.{view}",
        drafts=tuple(
            EvidenceDraft.model_validate(d, strict=False) for d in attached["evidence"]
        ),
    )
    return run.freeze()
