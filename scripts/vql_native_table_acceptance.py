"""Read the isolated 2,000-row batch and compile its table without a model."""

import asyncio
import json
import time

from vql_acceptance import OUT, configure
from vql_answer_acceptance import check_native_tables

from vestry.ledger.db import session_scope as relational_session
from vestry.vql.observation_storage import observation_records


async def main():
    configure("setup-batch.json")
    from vestry.application.services.vql import build_catalog
    from vestry.attribution.compiler import AnswerAttributor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
    from vestry.vql.engine import DomainQueryEngine
    from vestry.vql.results import result_observations

    batch = json.loads((OUT / "batch-check.json").read_text())["batch"]
    with ledger_owner_scope("d3f2cf12-6237-45d7-8224-03781e59cb80"):
        engine = DomainQueryEngine(
            build_catalog(None), session_scope=relational_session
        )
        started = time.perf_counter()
        bundle = await engine.execute(
            {
                "queries": [
                    {
                        "name": "batch",
                        "domain": "transaction",
                        "parameters": {
                            "as_of": "2026-10-14",
                        },
                    }
                ],
                "views": [
                    {
                        "name": "table",
                        "source": "batch",
                        "where": [
                            {"field": "description", "op": "contains", "value": batch}
                        ],
                        "columns": [
                            "description",
                            "transaction_date",
                            "amount",
                            "category",
                        ],
                    }
                ],
            }
        )
        read_ms = (time.perf_counter() - started) * 1000
        materialized = materialize_tool_evidence(
            "vql", bundle, ToolEvidenceSpec(extractors=(result_observations,))
        )
        attached_at = time.perf_counter()
        run = AttributionRun.open(
            run_id="native-table-acceptance", session_id="vql-batch"
        )
        run.ingest_tool_result(
            call_id="query",
            tool_name="vql",
            drafts=materialized.drafts,
        )
        ingested_at = time.perf_counter()
        snapshot = run.freeze()
        frozen_at = time.perf_counter()
        root = next(
            e for e in snapshot.evidence if e.locator == "items.table.row_count"
        )
        reference = ModelEvidenceReferenceIndex.from_snapshot(
            snapshot
        ).reference_for_evidence_id(root.evidence_id)
        compile_start = time.perf_counter()
        answer = AnswerAttributor.compile_results(
            references=(reference,), evidence=snapshot
        )
        table = answer.document.blocks[0]
        bound = {
            b.evidence_id for edge in answer.attribution.edges for b in edge.bindings
        }
        assert len(table.rows) == 2000
        assert len(bound) == 8000
        compile_ms = (time.perf_counter() - compile_start) * 1000
        total_ms = (time.perf_counter() - started) * 1000
        audit_start = time.perf_counter()
        binding_check = check_native_tables(
            answer.document.model_dump(mode="json"),
            answer.attribution.model_dump(mode="json"),
        )
        assert binding_check["bound_fields"] == 8000
        capture_start = time.perf_counter()
        proof = ToolResultSnapshot.from_content(
            interaction_id="native-table-acceptance",
            user_id="d3f2cf12-6237-45d7-8224-03781e59cb80",
            session_id="vql-batch",
            run_id="native-table-acceptance",
            call_id="query",
            arguments=bundle["plan"],
            content=materialized.source,
        )
        verification_start = time.perf_counter()
        verified = verify_answer_snapshot(
            answer,
            interaction_id="native-table-acceptance",
            source_snapshots=(proof,),
        )
        report = {
            "batch": batch,
            "rows": len(table.rows),
            "bound_fields": len(bound),
            "model_calls": 0,
            "markdown_calls": 0,
            "read_ms": read_ms,
            "attach_ms": (attached_at - started) * 1000 - read_ms,
            "ingest_ms": (ingested_at - attached_at) * 1000,
            "freeze_ms": (frozen_at - ingested_at) * 1000,
            "source_observations": len(observation_records(bundle)),
            "materialized_evidence": len(snapshot.evidence),
            "compile_ms": compile_ms,
            "total_ms": total_ms,
            "binding_audit_ms": (capture_start - audit_start) * 1000,
            "proof_capture_ms": (verification_start - capture_start) * 1000,
            "source_verification_ms": (time.perf_counter() - verification_start) * 1000,
            "binding_check": binding_check,
            "source_verification": {
                "status": verified.status,
                "evidence_count": len(verified.evidence),
            },
        }
        (OUT / "native-table-check.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)
        assert verified.status == "passed"
        assert len(verified.evidence) == 8000


if __name__ == "__main__":
    asyncio.run(main())
