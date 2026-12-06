"""Carry structured answers through DeepSeek's active tool-call grammar."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

_RESPONSE_TOOL = "vestry_structured_response"


@dataclass
class StructuredResponseTransport:
    """Translate response-format calls into ordinary assistant message events."""

    item_ids: set[str] = field(default_factory=set)

    @classmethod
    def configure(cls, body: dict[str, Any]) -> StructuredResponseTransport | None:
        output_format = (body.get("text") or {}).get("format", {})
        # Historical function calls remain in an answer-only continuation.
        # Keep its submission grammar while exposing zero business tools.
        answer_only = not body.get("tools") and any(
            isinstance(item, Mapping) and item.get("type") == "function_call"
            for item in body.get("input", [])
        )
        if output_format.get("type") != "json_schema" or not (
            answer_only or (body.get("tools") and body.get("tool_choice", "auto") == "auto")
        ):
            return None
        if answer_only:
            body["tools"] = []
            body["tool_choice"] = {"type": "function", "name": _RESPONSE_TOOL}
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
                "All research tools are closed for this submission. Use their existing results."
                if answer_only else None,
            )
            if part
        )
        del body["text"]
        return cls()

    def item(self, item: Mapping[str, Any]) -> dict[str, Any]:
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
