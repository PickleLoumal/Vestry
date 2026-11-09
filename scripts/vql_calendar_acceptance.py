"""Calendar aggregation and evidence replay across isolated financial relations."""

import asyncio
import json
from time import perf_counter

from vql_acceptance import configure


async def main():
    configure()
    from vestry.application.services.vql import build_domain_engine
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
    from vestry.vql.activity import project_result_activity
    from vestry.vql.observation_storage import observation_records
    from vestry.vql.results import result_observations

    domains = ("transaction", "subscription", "installment")
    program = {
        "queries": [
            {
                "name": domain,
                "domain": domain,
                "view": "default" if domain == "transaction" else "charges",
                "parameters": {"as_of": "2026-10-15", "start_date": "2026-07-01"},
            }
            for domain in domains
        ],
        "views": [
            {
                "name": domain + "_monthly",
                "source": domain,
                "derive": [
                    {
                        "op": "date_bucket",
                        "name": "month",
                        "field": "transaction_date",
                        "unit": "month",
                    }
                ],
                "group_by": ["month", "currency"],
                "aggregates": [
                    {"name": "total", "op": "sum", "field": "amount"},
                    {"name": "records", "op": "count"},
                ],
            }
            for domain in domains
        ],
        "outputs": [domain + "_monthly" for domain in domains],
    }
    owner = "d3f2cf12-6237-45d7-8224-03781e59cb80"
    started = perf_counter()
    with ledger_owner_scope(owner):
        bundle = await build_domain_engine(None).execute(program)
        queried = perf_counter()
        captured = materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        )
        run = AttributionRun.open(
            run_id="calendar-relations", session_id="native-calendar"
        )
        run.ingest_tool_result(call_id="query", tool_name="vql", drafts=captured.drafts)
        snapshot = run.freeze()
        refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        projected = project_result_activity(
            {
                **captured.payload,
                "evidence": [
                    {
                        "model_ref": refs.reference_for_evidence_id(item.evidence_id),
                        "item": item.model_dump(mode="json"),
                    }
                    for item in snapshot.evidence
                ],
            }
        )
        answer = AnswerAttributor.compile_results(
            references=tuple(item["ref"] for item in projected["items"].values()),
            evidence=snapshot,
        )
        compiled = perf_counter()
        proof = ToolResultSnapshot.from_content(
            interaction_id=run.run_id,
            user_id=owner,
            session_id=run.session_id,
            run_id=run.run_id,
            call_id="query",
            arguments=program,
            content=captured.source,
        )
        verification = verify_answer_snapshot(
            answer, interaction_id=run.run_id, source_snapshots=(proof,)
        )
        report = {
            "reads": bundle["reads"],
            "source_rows": {
                domain: bundle["items"][domain]["row_count"] for domain in domains
            },
            "output_rows": {
                name: bundle["items"][name]["row_count"] for name in bundle["outputs"]
            },
            "source_observations": len(observation_records(bundle)),
            "materialized_evidence": len(snapshot.evidence),
            "calendar_formulas": sum(
                formula.kind == "date_bucket" for formula in snapshot.formulas
            ),
            "native_tables": len(answer.document.blocks),
            "verified_fields": len(verification.evidence),
            "source_verification": verification.status,
            "query_ms": (queried - started) * 1000,
            "through_compile_ms": (compiled - started) * 1000,
            "source_audit_ms": (perf_counter() - compiled) * 1000,
            "activity_manifest_bytes": len(
                json.dumps(projected, ensure_ascii=False).encode()
            ),
        }
        assert verification.status == "passed", verification.model_dump_json()
        assert report["native_tables"] == 3
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
