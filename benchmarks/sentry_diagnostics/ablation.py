"""Offline field-removal experiment against a pinned Git source baseline."""

from __future__ import annotations

import argparse
import copy
import json
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from vestry.desktop.sentry import enrich_sentry_event

ROOT = Path(__file__).resolve().parents[2]


def logging_matrix() -> list[dict]:
    import logging

    import sentry_sdk
    import structlog
    from sentry_sdk.integrations.logging import LoggingIntegration
    from sentry_sdk.transport import Transport

    from vestry.logging import _wrap_for_formatter

    results = []
    for name, processors in [
        (
            "original",
            [
                structlog.processors.format_exc_info,
                structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
            ],
        ),
        ("preserve_exception", [_wrap_for_formatter]),
    ]:
        envelopes = []

        class MemoryTransport(Transport):
            def capture_envelope(self, envelope, target=envelopes):
                target.append(envelope)

        logger = structlog.wrap_logger(
            logging.getLogger("ablation.logging"), processors=processors
        )
        with (
            patch(
                "vestry.infrastructure.telemetry_consent.crash_reports_enabled",
                return_value=True,
            ),
            sentry_sdk.init(
                dsn="https://public@example.com/1",
                transport=MemoryTransport,
                default_integrations=False,
                integrations=[LoggingIntegration()],
                before_send=enrich_sentry_event,
                include_local_variables=False,
                send_client_reports=False,
            ),
        ):
            try:
                try:
                    raise ValueError("Original provider failure")
                except ValueError as cause:
                    raise RuntimeError("Operation failed") from cause
            except RuntimeError:
                logger.exception(
                    "ablation_failure", run_id="run-ablation", stage="tool_execution"
                )
            sentry_sdk.flush()
        event = envelopes[0].get_event()
        values = (event.get("exception") or {}).get("values", [])
        results.append(
            {
                "variant": name,
                "exception_types": [v["type"] for v in values],
                "has_stack": any(v.get("stacktrace") for v in values),
                "run_id": event.get("tags", {}).get("run_id"),
            }
        )
    return results


def run(ref: str) -> dict:
    fixture = json.loads(Path(__file__).with_name("detail_fixture.json").read_text())
    with tempfile.TemporaryDirectory() as folder:
        source = subprocess.check_output(
            ["git", "show", f"{ref}:vestry/desktop/sentry.py"], cwd=ROOT, text=True
        )
        routes = subprocess.check_output(
            ["git", "show", f"{ref}:vestry/desktop/sentry_routes.json"],
            cwd=ROOT,
            text=True,
        )
        Path(folder, "sentry_routes.json").write_text(routes)
        namespace = {"__file__": str(Path(folder, "sentry.py"))}
        exec(compile(source, "baseline", "exec"), namespace)
        baseline = namespace["scrub_sentry_event"]
        results = []
        with patch(
            "vestry.infrastructure.telemetry_consent.crash_reports_enabled",
            return_value=True,
        ):
            for variant in [
                "baseline",
                "restore_message",
                "restore_user",
                "restore_breadcrumbs",
                "restore_contexts",
                "restore_extra",
                "no_filter",
                "current",
            ]:
                event = copy.deepcopy(fixture["event"])
                if variant != "no_filter":
                    event = (enrich_sentry_event if variant == "current" else baseline)(
                        event, {}
                    )
                field = {
                    "restore_message": "exception",
                    "restore_user": "user",
                    "restore_breadcrumbs": "breadcrumbs",
                    "restore_contexts": "contexts",
                    "restore_extra": "extra",
                }.get(variant)
                if field:
                    event[field] = fixture["event"][field]
                serialized = json.dumps(event)
                checks = {
                    key: value in serialized
                    for key, value in fixture["diagnostics"].items()
                }
                results.append(
                    {
                        "variant": variant,
                        "checks": checks,
                        "retained": sum(checks.values()),
                        "total": len(checks),
                        "leaked_credentials": [
                            value
                            for value in fixture["credentials"]
                            if value in serialized
                        ],
                        "bulk_payload": "BULK_CONTENT_CANARY" in serialized,
                    }
                )
    js = json.loads(
        subprocess.check_output(
            ["node", str(Path(__file__).with_name("ablation.cjs")), ref],
            cwd=ROOT,
            text=True,
        )
    )
    return {
        "baseline": ref,
        "boundary": "offline fields; not production or reproduction success",
        "python": results,
        "javascript": js,
        "logging": logging_matrix(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--baseline-ref", default="f7f57655145a99a41412b5be61304bd6fe41b976"
    )
    parser.add_argument(
        "--output",
        default="artifacts/sentry-diagnostics-2026-09-17/detail-ablation.json",
    )
    args = parser.parse_args()
    result = run(args.baseline_ref)
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")
    for runtime in ("python", "javascript"):
        for row in result[runtime]:
            print(
                runtime,
                row["variant"],
                f"{row['retained']}/{row['total']}",
                "credential leaks:",
                len(row["leaked_credentials"]),
                "bulk:",
                row["bulk_payload"],
            )
