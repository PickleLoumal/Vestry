"""Independently audit a saved headless answer against isolated durable proofs."""

import asyncio
import json
import sys
import time
from collections import Counter
from pathlib import Path

import asyncpg
from vql_acceptance import OUT
from vql_acceptance_storage import database_options

from vestry.attribution.contracts import AttributedAnswer
from vestry.attribution.posthoc_verification import (
    required_tool_result_proof_refs,
    verify_answer_snapshot,
)
from vestry.infrastructure.runtime_store.store import RuntimeStore


async def main(path):
    report = json.loads(path.read_text())
    data = next(
        event["params"]
        for event in reversed(report["events"])
        if event.get("method") == "vestry/answer/document"
    )
    answer = AttributedAnswer.model_validate_json(
        json.dumps(
            {
                "document": data["document"],
                "attribution": data["attribution"],
            }
        )
    )
    refs = required_tool_result_proof_refs(answer.attribution)
    runtime_db = (
        report["databases"][1]
        if "databases" in report
        else json.loads((OUT / "setup-recorded.json").read_text())["runtime"]
    )
    connection = await asyncpg.connect(
        database=runtime_db,
        **database_options(),
    )
    try:
        rows = await connection.fetch(
            "SELECT payload FROM rag_tool_result_snapshots "
            "WHERE user_id::text=$1 AND run_id::text=ANY($2::text[]) "
            "AND session_id=$3",
            "d3f2cf12-6237-45d7-8224-03781e59cb80",
            list({ref.run_id for ref in refs}),
            answer.attribution.session_id,
        )
        snapshots = await RuntimeStore._hydrate_tool_result_rows(
            connection,
            rows,
            "d3f2cf12-6237-45d7-8224-03781e59cb80",
            answer.attribution.session_id,
        )
    finally:
        await connection.close()
    selected = {(ref.run_id, ref.call_id) for ref in refs}
    snapshots = tuple(s for s in snapshots if (s.run_id, s.call_id) in selected)
    start = time.perf_counter()
    verification = verify_answer_snapshot(
        answer,
        interaction_id=answer.attribution.run_id,
        source_snapshots=snapshots,
    )
    result = {
        "source_report": str(path),
        "verification_ms": (time.perf_counter() - start) * 1000,
        "required_proofs": len(refs),
        "loaded_proofs": len(snapshots),
        "evidence_statuses": dict(Counter(e.status for e in verification.evidence)),
        "reason_codes": dict(
            Counter(code for e in verification.evidence for code in e.reason_codes)
        ),
        "verification": verification.model_dump(mode="json"),
    }
    path.with_suffix(".source-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    print(
        json.dumps({k: v for k, v in result.items() if k != "verification"}), flush=True
    )
    print("verification_status", verification.status, flush=True)


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
