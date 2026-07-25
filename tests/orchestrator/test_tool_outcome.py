from __future__ import annotations

import json
from datetime import date

from vestry.orchestrator.tool_outcome import ToolOutcomeAdapter
from vestry.orchestrator.tool_policy import PermissionDecision


def test_tool_outcome_adapter_normalizes_summary_evidence_and_model_output() -> None:
    output = {
        "summary": "  Fetched ledger rows  ",
        "evidence": [
            {"evidence_id": "ev-cash", "label": "Cash"},
            "ignored",
            {
                "evidence_id": "ev-burn",
                "label": "Burn",
                "value": date(2026, 5, 26),
            },
        ],
    }

    assert ToolOutcomeAdapter.summary("quant_tool", output) == "Fetched ledger rows"
    assert ToolOutcomeAdapter.evidence(output) == [
        {"evidence_id": "ev-cash", "label": "Cash"},
        {
            "evidence_id": "ev-burn",
            "label": "Burn",
            "value": date(2026, 5, 26),
        },
    ]

    model_output = ToolOutcomeAdapter.serialize_model_output(output)
    assert model_output == json.dumps(
        output,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    assert ToolOutcomeAdapter.function_call_output(
        call_id="call-1",
        output=output,
    ) == {
        "type": "function_call_output",
        "call_id": "call-1",
        "output": model_output,
    }


def test_tool_outcome_adapter_builds_permission_payloads() -> None:
    ask = PermissionDecision.ask(reason="Needs approval.", rule_id="rule-ask")
    deny = PermissionDecision.deny(reason="Denied.", rule_id="rule-deny")

    assert ToolOutcomeAdapter.permission_payload(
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
    assert ToolOutcomeAdapter.permission_payload(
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
