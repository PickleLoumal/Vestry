"""Measure producer executions and cross-call reuse from durable run proofs."""

import asyncio
import json
import sys
from collections import Counter
from pathlib import Path

import asyncpg
from vql_acceptance import OUT
from vql_acceptance_storage import database_options

from vestry.infrastructure.runtime_store.store import RuntimeStore


async def main(path):
    report = json.loads(path.read_text())
    run = report.get("run_id") or next(
        e["params"]["turn"]["id"]
        for e in report["events"]
        if e.get("method") == "turn/started"
    )
    runtime_db = (
        report["databases"][1]
        if "databases" in report
        else json.loads((OUT / "setup-recorded.json").read_text())["runtime"]
    )
    connection = await asyncpg.connect(
        database=runtime_db,
        **database_options(),
    )
    session_id = report.get("session_id", report.get("thread"))
    try:
        rows = await connection.fetch(
            "SELECT payload FROM rag_tool_result_snapshots "
            "WHERE user_id::text=$1 AND run_id::text=$2 AND session_id=$3",
            "d3f2cf12-6237-45d7-8224-03781e59cb80",
            run,
            session_id,
        )
        snapshots = await RuntimeStore._hydrate_tool_result_rows(
            connection,
            rows,
            "d3f2cf12-6237-45d7-8224-03781e59cb80",
            session_id,
        )
    finally:
        await connection.close()
    counts = Counter()
    producers = Counter()
    requested = []
    for snapshot in snapshots:
        payload = snapshot.canonical_payload
        bundles = (
            [payload]
            if payload.get("protocol") == "vql/1"
            else [
                r["bundle"] for r in payload.get("ledger_results", []) if "bundle" in r
            ]
        )
        for bundle in bundles:
            counts.update(bundle.get("reads", {}))
            # Current captures identify reads explicitly; immutable research
            # snapshots from before this contract have the original append order.
            read_count = sum(bundle.get("reads", {}).values())
            read_sources = (
                [bundle["sources"][i] for i in bundle["read_sources"]]
                if "read_sources" in bundle
                else bundle["sources"][-read_count:]
                if read_count
                else ()
            )
            for source in read_sources:
                producers[source["producer"]] += 1
                requested.append(
                    json.dumps(
                        [source["producer"], source["parameters"]], sort_keys=True
                    )
                )
    failed_results = [
        e["params"]
        for e in report["events"]
        if e.get("method") == "vestry/tool/result"
        and e["params"]["tool_name"] in {"vql", "analysis_exec"}
        and e["params"]["status"] != "success"
    ]
    rejected_before_execution = [
        result["call_id"]
        for result in failed_results
        if result.get("outcome", {}).get("execution_state") == "not_started"
    ]
    failed_calls = [
        result["call_id"]
        for result in failed_results
        if result["call_id"] not in rejected_before_execution
    ]
    result = {
        "session_id": report.get("session_id", report.get("thread")),
        "run_id": run,
        "producer_requests": len(requested),
        "unique_producer_requests": len(set(requested)),
        "source_producers_executed": counts["executed"],
        "reused_reads": counts["reused"],
        "duplicate_producer_reads": (
            counts["executed"] - len(set(requested)) if not failed_calls else None
        ),
        "failed_calls_without_complete_read_proofs": failed_calls,
        "rejected_before_execution": rejected_before_execution,
        "producers": dict(producers),
        "scope": (
            "Successful result snapshots; identical typed producer/parameters. "
            "Failed calls may have read producers before failing, so full-run producer "
            "duplicates are unknown when any call lacks a complete result proof."
        ),
    }
    trace_path = OUT / "runtime-capture" / f"{run}.jsonl"
    if trace_path.exists():
        from vql_runtime_capture import summarize_trace

        result["native_execution_trace"] = summarize_trace(trace_path)
        result["scope"] += (
            " Native trace includes caught failures and cancelled SQL statements."
        )
    path.with_suffix(".query-audit.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
