"""Replay captured real-model results through the activity manifest boundary."""

import json
import sys
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.support.vql_projection import evidence_projection
from vestry.attribution.references import model_evidence_cell
from vestry.vql.activity import project_result_activity
from vestry.vql.observation_storage import observation_records


def byte_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def measure(path):
    report = json.loads(path.read_text())
    frontiers = {
        e["params"]["cause_call_id"]: e["params"]["added"]
        for e in report["events"]
        if e.get("method") == "vestry/evidence/frontierUpdated" and e["params"]["added"]
    }
    measurements = []
    for e in report["events"]:
        if e.get("method") != "vestry/tool/result":
            continue
        params = e["params"]
        if params["tool_name"] != "vql" or params["status"] != "success":
            continue
        source = params["output"]
        payload = {**source, "evidence": frontiers[params["call_id"]]}
        started = perf_counter()
        projected = project_result_activity(payload)
        elapsed = (perf_counter() - started) * 1000
        assert set(projected["items"]) == set(source["outputs"])
        assert all(projected["items"][name]["ref"] for name in source["outputs"])
        assert "sources" not in projected and "observations" not in projected
        with patch("vestry.orchestrator.tools.vql._query_cell", model_evidence_cell):
            previous_model = evidence_projection(payload)
        model = evidence_projection(payload)
        for name, item in model["items"].items():
            for current_row, previous_row in zip(
                item.get("rows", []),
                previous_model["items"][name].get("rows", []),
                strict=True,
            ):
                assert current_row == {
                    field: {
                        key: value
                        for key, value in cell.items()
                        if key not in {"value_marker", "citation_marker"}
                    }
                    for field, cell in previous_row.items()
                }
        measurements.append(
            {
                "call_id": params["call_id"],
                "before_bytes": byte_size(source),
                "after_bytes": byte_size(projected),
                "projection_ms": elapsed,
                "model_with_repeated_markers_bytes": byte_size(previous_model),
                "model_single_reference_bytes": byte_size(model),
                "retained_source_nodes": len(source["sources"]),
                "retained_observations": len(observation_records(source)),
                "retained_frontier_evidence": len(payload["evidence"]),
            }
        )
    return {
        "source_report": str(path),
        "measurement": "captured-result replay, not a new model run",
        "calls": measurements,
    }


if __name__ == "__main__":
    print(json.dumps(measure(Path(sys.argv[1])), ensure_ascii=False, indent=2))
