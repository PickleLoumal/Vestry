"""Exercise the real writer and evidence compiler on the isolated acceptance DB."""

import asyncio
import json
import time
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import replace
from uuid import uuid4

from vql_acceptance import OUT, configure


async def main():
    configure("setup-batch.json")
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.vql.results import result_observations
    from sqlalchemy import text

    from vestry.application.services.vql_commands import build_command_executor
    from vestry.attribution.anchors import result_anchor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.ledger.db import session_scope
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
    from tests.support.vql_projection import evidence_projection
    from vestry.runtime.loop.execution import _compile_answer_for_delivery

    batch = "VQL acceptance " + uuid4().hex[:8]
    rows = [
        {
            "type": "expense",
            "source_account_id": "b86ccb5d-33a7-465f-b083-1ef53f016ab0",
            "category_id": "544e0a41-8fe6-4e81-806d-0d1cd3f5dab3",
            "date": "2026-10-14",
            "description": f"{batch} {i:04d}",
            "amount": "1.00",
            "currency": "HKD",
        }
        for i in range(2000)
    ]
    with ledger_owner_scope("d3f2cf12-6237-45d7-8224-03781e59cb80"):
        started = time.perf_counter()
        executor = build_command_executor(None)
        command = executor.commands["transaction", "insert"]
        committed_at = None

        @asynccontextmanager
        async def measured_write(args):
            nonlocal committed_at
            async with command.execute(args) as result:
                yield result
            committed_at = time.perf_counter()

        executor.commands["transaction", "insert"] = replace(
            command, execute=measured_write
        )
        arguments = {
            "commands": [
                {
                    "domain": "transaction",
                    "action": "insert",
                    "parameters": {
                        "ledger_id": "49af0644-7b51-4e25-bb28-755d6d9c93c6",
                        "rows": rows,
                    },
                }
            ]
        }
        result = await executor.execute(arguments)
        commit_ms = (committed_at - started) * 1000
        execution_ms = (time.perf_counter() - started) * 1000
        committed = result["sources"][0]["data"]["items"]
        print("committed", len(committed), commit_ms, flush=True)
        # Independent read belongs only to acceptance, never to the live write path.
        async with session_scope() as session:
            actual = (
                await session.execute(
                    text(
                        "select id, journal_entry_id, category_snapshot "
                        "from current_transactions "
                        "where description like :pattern"
                    ),
                    {"pattern": batch + "%"},
                )
            ).all()
        assert len(actual) == 2000
        assert {str(r.id) for r in actual} == {r["transaction_id"] for r in committed}
        assert all(r.category_snapshot for r in actual)
        evidence_start = time.perf_counter()
        materialized = materialize_tool_evidence(
            "vql_write", result, ToolEvidenceSpec(extractors=(result_observations,))
        )
        payload = materialized.payload
        attached_at = time.perf_counter()
        run = AttributionRun.open(run_id=batch, session_id="vql-batch-acceptance")
        run.ingest_tool_result(
            call_id="batch",
            tool_name="vql_write",
            drafts=materialized.drafts,
        )
        ingested_at = time.perf_counter()
        snapshot = run.freeze()
        frozen_at = time.perf_counter()
        refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
        payload["evidence"] = [
            {
                "model_ref": refs.reference_for_evidence_id(e.evidence_id),
                "item": e.model_dump(mode="json"),
            }
            for e in snapshot.evidence
        ]
        model = evidence_projection(payload)
        projected_at = time.perf_counter()
        token = result_anchor(model["items"]["written"]["ref"])
        answer, _ = _compile_answer_for_delivery(
            draft=token, snapshot=snapshot, visibility="user"
        )
        assert len(answer.document.blocks[0].rows) == 2000
        bound = {
            b.evidence_id for edge in answer.attribution.edges for b in edge.bindings
        }
        assert len(bound) == 8000
        evidence_and_compile_ms = (time.perf_counter() - evidence_start) * 1000

        # Replay source proofs independently of the live attachment and compiler.
        audit_start = time.perf_counter()
        proof = ToolResultSnapshot.from_content(
            interaction_id=batch,
            user_id="d3f2cf12-6237-45d7-8224-03781e59cb80",
            session_id="vql-batch-acceptance",
            run_id=batch,
            call_id="batch",
            arguments=arguments,
            content=materialized.source,
        )
        verification = verify_answer_snapshot(
            answer, interaction_id=batch, source_snapshots=(proof,)
        )
        audit = {
            "status": verification.status,
            "evidence_statuses": dict(Counter(e.status for e in verification.evidence)),
            "reason_codes": dict(
                Counter(c for e in verification.evidence for c in e.reason_codes)
            ),
            "elapsed_ms": (time.perf_counter() - audit_start) * 1000,
        }
        (OUT / "batch-source-audit.json").write_text(json.dumps(audit, indent=2))
        assert verification.status == "passed", audit

        # Exercise the real writer and database rollback, not a mocked transaction.
        failed_description = batch + " rollback"

        def broken_evidence(_data):
            raise ValueError("acceptance: evidence construction failed")

        executor.commands["transaction", "insert"] = replace(
            command, extractors=(broken_evidence,)
        )
        try:
            await executor.execute(
                {
                    "commands": [
                        {
                            "domain": "transaction",
                            "action": "insert",
                            "parameters": {
                                "ledger_id": "49af0644-7b51-4e25-bb28-755d6d9c93c6",
                                "rows": [
                                    {**rows[0], "description": failed_description}
                                ],
                            },
                        }
                    ]
                }
            )
        except ValueError as exc:
            assert str(exc) == "acceptance: evidence construction failed"
        else:
            raise AssertionError("failed evidence returned a successful receipt")
        async with session_scope() as session:
            rolled_back = await session.scalar(
                text(
                    "select count(*) from current_transactions "
                    "where description = :description"
                ),
                {"description": failed_description},
            )
        assert rolled_back == 0
        report = {
            "batch": batch,
            "rows": len(committed),
            "commit_ms": commit_ms,
            "write_and_result_ms": execution_ms,
            "evidence_and_compile_ms": evidence_and_compile_ms,
            "phases_ms": {
                "attach": (attached_at - evidence_start) * 1000,
                "ingest": (ingested_at - attached_at) * 1000,
                "freeze": (frozen_at - ingested_at) * 1000,
                "project": (projected_at - frozen_at) * 1000,
                "compile": evidence_and_compile_ms
                - (projected_at - evidence_start) * 1000,
            },
            "source_audit": audit,
            "bound_fields": len(bound),
            "model_bytes": len(json.dumps(model)),
            "model_answer_chars": len(token),
            "category_history_preserved": True,
            "independent_read_matches": True,
            "evidence_failure_rolls_back": True,
        }
        (OUT / "batch-check.json").write_text(json.dumps(report, indent=2))
        print(json.dumps(report), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
