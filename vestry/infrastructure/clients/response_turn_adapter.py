"""Provider adapters for Vestry's canonical typed Responses input.

The orchestrator owns one lossless transcript shape.  Chat Completions and
Gemini are external Seams, so their lossy wire formats are encoded here rather
than leaking provider-specific history rules into ContextManager.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value != "" else None


def _json_object(value: object) -> dict[str, Any]:
    if not isinstance(value, str):
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _json_response(value: object) -> dict[str, Any]:
    if not isinstance(value, str):
        return {"result": value}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {"result": value}
    return parsed if isinstance(parsed, dict) else {"result": parsed}


def responses_input_to_openai_chat(
    items: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Encode canonical message/call/output items as Chat Completions messages."""

    messages: list[dict[str, Any]] = []
    pending_tool_calls: list[dict[str, Any]] = []

    def flush_tool_calls() -> None:
        if not pending_tool_calls:
            return
        messages.append(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": list(pending_tool_calls),
            }
        )
        pending_tool_calls.clear()

    for item in items:
        item_type = item.get("type")
        if item_type == "function_call":
            call_id = _text(item.get("call_id"))
            name = _text(item.get("name"))
            arguments = _text(item.get("arguments"))
            if call_id is None or name is None or arguments is None:
                continue
            pending_tool_calls.append(
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            )
            continue

        flush_tool_calls()
        if item_type == "function_call_output":
            call_id = _text(item.get("call_id"))
            output = item.get("output")
            if call_id is None:
                continue
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": (
                        output
                        if isinstance(output, str)
                        else json.dumps(output, ensure_ascii=False)
                    ),
                }
            )
            continue

        role = item.get("role")
        content = _text(item.get("content"))
        if role not in {"system", "user", "assistant", "tool"} or content is None:
            continue
        message: dict[str, Any] = {"role": role, "content": content}
        if role == "tool" and isinstance(item.get("tool_call_id"), str):
            message["tool_call_id"] = item["tool_call_id"]
        if role == "assistant" and isinstance(item.get("tool_calls"), list):
            message["tool_calls"] = item["tool_calls"]
        if role == "assistant" and isinstance(item.get("reasoning_content"), str):
            message["reasoning_content"] = item["reasoning_content"]
        messages.append(message)

    flush_tool_calls()
    return messages


def responses_input_to_gemini(
    items: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Encode canonical typed history as Gemini contents and system instruction."""

    system_texts: list[str] = []
    contents: list[dict[str, Any]] = []
    call_names: dict[str, str] = {}

    def append_part(role: str, part: dict[str, Any]) -> None:
        if contents and contents[-1].get("role") == role:
            parts = contents[-1].get("parts")
            if isinstance(parts, list):
                parts.append(part)
                return
        contents.append({"role": role, "parts": [part]})

    for item in items:
        item_type = item.get("type")
        if item_type == "function_call":
            call_id = _text(item.get("call_id"))
            name = _text(item.get("name"))
            if call_id is None or name is None:
                continue
            call_names[call_id] = name
            append_part(
                "model",
                {
                    "functionCall": {
                        "id": call_id,
                        "name": name,
                        "args": _json_object(item.get("arguments")),
                    }
                },
            )
            continue
        if item_type == "function_call_output":
            call_id = _text(item.get("call_id"))
            if call_id is None:
                continue
            append_part(
                "user",
                {
                    "functionResponse": {
                        "id": call_id,
                        "name": call_names.get(call_id, "unknown"),
                        "response": _json_response(item.get("output")),
                    }
                },
            )
            continue

        role = item.get("role")
        content = _text(item.get("content"))
        if content is None:
            continue
        if role == "system":
            system_texts.append(content)
        elif role == "user":
            append_part("user", {"text": content})
        elif role in {"assistant", "model"}:
            append_part("model", {"text": content})

    system_instruction = (
        {"parts": [{"text": "\n\n".join(system_texts)}]} if system_texts else None
    )
    return system_instruction, contents


__all__ = [
    "responses_input_to_gemini",
    "responses_input_to_openai_chat",
]
