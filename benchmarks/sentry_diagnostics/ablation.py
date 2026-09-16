"""Compare a Git baseline and field-removal experiments without sending events.

Usage: source venv/bin/activate && python benchmarks/sentry_diagnostics/ablation.py
The application must be built first: cd desktop && npm run build.
"""

from __future__ import annotations

import argparse
import ast
import copy
import json
import logging
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch
from urllib.parse import urlsplit, urlunsplit

import httpx
from sentry_sdk.scrubber import EventScrubber
from sentry_sdk.utils import event_from_exception

from vestry.desktop.sentry import scrub_sentry_event

ROOT = Path(__file__).resolve().parents[2]
CANARY = "SENTRY_CANARY_ACCOUNT"


def python_matrix(baseline_ref: str) -> list[dict[str, Any]]:
    source = subprocess.check_output(
        ["git", "show", f"{baseline_ref}:vestry/desktop/serve.py"], cwd=ROOT, text=True
    )
    tree = ast.parse(source)
    nodes = [
        node
        for node in tree.body
        if (
            (
                isinstance(node, ast.FunctionDef)
                and node.name.startswith(("_scrub_", "_safe_scalar"))
            )
            or (
                isinstance(node, ast.Assign)
                and any(
                    isinstance(t, ast.Name) and t.id.startswith("_SAFE_")
                    for t in node.targets
                )
            )
        )
    ]
    namespace = {"Any": Any, "urlsplit": urlsplit, "urlunsplit": urlunsplit}
    exec(
        compile(ast.Module(body=nodes, type_ignores=[]), "baseline-scrubber", "exec"),
        namespace,
    )
    baseline = namespace["_scrub_sentry_event"]
    request = httpx.Request("POST", "https://example.com/provider", content=CANARY)
    try:
        try:
            raise httpx.HTTPStatusError(
                f"HTTP 403 {CANARY}",
                request=request,
                response=httpx.Response(403, request=request),
            )
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(CANARY) from exc
    except RuntimeError as exc:
        raw, hint = event_from_exception(exc)
    raw.update(
        {
            "message": CANARY,
            "request": {
                "url": f"http://127.0.0.1:8642/transactions/suggest-defaults?token={CANARY}",
                "method": "POST",
                "data": CANARY,
            },
            "contexts": {
                "trace": {"trace_id": "a" * 32, "span_id": "b" * 16, "data": CANARY}
            },
            "breadcrumbs": {
                "values": [
                    {
                        "category": "http",
                        "data": {"method": "POST", "status_code": 403, "body": CANARY},
                    }
                ]
            },
            "transaction": "/transactions/suggest-defaults",
            "transaction_info": {"source": "route"},
            "extra": {"query": CANARY},
        }
    )
    hint["log_record"] = logging.LogRecord(
        "vestry.transactions",
        logging.ERROR,
        __file__,
        1,
        {"event": "transaction_suggestion_stream_failed", "body": CANARY},
        (),
        None,
    )
    first_frame = raw["exception"]["values"][0]["stacktrace"]["frames"][0]
    first_frame.update(
        filename=f"/Users/{CANARY}/vestry/application/services/transactions.py",
        vars={"account": CANARY},
    )
    result = []
    for variant in (
        "baseline",
        "sdk_default_only",
        "raw_messages",
        "raw_breadcrumbs",
        "raw_contexts",
        "raw_stacks",
        "current",
    ):
        event = copy.deepcopy(raw)
        if variant == "baseline":
            out = baseline(event, hint.copy())
        elif variant == "sdk_default_only":
            EventScrubber(send_default_pii=False).scrub_event(event)
            out = event
        else:
            out = scrub_sentry_event(event, hint.copy())
        if variant == "raw_messages":
            for value, original in zip(
                out["exception"]["values"], raw["exception"]["values"], strict=True
            ):
                value["value"] = original["value"]
        if variant == "raw_breadcrumbs":
            out["breadcrumbs"] = copy.deepcopy(raw["breadcrumbs"])
        if variant == "raw_contexts":
            out["contexts"] = copy.deepcopy(raw["contexts"])
        if variant == "raw_stacks":
            for value, original in zip(
                out["exception"]["values"], raw["exception"]["values"], strict=True
            ):
                value["stacktrace"] = copy.deepcopy(original["stacktrace"])
        tags = out.get("tags") or {}
        crumbs = out.get("breadcrumbs") or []
        if isinstance(crumbs, dict):
            crumbs = crumbs.get("values", [])
        values = out["exception"]["values"]
        checks = {
            "http_status": tags.get("http_status") == 403,
            "cause_summary": "403" in values[-1]["value"],
            "route": out["request"]["url"].endswith("/transactions/suggest-defaults"),
            "method": out["request"].get("method") == "POST",
            "mechanism": values[-1].get("mechanism", {}).get("handled") is True,
            "trace": (out.get("contexts") or {}).get("trace", {}).get("trace_id")
            == "a" * 32,
            "http_breadcrumb": bool(
                crumbs and crumbs[0].get("data", {}).get("status_code") == 403
            ),
            "package_file": values[0]["stacktrace"]["frames"][0]["filename"]
            == "app:///vestry/application/services/transactions.py",
            "log_event": tags.get("log_event")
            == "transaction_suggestion_stream_failed",
            "framework_route": out.get("transaction")
            == "/transactions/suggest-defaults",
        }
        result.append(
            {
                "variant": variant,
                "checks": checks,
                "recovered": sum(checks.values()),
                "total": len(checks),
                "leaking_events": int(CANARY in json.dumps(out)),
                "samples": 1,
            }
        )
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline-ref", default="HEAD")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts/sentry-diagnostics-2026-09-16/ablation.json",
    )
    args = parser.parse_args()
    baseline_ref = subprocess.check_output(
        ["git", "rev-parse", args.baseline_ref], cwd=ROOT, text=True
    ).strip()
    with patch(
        "vestry.infrastructure.telemetry_consent.crash_reports_enabled",
        return_value=True,
    ):
        python_results = python_matrix(baseline_ref)
    with tempfile.TemporaryDirectory(prefix="sentry-ablation-") as temp:
        baseline_ts = Path(temp) / "baseline.ts"
        baseline_js = Path(temp) / "baseline.cjs"
        baseline_ts.write_text(
            subprocess.check_output(
                ["git", "show", f"{baseline_ref}:desktop/src/sentry-scrub.ts"],
                cwd=ROOT,
                text=True,
            )
        )
        subprocess.run(
            [
                "node",
                "-e",
                "require('./desktop/node_modules/esbuild').buildSync({entryPoints:[process.argv[1]],outfile:process.argv[2],format:'cjs',platform:'node'})",
                str(baseline_ts),
                str(baseline_js),
            ],
            cwd=ROOT,
            check=True,
        )
        js_results = json.loads(
            subprocess.check_output(
                [
                    "node",
                    str(Path(__file__).with_suffix(".cjs")),
                    str(baseline_js),
                    str(ROOT / "desktop/dist/sentry.js"),
                ],
                cwd=ROOT,
                text=True,
            )
        )
    report = {
        "baseline_commit": baseline_ref,
        "network_requests": 0,
        "python": python_results,
        "javascript": js_results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    assert all(
        rows[-1]["recovered"] == rows[-1]["total"] and not rows[-1]["leaking_events"]
        for rows in (python_results, js_results)
    )


if __name__ == "__main__":
    main()
