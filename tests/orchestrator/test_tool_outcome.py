from __future__ import annotations

import json

import pytest

from vestry.orchestrator.tool_outcome import (
    ToolHandlerExecutionState,
    ToolOutcome,
    ToolOutcomeKind,
    ToolPublicationState,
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
        read_only=True,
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


def test_suppressed_write_preserves_canonical_evidence_and_execution_fact() -> None:
    outcome = ToolOutcome.succeeded_result(
        tool_name="write_tool",
        output={"summary": "Written", "evidence": [{"id": "ev-1"}]},
        read_only=False,
    ).suppress_publication(
        reason="Result publication was withheld by policy.",
        error_code="publication_policy_blocked",
    )

    assert outcome.kind is ToolOutcomeKind.PUBLICATION_SUPPRESSED
    assert outcome.execution_state is ToolHandlerExecutionState.COMPLETED
    assert outcome.side_effect_state is ToolSideEffectState.POSSIBLE
    assert outcome.publication_state is ToolPublicationState.SUPPRESSED
    assert outcome.response_action is ToolResponseAction.CONTINUE_WITHOUT_RESULT
    assert outcome.evidence() == [{"id": "ev-1"}]
    assert outcome.public_payload() == {
        "error": True,
        "kind": "tool_error",
        "error_code": "publication_policy_blocked",
        "tool_name": "write_tool",
        "summary": "Result publication was withheld by policy.",
    }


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


def test_preparation_failure_proves_handler_never_started() -> None:
    outcome = ToolOutcome.preparation_failed(
        tool_name="write_tool",
        error_type="PermissionMatcherError",
        error_code="permission_matcher_failed",
        summary="write_tool could not prepare its permission request.",
    )

    assert outcome.kind is ToolOutcomeKind.PREPARATION_FAILED
    assert outcome.execution_state is ToolHandlerExecutionState.NOT_STARTED
    assert outcome.side_effect_state is ToolSideEffectState.NONE
    assert outcome.handler_executed is False


def test_outcome_rejects_kind_execution_state_drift() -> None:
    with pytest.raises(ValueError, match="blocked cannot have execution state"):
        ToolOutcome(
            tool_name="write_tool",
            kind=ToolOutcomeKind.BLOCKED,
            execution_state=ToolHandlerExecutionState.STARTED,
            side_effect_state=ToolSideEffectState.UNCERTAIN,
            publication_state=ToolPublicationState.PUBLISHED,
            response_action=ToolResponseAction.CONTINUE_WITHOUT_RESULT,
            summary="Blocked.",
            error_code="tool_blocked",
        )


def test_durable_outcome_rejects_corrupt_typed_state() -> None:
    payload = ToolOutcome.succeeded_result(
        tool_name="read_tool",
        output={"value": 1},
        read_only=True,
    ).to_durable_payload()
    payload["outcome_kind"] = "blocked"

    with pytest.raises(ToolRuntimeFatalError, match="durable tool outcome is invalid"):
        ToolOutcome.from_durable_payload(payload)
