"""Isolated, local VQL acceptance. Credentials are read privately, never logged."""

import asyncio
import json
import os
import shutil
import sys
import time
from collections import Counter
from pathlib import Path

from vql_acceptance_storage import STORE, database_dsn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "artifacts/vql-implementation"


def configure(setup_file="setup.json"):
    setup = json.loads((OUT / setup_file).read_text())
    live = Path.home() / "Library/Application Support/Vestry-Dev"
    home = STORE / "homes" / setup["suffix"]
    home.mkdir(parents=True, exist_ok=True)
    for name in ("session_secret", "provider_credential_key"):
        shutil.copy2(live / name, home / name)
        (home / name).chmod(0o600)
    from vestry.desktop.serve import _export_environment

    _export_environment(
        home,
        database_dsn(setup["ledger"]),
        database_dsn(setup["runtime"]),
    )
    os.environ.update(
        VESTRY_DESKTOP_NO_SPA="1",
        VESTRY_DESKTOP_BUILD_ID="dev",
        OTEL_SDK_DISABLED="true",
        RECURRING_AUTO_POST_ENABLED="false",
        VESTRY_CORS_ORIGINS='["http://127.0.0.1:5176"]',
        VESTRY_ANALYSIS_WORKSPACE_ROOT=str(home / "analysis-workspaces"),
        VESTRY_DESKTOP_STARTUP_TOKEN=(live / "desktop_startup_token")
        .read_text()
        .strip(),
    )
    return setup


def capture_answer_drafts():
    """Keep the pre-compiler authoring input in this isolated acceptance harness."""
    from vestry.runtime.loop.execution import AnswerVerifier

    verify = AnswerVerifier._verify

    def captured(self, agent, *, run_id, automation_id):
        (OUT / f"draft-{run_id}.md").write_text(agent.draft_markdown)
        return verify(self, agent, run_id=run_id, automation_id=automation_id)

    AnswerVerifier._verify = captured


def capture_provider_turns():
    """Record the wire contract and timings only in the isolated acceptance host."""
    from contextvars import ContextVar
    from uuid import uuid4

    from vestry.infrastructure.clients.deepseek_responses import (
        DeepSeekResponsesClient,
        _DeepSeekStreamAssembler,
    )

    capture = ContextVar("vql_acceptance_provider_capture", default=None)
    stream = DeepSeekResponsesClient._stream_turn
    accept = _DeepSeekStreamAssembler.accept

    def recorded_event(self, data):
        record = capture.get()
        if record is not None:
            elapsed = (time.perf_counter() - record["started"]) * 1000
            record.setdefault("first_event_ms", elapsed)
            kind = data.get("type")
            if kind == "response.output_text.delta":
                record["text_deltas"].append(data["delta"])
            if kind in {"response.output_item.added", "response.output_item.done"}:
                record.setdefault("output_items", []).append(data)
            if kind in {"response.completed", "response.incomplete", "response.failed"}:
                record["terminal"] = data
                record["terminal_ms"] = elapsed
        return accept(self, data)

    async def recorded_stream(self, **kwargs):
        run = (kwargs.get("metadata") or {}).get("run_id", "unscoped")
        directory = OUT / "provider-capture" / run
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{time.time_ns()}-{uuid4().hex[:8]}.json"
        record = {
            "started": time.perf_counter(),
            "request": kwargs["body"],
            "text_deltas": [],
        }
        events = stream(self, **kwargs)
        try:
            while True:
                token = capture.set(record)
                try:
                    event = await anext(events)
                except StopAsyncIteration:
                    break
                finally:
                    capture.reset(token)
                yield event
        finally:
            await events.aclose()
            record["elapsed_ms"] = (time.perf_counter() - record.pop("started")) * 1000
            path.write_text(json.dumps(record, ensure_ascii=False))
            path.chmod(0o600)

    _DeepSeekStreamAssembler.accept = recorded_event
    DeepSeekResponsesClient._stream_turn = recorded_stream


