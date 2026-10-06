"""A repaired schema constraint is progress even if another constraint fails."""

import json
from types import SimpleNamespace

import pytest

from vestry.runtime.loop.model_loop import _tool_frontier_fingerprint


def rejected(keyword, summary):
    call = SimpleNamespace(
        call_id="call",
        effective_tool_name="propose_transactions",
        arguments={"amount": "bad"},
    )
    output = {
        "type": "function_call_output",
        "call_id": "call",
        "output": json.dumps(
            {
                "error": True,
                "error_code": "tool_input_contract_invalid",
                "summary": summary,
                "recovery": {
                    "code": "schema_validation_failed",
                    "validation_path": "$.amount",
                    "validation_keyword": keyword,
                },
            }
        ),
    }
    return _tool_frontier_fingerprint([call], [output])


def test_different_constraint_on_same_field_is_progress():
    assert rejected("type", "Use a number") != rejected(
        "enum", "Select an allowed value"
    )
    assert rejected("type", "Use a number") == rejected("type", "Reworded rejection")


@pytest.mark.asyncio
async def test_repeated_real_analysis_execution_has_one_business_fingerprint(tmp_path):
    from vestry.analysis_runtime import (
        AnalysisExecutionPolicy,
        AnalysisWorkspaceService,
        resolve_native_analysis_sandbox,
    )
    from vestry.attribution.run import AttributionRun
    from vestry.attribution.source_snapshot import ToolResultProofPersistenceResult
    from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
    from vestry.orchestrator.tools.analysis_workspace import make_analysis_tool_defs

    service = AnalysisWorkspaceService(
        tmp_path, execution_policy=AnalysisExecutionPolicy()
    )
    await service.initialize(resolve_native_analysis_sandbox())
    run = AttributionRun.open(run_id="progress", session_id="progress-session")
    definitions = make_analysis_tool_defs(service)

    async def persist(_snapshot):
        return ToolResultProofPersistenceResult(status="available", attempts=1)

    handlers = build_runtime_tool_handlers(
        custom_tool_handlers={tool.name: tool.handler for tool in definitions},
        tool_defs=definitions,
        attribution_run=run,
        intent_user_id="progress-user",
        source_snapshot_sink=persist,
        source_snapshot_tasks={},
        snapshot_user_id="progress-user",
    )
    arguments = {
        "cmd": """cat > "$VESTRY_RESULTS_PATH" <<'JSON'
{"values":[{"key":"target","kind":"simulation","value":"100","currency":"HKD"}]}
JSON"""
    }
    fingerprints, raw_outputs = [], []
    try:
        for index in range(2):
            call_id = f"execution-{index}"
            result = await handlers["analysis_exec"](arguments, call_id=call_id)
            assert result.succeeded, result.public_payload()
            raw = result.public_payload()
            raw_outputs.append(raw)
            projected = definitions[0].results.model_projector(raw)
            assert "execution_id" not in projected and "duration_ms" not in projected
            fingerprints.append(
                _tool_frontier_fingerprint(
                    [
                        SimpleNamespace(
                            call_id=call_id,
                            effective_tool_name="analysis_exec",
                            arguments=arguments,
                        )
                    ],
                    [
                        {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": json.dumps(projected),
                        }
                    ],
                    snapshot=run.freeze(),
                )
            )
        assert raw_outputs[0]["execution_id"] != raw_outputs[1]["execution_id"]
        assert (
            raw_outputs[0]["receipt"]["receipt_sha256"]
            != raw_outputs[1]["receipt"]["receipt_sha256"]
        )
        assert fingerprints[0] == fingerprints[1]
    finally:
        await service.aclose()
