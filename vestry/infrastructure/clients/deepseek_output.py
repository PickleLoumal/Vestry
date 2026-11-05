"""Carry structured answers through DeepSeek's active tool-call grammar."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from vestry.infrastructure.clients.responses_types import AssistantMessagePhase

_RESPONSE_TOOL = "vestry_structured_response"


@dataclass
class StructuredResponseTransport:
    """Translate response-format calls into ordinary assistant message events."""

    item_ids: set[str] = field(default_factory=set)
    tool_turn: bool = False

    def phase(self, item_id: str) -> AssistantMessagePhase:
        if item_id in self.item_ids:
            return "final_answer"
        return "commentary" if self.tool_turn else None

    @classmethod
    def configure(cls, body: dict[str, Any]) -> StructuredResponseTransport | None:
        output_format = (body.get("text") or {}).get("format", {})
        if (
            not body.get("tools")
            or body.get("tool_choice", "auto") != "auto"
            or output_format.get("type") != "json_schema"
        ):
            return None
        body["tools"].append(
            {
                "type": "function",
                "name": _RESPONSE_TOOL,
                "description": (
                    "Return the completed answer using this response schema. "
                    "This submits the final response to the user."
                ),
                "parameters": output_format["schema"],
            }
        )
        body["instructions"] = "\n\n".join(
            part
            for part in (
                body.get("instructions"),
                f"Use {_RESPONSE_TOOL} to deliver the final response.",
            )
            if part
        )
        del body["text"]
        return cls()

    def item(self, item: Mapping[str, Any]) -> dict[str, Any]:
        if item.get("type") == "message":
            return {**item, "phase": self.phase(item["id"])}
        if item.get("type") != "function_call" or item.get("name") != _RESPONSE_TOOL:
            return dict(item)
        self.item_ids.add(item["id"])
        return {
            "type": "message",
            "id": item["id"],
            "role": "assistant",
            "phase": "final_answer",
            "status": item.get("status", "completed"),
            "content": [{"type": "output_text", "text": item.get("arguments", "")}],
        }

    def response(self, response: Mapping[str, Any]) -> dict[str, Any]:
        self.tool_turn = any(
            item.get("type") == "function_call" for item in response.get("output", [])
        )
        return {
            **response,
            "output": [self.item(item) for item in response.get("output", [])],
        }

    def event(self, event: Mapping[str, Any]) -> dict[str, Any]:
        result = dict(event)
        if isinstance(event.get("item"), Mapping):
            result["item"] = self.item(event["item"])
        if isinstance(event.get("response"), Mapping):
            result["response"] = self.response(event["response"])
        if event.get("item_id") in self.item_ids:
            if event.get("type") == "response.function_call_arguments.delta":
                result["type"] = "response.output_text.delta"
            elif event.get("type") == "response.function_call_arguments.done":
                result["type"] = "response.output_text.done"
                result["text"] = result.pop("arguments")
        return result
