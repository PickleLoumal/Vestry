"""A repaired schema constraint is progress even if another constraint fails."""

import json
from types import SimpleNamespace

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
