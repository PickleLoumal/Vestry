"""Provider adapters for Vestry's canonical typed Responses contract.

The orchestrator owns one lossless transcript shape. Provider wire formats are
external Seams, so their lossy input encoding and output reading live here
rather than leaking provider-specific rules into ``ContextAssembler`` or the
Vestry Loop.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
)


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value != "" else None


def _input_parts(content: Sequence[object]) -> list[Mapping[str, Any]]:
    """Keep the ordered, already-materialized user content across wire formats."""
    parts = []
    for part in content:
        if isinstance(part, Mapping):
            kind = part.get("type")
            if kind == "input_text" and isinstance(part.get("text"), str):
                parts.append(part)
                continue
            if kind == "input_image" and isinstance(part.get("image_url"), str):
                parts.append(part)
                continue
        # Silently skipping an image also discarded its accompanying question.
        # An unmaterialized image ref must return to its existing source owner.
        raise ValueError("Provider input requires text or materialized image parts")
    return parts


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


def _field(value: object, name: str) -> object:
    if isinstance(value, Mapping):
        return value.get(name)
    return getattr(value, name, None)


def extract_response_text(response: object) -> str:
    """Read visible assistant text from the canonical Responses shape.

    Provider adapters may expose plain mappings or typed SDK objects. The
    canonical nested output wins; ``output_text`` is accepted as the compact
    non-streaming projection used by some adapters and test doubles.
    """

    output = _field(response, "output")
    text_parts: list[str] = []
    if isinstance(output, Sequence) and not isinstance(output, (str, bytes, bytearray)):
        for item in output:
            if _field(item, "type") != "message":
                continue
            content = _field(item, "content")
            if not isinstance(content, Sequence) or isinstance(
                content, (str, bytes, bytearray)
            ):
                continue
            for part in content:
                if _field(part, "type") not in {"output_text", "refusal"}:
                    continue
                text = _field(
                    part, "refusal" if _field(part, "type") == "refusal" else "text"
                )
                if isinstance(text, str) and text:
                    text_parts.append(text)
    nested_text = "".join(text_parts).strip()
    if nested_text:
        return nested_text

    output_text = _field(response, "output_text")
    return output_text.strip() if isinstance(output_text, str) else ""


def extract_response_delta_text(event: object) -> str | None:
    """Read visible text from an identified assistant-message delta.

    Terminal message snapshots are deliberately excluded because replaying
    them would duplicate already-streamed text.
    """

    if isinstance(event, ResponseAssistantMessageDelta):
        return event.text
    return None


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
        if role == "developer":
            role = "system"
        raw_content = item.get("content")
        content: str | list[dict[str, Any]] | None
        if isinstance(raw_content, (list, tuple)):
            content = []
            for part in _input_parts(raw_content):
                if part["type"] == "input_text":
                    content.append({"type": "text", "text": part["text"]})
                else:
                    detail = part.get("detail", "high")
                    content.append(
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": part["image_url"],
                                "detail": "high" if detail == "original" else detail,
                            },
                        }
                    )
        else:
            content = _text(raw_content)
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
        if role == "developer":
            role = "system"
        raw_content = item.get("content")
        if isinstance(raw_content, (list, tuple)):
            for part in _input_parts(raw_content):
                if part["type"] == "input_text":
                    append_part("user", {"text": part["text"]})
                else:
                    url = part["image_url"]
                    header, separator, data = url.partition(";base64,")
                    if not header.startswith("data:image/") or not separator:
                        raise ValueError(
                            "Provider image must be a materialized data URL"
                        )
                    append_part(
                        "user",
                        {"inlineData": {"mimeType": header[5:], "data": data}},
                    )
            continue
        content = _text(raw_content)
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
    "extract_response_delta_text",
    "extract_response_text",
    "responses_input_to_gemini",
    "responses_input_to_openai_chat",
]
