"""Natural-language, real-provider acceptance against the isolated backend."""

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

from itsdangerous import URLSafeTimedSerializer
from vql_acceptance_storage import record_experiment
from vql_answer_acceptance import check_native_tables, citation_coverage, walk_blocks
from websockets.asyncio.client import connect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "artifacts/vql-implementation"


async def main():
    home = Path.home() / "Library/Application Support/Vestry-Dev"
    cookie = URLSafeTimedSerializer(
        (home / "session_secret").read_text().strip(), salt="vestry.user.session.v1"
    ).dumps({"sub": "d3f2cf12-6237-45d7-8224-03781e59cb80", "iat": int(time.time())})
    startup = (home / "desktop_startup_token").read_text().strip()
    thread = str(uuid4())
    prompt = sys.argv[1] if len(sys.argv) > 1 else "全面分析我的财务状况"
    setup = json.loads(
        (OUT / os.environ.get("VQL_ACCEPTANCE_SETUP", "setup.json")).read_text()
    )
    report = {
        "session_id": thread,
        "prompt": prompt,
        "events": [],
        "databases": [setup["ledger"], setup["runtime"]],
        "experiment": record_experiment(
            OUT / "experiments" / thread,
            prompt=prompt,
            model="deepseek-flash",
            effort="high",
            databases=[setup["ledger"], setup["runtime"]],
        ),
    }
    port = int(os.environ.get("VQL_ACCEPTANCE_PORT", "8661"))
    report_path = OUT / f"headless-model-{thread}.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    turn_id = None
    started = None
    async with connect(
        f"ws://127.0.0.1:{port}/agents/ws",
        origin="http://127.0.0.1:5176",
        additional_headers={
            "Cookie": f"vestry_session={cookie}; vestry_desktop_startup={startup}"
        },
        max_size=None,
    ) as socket:
        await socket.send(
            json.dumps(
                {
                    "id": "subscribe",
                    "method": "vestry/subscribe",
                    "params": {"sessionId": thread, "afterSeq": 0},
                }
            )
        )
        try:
            async for raw in socket:
                message = json.loads(raw)
                method = message.get("method", "")
                if message.get("error"):
                    raise RuntimeError(message["error"])
                if method == "vestry/replay/completed" and started is None:
                    started = time.perf_counter()
                    await socket.send(
                        json.dumps(
                            {
                                "id": "start",
                                "method": "turn/start",
                                "params": {
                                    "threadId": thread,
                                    "clientUserMessageId": str(uuid4()),
                                    "input": [
                                        {
                                            "type": "text",
                                            "text": report["prompt"],
                                            "textElements": [],
                                        }
                                    ],
                                    "model": "deepseek-flash",
                                    "effort": "high",
                                },
                            }
                        )
                    )
                if started is not None:
                    report["events"].append(
                        {"ms": (time.perf_counter() - started) * 1000, **message}
                    )
                if method == "turn/started":
                    turn_id = message["params"]["turn"]["id"]
                    print(
                        json.dumps({"session_id": thread, "run_id": turn_id}),
                        flush=True,
                    )
                if method in {
                    "vestry/tool/result",
                    "vestry/toolPermission/requested",
                    "vestry/answer/document",
                }:
                    print(
                        method,
                        round((time.perf_counter() - started) * 1000),
                        flush=True,
                    )
                if method == "turn/completed":
                    report["elapsed_ms"] = (time.perf_counter() - started) * 1000
                    report["terminal"] = message["params"]["turn"]
                    break
        finally:
            report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
            if turn_id and "terminal" not in report:
                await socket.send(
                    json.dumps(
                        {
                            "id": "interrupt",
                            "method": "turn/interrupt",
                            "params": {"threadId": thread, "turnId": turn_id},
                        }
                    )
                )
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    answer = next(
        (
            e["params"]
            for e in reversed(report["events"])
            if e.get("method") == "vestry/answer/document"
        ),
        None,
    )
    tables = (
        [
            b
            for b in walk_blocks(answer["document"]["blocks"])
            if b.get("result_evidence_id")
        ]
        if answer
        else []
    )
    report["native_tables"] = len(tables)
    report["table_rows"] = [len(t["rows"]) for t in tables]
    report["transport_passed"] = bool(
        report.get("terminal", {}).get("status") == "completed"
        and answer
        and not any(
            e.get("method") == "vestry/toolPermission/requested"
            for e in report["events"]
        )
    )
    if answer:
        from vestry.attribution.contracts import AttributedAnswer
        from vestry.attribution.validation import validate_attribution

        report["native_binding_check"] = check_native_tables(
            answer["document"], answer["attribution"]
        )
        report["citation_coverage"] = citation_coverage(
            answer["document"], answer["attribution"]
        )
        typed = AttributedAnswer.model_validate_json(
            json.dumps(
                {
                    "document": answer["document"],
                    "attribution": answer["attribution"],
                }
            )
        )
        validation = validate_attribution(
            document=typed.document,
            attribution=typed.attribution,
        )
        report["attribution_validation"] = validation.model_dump(mode="json")
    report["structural_passed"] = bool(
        report["transport_passed"]
        and report.get("attribution_validation", {}).get("is_valid")
    )
    coverage = report.get("citation_coverage", {})
    report["binding_issues"] = [
        issue
        for issue in report.get("attribution_validation", {}).get("issues", [])
        if issue["code"]
        in {
            "BARE_QUANTITY",
            "VALUE_LABEL_MISMATCH",
            "UNCITED_VERIFIABLE_CLAIM",
            "UNKNOWN_EVIDENCE_ALIAS",
            "MALFORMED_ATTRIBUTION_MARKER",
            "INVALID_VALUE_MARKER",
            "INVALID_CITATION_MARKER",
            "INVALID_RESULT_POSITION",
        }
    ]
    report["binding_coverage_passed"] = bool(
        report["transport_passed"]
        and coverage.get("verifiable_claims", 0) > 0
        and coverage["bound_claims"] == coverage["verifiable_claims"]
        and not report["binding_issues"]
    )
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(
        json.dumps(
            {
                k: v
                for k, v in report.items()
                if k not in {"events", "terminal", "attribution_validation"}
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    if not (report["structural_passed"] and report["binding_coverage_passed"]):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
