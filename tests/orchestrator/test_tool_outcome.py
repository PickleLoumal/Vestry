from __future__ import annotations

import json

import pytest

from vestry.orchestrator.tool_contract import ExecutionMode
from vestry.orchestrator.tool_outcome import (
    ToolHandlerExecutionState,
    ToolOutcome,
    ToolOutcomeKind,
    ToolResponseAction,
    ToolRuntimeFatalError,
    ToolSideEffectState,
    function_call_output,
    permission_payload,
    serialize_model_output,
)
from vestry.orchestrator.tool_policy import PermissionDecision


def test_tool_outcome_owns_execution_projection_and_durable_round_trip() -> None:
    output = {
        "summary": "  Fetched ledger rows  ",
        "evidence": [
            {"evidence_id": "ev-cash", "label": "Cash"},
            {"evidence_id": "ev-burn", "label": "Burn"},
        ],
    }

    outcome = ToolOutcome.succeeded_result(
        tool_name="quant_tool",
        output=output,
        execution_mode=ExecutionMode.READ,
    )

    assert outcome.summary == "Fetched ledger rows"
    assert outcome.execution_state is ToolHandlerExecutionState.COMPLETED
    assert outcome.side_effect_state is ToolSideEffectState.NONE
    assert outcome.evidence() == output["evidence"]
    assert ToolOutcome.from_durable_payload(outcome.to_durable_payload()) == outcome
    model_output = serialize_model_output(output)
    assert model_output == json.dumps(
        output,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    assert function_call_output(call_id="call-1", output=output) == {
        "type": "function_call_output",
        "call_id": "call-1",
        "output": model_output,
    }


def test_successful_write_always_publishes_canonical_evidence() -> None:
    outcome = ToolOutcome.succeeded_result(
        tool_name="write_tool",
        output={"summary": "Written", "evidence": [{"id": "ev-1"}]},
        execution_mode=ExecutionMode.EXTERNAL_WRITE,
    )

    assert outcome.kind is ToolOutcomeKind.SUCCEEDED
    assert outcome.execution_state is ToolHandlerExecutionState.COMPLETED
    assert outcome.side_effect_state is ToolSideEffectState.POSSIBLE
    assert outcome.response_action is ToolResponseAction.CONTINUE
    assert outcome.evidence() == [{"id": "ev-1"}]
    assert outcome.public_payload() == {
        "summary": "Written",
        "evidence": [{"id": "ev-1"}],
    }


def test_output_snapshot_is_lossless_and_independent_of_all_consumers() -> None:
    original = {
        "rows": [{"amount": "1200.50000000000001", "id": 2**64, "name": "餐饮"}],
        "evidence": [{"locator": "rows.0.amount", "inputs": ["source.0"]}],
    }
    expected = json.loads(json.dumps(original))
    outcome = ToolOutcome.succeeded_result(tool_name="read", output=original)
    original["rows"][0]["amount"] = "0"
    projected = outcome.public_payload()
    projected["rows"][0]["name"] = "changed"
    outcome.evidence()[0]["inputs"].clear()
    durable = outcome.to_durable_payload()
    restored = ToolOutcome.from_durable_payload(durable)
    durable["canonical_output"]["rows"].clear()

    assert restored == outcome
    assert outcome.canonical_payload() == expected
    assert restored.public_payload() == expected


def test_permission_payloads_remain_one_typed_pipeline_projection() -> None:
    ask = PermissionDecision.ask(reason="Needs approval.", rule_id="rule-ask")
    deny = PermissionDecision.deny(reason="Denied.", rule_id="rule-deny")

    assert permission_payload(
        tool_name="propose_transaction",
        decision=ask,
    ) == {
        "kind": "tool_permission",
        "tool_name": "propose_transaction",
        "decision": "ask",
        "status": "pending",
        "reason": "Needs approval.",
        "matched_rule": "rule-ask",
    }
    assert permission_payload(
        tool_name="propose_transaction",
        decision=deny,
    ) == {
        "kind": "tool_permission",
        "tool_name": "propose_transaction",
        "decision": "deny",
        "status": "resolved",
        "reason": "Denied.",
        "matched_rule": "rule-deny",
    }


def test_outcome_rejects_kind_execution_state_drift() -> None:
    with pytest.raises(ValueError, match="blocked cannot have execution state"):
        ToolOutcome(
            tool_name="write_tool",
            kind=ToolOutcomeKind.BLOCKED,
            execution_state=ToolHandlerExecutionState.STARTED,
            side_effect_state=ToolSideEffectState.UNCERTAIN,
            response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            summary="Blocked.",
            error_code="tool_blocked",
        )


def test_durable_outcome_rejects_corrupt_typed_state() -> None:
    payload = ToolOutcome.succeeded_result(
        tool_name="read_tool",
        output={"value": 1},
        execution_mode=ExecutionMode.READ,
    ).to_durable_payload()
    payload["outcome_kind"] = "blocked"

    with pytest.raises(ToolRuntimeFatalError, match="durable tool outcome is invalid"):
        ToolOutcome.from_durable_payload(payload)


def test_handler_outcome_must_match_declared_execution_mode() -> None:
    read_outcome = ToolOutcome.succeeded_result(
        tool_name="analysis_exec",
        output={"value": 1},
        execution_mode=ExecutionMode.READ,
    )

    with pytest.raises(
        ToolRuntimeFatalError,
        match="incompatible execution semantics",
    ):
        ToolOutcome.from_handler_output(
            tool_name="analysis_exec",
            output=read_outcome,
            execution_mode=ExecutionMode.WORKSPACE_WRITE,
        )
