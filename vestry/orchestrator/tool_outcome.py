from __future__ import annotations

import hashlib
import json
from typing import Any

from vestry.attribution.anchors import proposal_anchor
from vestry.orchestrator.tool_contract import ToolDef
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
    def evidence(output: Any) -> list[dict[str, Any]] | None:
        if not isinstance(output, dict):
            return None
        evidence = output.get("evidence")
        if not isinstance(evidence, list):
            return None
        return [item for item in evidence if isinstance(item, dict)]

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

    @staticmethod
    def server_owned_answer_token(
        *,
        tool_def: ToolDef | None,
        output: Any,
    ) -> str | None:
        """Return a validated answer token owned by a structured interaction.

        Proposal tools already create the durable interaction and author the exact
        inline anchor consumed by the answer renderer.  Returning that token here
        lets the orchestration loop complete a proposal-only turn without asking a
        model to copy a server-owned identifier.  Any inconsistent payload fails
        closed and remains on the normal model-synthesis path.
        """

        if tool_def is None or tool_def.display.interaction_kind != "proposal":
            return None
        group_id = ToolOutcomeAdapter.server_owned_proposal_group_id(output)
        if group_id is None:
            return None
        return proposal_anchor(group_id)

    @staticmethod
    def server_owned_attributed_answer(output: Any) -> str | None:
        """Return a terminal answer only from a validated authoring result."""

        if (
            not isinstance(output, dict)
            or output.get("kind") != "attributed_answer_submission"
            or output.get("status") != "accepted"
        ):
            return None
        answer_markdown = output.get("answer_markdown")
        answer_sha256 = output.get("answer_sha256")
        if (
            not isinstance(answer_markdown, str)
            or not answer_markdown.strip()
            or not isinstance(answer_sha256, str)
        ):
            return None
        expected_hash = hashlib.sha256(answer_markdown.encode("utf-8")).hexdigest()
        return answer_markdown if answer_sha256 == expected_hash else None

    @staticmethod
    def server_owned_proposal_group_id(output: Any) -> str | None:
        """Return the proposal identity only from the complete render contract.

        A generic ``proposal`` or ``proposal_group`` field is data, not proof that
        an answer-body interaction exists.  The server-owned answer part and token
        must agree before finalization or model-loop closeout may rely on it.
        """

        if not isinstance(output, dict) or output.get("error") is True:
            return None
        answer_part = output.get("answer_part")
        proposal_group = output.get("proposal_group")
        answer_token = output.get("answer_token")
        if (
            not isinstance(answer_part, dict)
            or answer_part.get("type") != "proposal_ref"
            or not isinstance(proposal_group, dict)
            or not isinstance(answer_token, str)
        ):
            return None
        part_group_id = answer_part.get("group_id")
        proposal_group_id = proposal_group.get("group_id")
        if (
            not isinstance(part_group_id, str)
            or not part_group_id.strip()
            or proposal_group_id != part_group_id
        ):
            return None
        try:
            expected_token = proposal_anchor(part_group_id)
        except ValueError:
            return None
        if answer_token != expected_token:
            return None
        return part_group_id


__all__ = ["ToolOutcomeAdapter"]