async def check():
    from vestry.application.services.vql import build_domain_engine
    from vestry.attribution.anchors import result_anchor
    from vestry.attribution.posthoc_verification import verify_answer_snapshot
    from vestry.attribution.references import ModelEvidenceReferenceIndex
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultSnapshot
    from vestry.ledger.tenancy import ledger_owner_scope
    from vestry.orchestrator.tool_contract import ToolEvidenceSpec
    from vestry.orchestrator.tool_evidence_runtime import materialize_tool_evidence
    from vestry.presentation.dependencies.providers import get_market_data_engine
    from vestry.runtime.loop.execution import _compile_answer_for_delivery
    from tests.support.vql_projection import evidence_projection
    from vestry.vql.results import result_observations

    owner = "d3f2cf12-6237-45d7-8224-03781e59cb80"
    queries = [
        {
            "name": "transactions",
            "domain": "transaction",
            "parameters": {"as_of": "2026-10-14"},
        },
        {
            "name": "subscriptions",
            "domain": "subscription",
            "parameters": {"as_of": "2026-10-14", "active_only": False},
        },
        {
            "name": "installments",
            "domain": "installment",
            "parameters": {"active_only": False},
        },
        {
            "name": "budget",
            "domain": "budget",
            "parameters": {"month": "2026-10", "as_of": "2026-10-14"},
        },
        *[
            {
                "name": view,
                "domain": "budget",
                "view": view,
                "parameters": {"month": "2026-10", "as_of": "2026-10-14"},
            }
            for view in (
                "definition",
                "definition_categories",
                "definition_tags",
                "definition_leaves",
            )
        ],
        {"name": "goals", "domain": "goal"},
        {"name": "accounts", "domain": "account"},
        {"name": "categories", "domain": "category"},
        {
            "name": "payments",
            "domain": "payment",
            "parameters": {"as_of": "2026-10-14"},
        },
        *[
            {
                "name": view,
                "domain": "financial",
                "view": view,
                "parameters": {"as_of": "2026-10-14"},
            }
            for view in (
                "health",
                "balance",
                "positions",
                "expenses",
                "income",
                "cashflow",
            )
        ],
    ]
    report = {}
    report_name = "domain-check.json"
    if "--only" in sys.argv:
        names = sys.argv[sys.argv.index("--only") + 1].split(",")
        queries = [q for q in queries if q["name"] in names]
        report_name = "domain-check-" + "-".join(q["name"] for q in queries) + ".json"
    with ledger_owner_scope(owner):
        market = get_market_data_engine()
        engine = build_domain_engine(market)
        for query in queries:
            start = time.perf_counter()
            try:
                result = await engine.execute({"queries": [query]})
                read_ms = (time.perf_counter() - start) * 1000
                print(query["name"], "read_complete", round(read_ms, 2), flush=True)
                materialized = materialize_tool_evidence(
                    "vql", result, ToolEvidenceSpec(extractors=(result_observations,))
                )
                enriched = materialized.payload
                print(
                    query["name"],
                    "evidence_complete",
                    round((time.perf_counter() - start) * 1000, 2),
                    flush=True,
                )
                run = AttributionRun.open(
                    run_id="acceptance-" + query["name"], session_id="vql-acceptance"
                )
                run.ingest_tool_result(
                    call_id="query",
                    tool_name="vql",
                    drafts=materialized.drafts,
                )
                snapshot = run.freeze()
                refs = ModelEvidenceReferenceIndex.from_snapshot(snapshot)
                enriched["evidence"] = [
                    {
                        "model_ref": refs.reference_for_evidence_id(e.evidence_id),
                        "item": e.model_dump(mode="json"),
                    }
                    for e in snapshot.evidence
                ]
                model = evidence_projection(enriched)
                answer = _compile_answer_for_delivery(
                    draft=result_anchor(model["items"][query["name"]]["ref"]),
                    snapshot=snapshot,
                    visibility="user",
                )
                total_ms = (time.perf_counter() - start) * 1000
                proof = ToolResultSnapshot.from_content(
                    interaction_id="acceptance-" + query["name"],
                    user_id=owner,
                    session_id="vql-acceptance",
                    run_id="acceptance-" + query["name"],
                    call_id="query",
                    arguments={"queries": [query]},
                    content=materialized.source,
                )
                audit = verify_answer_snapshot(
                    answer,
                    interaction_id="acceptance-" + query["name"],
                    source_snapshots=(proof,),
                )
                report[query["name"]] = {
                    "read_ms": read_ms,
                    "total_ms": total_ms,
                    "rows": result["items"][query["name"]]["row_count"],
                    "columns": list(result["items"][query["name"]]["columns"]),
                    "evidence": len(snapshot.evidence),
                    "model_bytes": len(json.dumps(model)),
                    "rendered_rows": len(answer.document.blocks[0].rows),
                    "source_audit": {
                        "status": audit.status,
                        "evidence_statuses": dict(
                            Counter(e.status for e in audit.evidence)
                        ),
                        "reason_codes": dict(
                            Counter(c for e in audit.evidence for c in e.reason_codes)
                        ),
                    },
                }
            except Exception as exc:
                import traceback

                report[query["name"]] = {
                    "error": str(exc),
                    "traceback": traceback.format_exc(),
                }
            print(query["name"], json.dumps(report[query["name"]]), flush=True)
    (OUT / report_name).write_text(json.dumps(report, indent=2))
    if any(
        "error" in item
        or not (
            item["source_audit"]["status"] == "passed"
            or (
                item["rows"] == 0
                and item["rendered_rows"] == 0
                and item["source_audit"]["status"] == "not_applicable"
            )
        )
        for item in report.values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    configure(os.environ.get("VQL_ACCEPTANCE_SETUP", "setup.json"))
    if "--serve" in sys.argv:
        import uvicorn
        from vql_runtime_capture import capture_runtime

        capture_answer_drafts()
        capture_provider_turns()
        with capture_runtime(OUT / "runtime-capture"):
            uvicorn.run(
                "vestry.desktop.serve:create_desktop_app",
                factory=True,
                host="127.0.0.1",
                port=int(os.environ.get("VQL_ACCEPTANCE_PORT", "8657")),
                log_level="warning",
            )
    else:
        asyncio.run(check())
