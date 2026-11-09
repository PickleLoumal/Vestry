"""Audit every coding-return field against the actual persisted run graph.

This is an offline research oracle, not a product validation or model pass.
It uses the production runtime serializer, never a test-only model projection.
"""

import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

import asyncpg
from vql_acceptance_storage import database_options

from vestry.attribution.anchors import value_anchor
from vestry.attribution.posthoc_verification import verify_answer_snapshot
from vestry.attribution.references import ModelEvidenceReferenceIndex
from vestry.infrastructure.runtime_store.attribution_records import load_snapshot
from vestry.infrastructure.runtime_store.store import RuntimeStore
from vestry.runtime.loop.execution import _compile_answer_for_delivery
from vestry.vql.coordinates import field_reference
from vestry.vql.observation_storage import observation_records
from vestry.vql.results import runtime_datasets


async def main(path):
    report = json.loads(path.read_text())
    run = next(
        e["params"]["turn"]["id"]
        for e in report["events"]
        if e.get("method") == "turn/started"
    )
    actor = "d3f2cf12-6237-45d7-8224-03781e59cb80"
    connection = await asyncpg.connect(
        database=report["databases"][1], **database_options()
    )
    try:
        raw = await connection.fetchval(
            "SELECT event FROM chat_run_events WHERE run_id::text=$1 "
            "AND item_kind='attribution_frontier' ORDER BY global_seq DESC LIMIT 1",
            run,
        )
        snapshot = await load_snapshot(
            connection, json.loads(raw)["snapshot"], user_id=actor
        )
        rows = await connection.fetch(
            "SELECT payload FROM rag_tool_result_snapshots "
            "WHERE user_id::text=$1 AND run_id::text=$2 AND session_id=$3",
            actor,
            run,
            report["session_id"],
        )
        proofs = await RuntimeStore._hydrate_tool_result_rows(
            connection, rows, actor, report["session_id"]
        )
    finally:
        await connection.close()

    references = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
    coordinates = set()
    missing = []
    occurrences = 0
    result_occurrences = 0
    missing_results = []
    calls = []
    definitions = 0
    missing_definitions = []
    for proof in sorted(proofs, key=lambda p: p.captured_at):
        bundles = proof.canonical_payload.get("ledger_results", ())
        count = 0
        for native in bundles:
            bundle = native["bundle"]
            observations = {o["locator"]: o for o in observation_records(bundle)}
            for name, dataset in runtime_datasets(bundle).items():
                result_occurrences += 1
                if references.evidence_for_reference(dataset["ref"]) is None:
                    missing_results.append(
                        {"call": proof.call_id, "dataset": name, "ref": dataset["ref"]}
                    )
                for row_number, row in enumerate(dataset["rows"]):
                    for field, cell in row.items():
                        ref = field_reference(dataset["result_id"], row_number, field)
                        assert cell["ref"] == ref
                        coordinates.add(ref)
                        occurrences += 1
                        count += 1
                        if references.evidence_for_reference(ref) is None:
                            missing.append(
                                {"call": proof.call_id, "dataset": name, "ref": ref}
                            )
                        locator = bundle["items"][name]["rows"][row_number]["cells"][
                            field
                        ]
                        observation = observations[locator]
                        expected = observation.get("calculation_method") or (
                            observation.get("metadata") or {}
                        ).get("calculation_method")
                        if expected:
                            definitions += 1
                            context = {
                                **dataset.get("evidence", {}),
                                **dataset["columns"][field].get("evidence", {}),
                            }
                            if "row_evidence" in dataset:
                                for group in dataset["row_evidence"][row_number]:
                                    if field in group["columns"]:
                                        context.update(group["metadata"])
                            context.update(cell.get("evidence", {}))
                            if context.get("definition") != expected:
                                missing_definitions.append(ref)
        calls.append({"call_id": proof.call_id, "fields": count})

    answer = _compile_answer_for_delivery(
        draft="\n".join(value_anchor(ref) for ref in sorted(coordinates)),
        snapshot=snapshot,
        visibility="user",
    )
    verification = verify_answer_snapshot(
        answer, interaction_id=run, source_snapshots=tuple(proofs)
    )
    result = {
        "run_id": run,
        "result_occurrences": result_occurrences,
        "unresolved_results_in_persisted_graph": missing_results,
        "field_occurrences": occurrences,
        "unique_coordinates": len(coordinates),
        "unresolved_in_persisted_graph": missing,
        "source_definitions_checked": definitions,
        "missing_runtime_definitions": missing_definitions,
        "calls": calls,
        "source_status": verification.status,
        "evidence_statuses": dict(Counter(e.status for e in verification.evidence)),
        "reason_codes": dict(
            Counter(code for e in verification.evidence for code in e.reason_codes)
        ),
        "scope": (
            "All returned coding fields; persisted graph and independent source replay."
            " Does not grade authored prose or resolution before persistence."
        ),
    }
    path.with_suffix(".contract-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    path.with_suffix(".contract-source-audit.json").write_text(
        verification.model_dump_json()
    )
    print(json.dumps({k: v for k, v in result.items() if k != "calls"}))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
