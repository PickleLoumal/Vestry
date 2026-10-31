"""Native subscription relations over the existing isolated ledger; no model/UI."""

import asyncio
import json

from vql_acceptance import OUT, configure


async def main():
    configure()
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.vql.results import result_observations
    from vestry.application.services.vql import build_domain_engine
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence

    names = ("default", "schedule", "pauses", "bindings")
    program = {
        "queries": [
            {
                "name": name,
                "domain": "subscription",
                "view": name,
                "parameters": {"as_of": "2026-10-15", "active_only": False},
            }
            for name in names
        ],
        "outputs": list(names),
    }
    with ledger_owner_scope("d3f2cf12-6237-45d7-8224-03781e59cb80"):
        bundle = await build_domain_engine(None).execute(program)
        assert len(bundle["sources"]) == 1
        materialized = materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        )
        run = AttributionRun.open(
            run_id="subscription-relations", session_id="native-check"
        )
        run.ingest_tool_result(
            call_id="query", tool_name="vql", drafts=materialized.drafts
        )
        snapshot = run.freeze()
        refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        references = tuple(
            refs.reference_for_evidence_id(item.evidence_id)
            for item in snapshot.evidence
            if item.locator in {f"items.{name}.row_count" for name in names}
        )
        answer = AnswerAttributor.compile_results(
            references=references, evidence=snapshot
        )
        proof = ToolResultSnapshot.from_content(
            interaction_id=run.run_id,
            user_id="d3f2cf12-6237-45d7-8224-03781e59cb80",
            session_id=run.session_id,
            run_id=run.run_id,
            call_id="query",
            arguments=program,
            content=materialized.source,
        )
        verification = verify_answer_snapshot(
            answer, interaction_id=run.run_id, source_snapshots=(proof,)
        )
        report = {
            "rows": {name: bundle["items"][name]["row_count"] for name in names},
            "source_reads": len(bundle["sources"]),
            "native_tables": len(answer.document.blocks),
            "source_verification": verification.status,
            "verified_fields": len(verification.evidence),
        }
        assert verification.status == "passed", verification.model_dump_json()
        assert report["native_tables"] == 4
        destination = OUT / "owned-result-native-subscriptions"
        destination.mkdir(exist_ok=True)
        (destination / "native-subscription-relations.json").write_text(
            json.dumps(report, indent=2)
        )
        print(json.dumps(report))


if __name__ == "__main__":
    asyncio.run(main())
