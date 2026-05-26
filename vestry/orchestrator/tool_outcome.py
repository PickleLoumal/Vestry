from __future__ import annotations

import json
from typing import Any

from vestry.orchestrator.tool_policy import PermissionDecision


class ToolOutcomeAdapter:
    """Normalize tool outputs for scheduler, model, and runtime callers."""

    @staticmethod
    def summary(tool_name: str, output: Any) -> str:
        if isinstance(output, dict):
            summary = output.get("summary")
            if isinstance(summary, str) and summary.strip():
                return summary.strip()
        return f"Completed {tool_name}"

    @staticmethod
    def facts(output: Any) -> list[dict[str, Any]] | None:
        if not isinstance(output, dict):
            return None
        facts = output.get("facts")
        if not isinstance(facts, list):
            return None
        return [fact for fact in facts if isinstance(fact, dict)]

    @staticmethod
    def serialize_model_output(output: Any) -> str:
        return json.dumps(
            output,
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        )

    @staticmethod
    def function_call_output(
        *,
        call_id: str,
        output: Any,
    ) -> dict[str, Any]:
        return {
            "type": "function_call_output",
            "call_id": call_id,
            "output": ToolOutcomeAdapter.serialize_model_output(output),
        }

    @staticmethod
    def permission_payload(
        *,
        tool_name: str,
        decision: PermissionDecision,
    ) -> dict[str, Any]:
        status = "pending" if decision.decision == "ask" else "resolved"
        payload: dict[str, Any] = {
            "kind": "tool_permission",
            "tool_name": tool_name,
            "decision": decision.decision,
            "status": status,
        }
        if decision.reason:
            payload["reason"] = decision.reason
        if decision.rule_id:
            payload["matched_rule"] = decision.rule_id
        return payload


__all__ = ["ToolOutcomeAdapter"]
