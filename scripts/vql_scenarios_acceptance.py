"""Natural prompts, isolated backend, independent audits; no UI or prompt hints."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "artifacts/vql-implementation"
LOGS = OUT / os.environ.get("VQL_SCENARIO_LABEL", ".")
SCENARIOS = (
    ("overall", "全面分析我的财物状况"),
    ("installments", "分析我的分期情况"),
    ("goals", "分析我的目标进度"),
    ("subscriptions", "分析我的订阅情况"),
)


def run(scenario):
    name, prompt = scenario
    LOGS.mkdir(parents=True, exist_ok=True)
    log = LOGS / f"native-scenario-{name}.log"
    with log.open("w") as output:
        result = subprocess.run(
            [sys.executable, "scripts/vql_model_acceptance.py", prompt],
            cwd=ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
        )
    lines = log.read_text().splitlines()
    session = next(
        json.loads(line)["session_id"]
        for line in lines
        if line.startswith('{"session_id"')
    )
    path = OUT / f"headless-model-{session}.json"
    report = json.loads(path.read_text())
    answer = next(
        (
            e["params"]
            for e in report["events"]
            if e.get("method") == "vestry/answer/document"
        ),
        None,
    )
    if answer:
        (LOGS / f"native-scenario-{name}-original.txt").write_text(
            answer["document"]["plain_text"]
        )
    for script in (
        ("vql_source_acceptance", "vql_query_audit") if answer else ("vql_query_audit",)
    ):
        with (LOGS / f"native-scenario-{name}-{script}.log").open("w") as output:
            subprocess.run(
                [sys.executable, f"scripts/{script}.py", str(path)],
                cwd=ROOT,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
    audit_path = path.with_suffix(".source-audit.json")
    source_status = (
        json.loads(audit_path.read_text())["verification"]["status"]
        if audit_path.exists()
        else "missing"
    )
    summary = {
        "source_verification_status": source_status,
        "scenario": name,
        "prompt": prompt,
        "session_id": session,
        "report": str(path),
        "process_exit_code": result.returncode,
        "elapsed_ms": report.get("elapsed_ms"),
        "structural_passed": report.get("structural_passed"),
        "binding_coverage_passed": report.get("binding_coverage_passed"),
        "coverage": report.get("citation_coverage"),
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


if __name__ == "__main__":
    requested = set(sys.argv[1:])
    unknown = requested - {name for name, _ in SCENARIOS}
    if unknown:
        raise SystemExit("Unknown scenarios: " + ", ".join(sorted(unknown)))
    results = []
    for scenario in SCENARIOS:
        if requested and scenario[0] not in requested:
            continue
        result = run(scenario)
        results.append(result)
        (LOGS / "native-scenarios.json").write_text(
            json.dumps(results, ensure_ascii=False, indent=2)
        )
        if not (
            result["structural_passed"]
            and result["binding_coverage_passed"]
            and result["source_verification_status"] == "passed"
        ):
            raise SystemExit("Acceptance failed; repair before the next scenario.")
