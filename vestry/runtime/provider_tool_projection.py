"""Canonical provider wire projections for Vestry tool declarations.

The execution snapshot and provider clients share this module so the shape
hashed before a request is exactly the shape later serialized on the wire.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from vestry.runtime.json_types import freeze_json_value, thaw_json_value

ProviderToolWireFormat = Literal["responses", "openai_chat", "gemini"]


@dataclass(frozen=True, slots=True)
class ProviderToolProjection:
    wire_format: ProviderToolWireFormat
    declarations: tuple[Mapping[str, Any], ...]

    def mutable_declarations(self) -> list[dict[str, Any]]:
        declarations: list[dict[str, Any]] = []
        for declaration in self.declarations:
            thawed = thaw_json_value(declaration)
            if not isinstance(thawed, dict):
                raise TypeError("provider tool declaration must be a JSON object")
            declarations.append(thawed)
        return declarations


def sanitize_gemini_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Project JSON Schema into the subset accepted by Gemini Schema."""

    any_of = schema.get("anyOf")
    if isinstance(any_of, (list, tuple)):
        branches = [item for item in any_of if isinstance(item, Mapping)]
        null_branches = [item for item in branches if item.get("type") == "null"]
        value_branches = [item for item in branches if item.get("type") != "null"]
        if len(null_branches) == 1 and len(value_branches) == 1:
            projected = sanitize_gemini_schema(value_branches[0])
            projected["nullable"] = True
            for key, value in schema.items():
                if key != "anyOf" and key in {"description", "format"}:
                    projected[key] = thaw_json_value(value)
            return projected

    allowed = {
        "type",
        "description",
        "format",
        "nullable",
        "enum",
        "maxItems",
        "minItems",
        "properties",
        "required",
        "items",
        "anyOf",
    }
    projected: dict[str, Any] = {}
    for key, value in schema.items():
        if key not in allowed:
            continue
        if key == "properties" and isinstance(value, Mapping):
            projected[key] = {
                name: sanitize_gemini_schema(item)
                if isinstance(item, Mapping)
                else thaw_json_value(item)
                for name, item in value.items()
            }
        elif key == "anyOf" and isinstance(value, (list, tuple)):
            projected[key] = [
                sanitize_gemini_schema(item)
                for item in value
                if isinstance(item, Mapping)
            ]
        elif key == "items" and isinstance(value, Mapping):
            projected[key] = sanitize_gemini_schema(value)
        elif key == "enum" and isinstance(value, (list, tuple)):
            if all(isinstance(item, str) for item in value):
                projected[key] = list(value)
        elif key == "type" and isinstance(value, (list, tuple)):
            non_null = [item for item in value if item != "null"]
            if non_null:
                projected["type"] = non_null[0]
            if "null" in value:
                projected["nullable"] = True
        else:
            projected[key] = thaw_json_value(value)
    return projected


def requires_gemini_json_schema(schema: object) -> bool:
    if isinstance(schema, Mapping):
        if "$defs" in schema or "$ref" in schema:
            return True
        return any(requires_gemini_json_schema(value) for value in schema.values())
    if isinstance(schema, (list, tuple)):
        return any(requires_gemini_json_schema(value) for value in schema)
    return False


def _openai_chat_declarations(
    tools: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    declarations: list[dict[str, Any]] = []
    for tool in tools:
        if tool.get("type") != "function":
            continue
        name = tool.get("name")
        if not isinstance(name, str) or not name:
            continue
        parameters = tool.get("parameters")
        declarations.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool.get("description", "") or "",
                    "parameters": thaw_json_value(parameters)
                    if isinstance(parameters, Mapping)
                    else {"type": "object", "properties": {}},
                },
            }
        )
    return declarations


def _gemini_declarations(
    tools: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    functions: list[dict[str, Any]] = []
    projected: list[dict[str, Any]] = []
    for tool in tools:
        if tool.get("type") == "web_search":
            projected.append({"google_search": {}})
            continue
        if tool.get("type") != "function":
            continue
        declaration: dict[str, Any] = {
            "name": tool["name"],
            "description": tool.get("description", ""),
        }
        parameters = tool.get("parameters")
        if isinstance(parameters, Mapping) and parameters:
            if requires_gemini_json_schema(parameters):
                declaration["parametersJsonSchema"] = thaw_json_value(parameters)
            else:
                declaration["parameters"] = sanitize_gemini_schema(parameters)
        functions.append(declaration)
    if functions:
        projected.append({"functionDeclarations": functions})
    return projected


def _deepseek_responses_declarations(
    tools: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Project only native DeepSeek Responses tool capabilities."""

    projected: list[dict[str, Any]] = []
    for tool in tools:
        tool_type = tool.get("type")
        if tool_type not in {
            "function",
            "web_search",
            "web_search_2025_08_26",
        }:
            continue
        thawed = thaw_json_value(tool)
        if not isinstance(thawed, dict):
            raise TypeError("provider tool declaration must be a JSON object")
        projected.append(thawed)
    return projected


def project_provider_tools(
    provider: str | None,
    tools: Iterable[Mapping[str, Any]],
    *,
    gemini_vertex: bool = False,
) -> ProviderToolProjection:
    """Return the exact provider request declarations for one tool snapshot."""

    materialized = tuple(tools)
    if provider in {"glm", "qwen"}:
        wire_format: ProviderToolWireFormat = "openai_chat"
        projected = _openai_chat_declarations(materialized)
    elif provider == "deepseek":
        wire_format = "responses"
        projected = _deepseek_responses_declarations(materialized)
    elif provider == "gemini":
        wire_format = "gemini"
        projected = _gemini_declarations(materialized)
        if gemini_vertex:
            for declaration in projected:
                if "google_search" in declaration:
                    declaration["googleSearch"] = declaration.pop("google_search")
    else:
        wire_format = "responses"
        projected = []
        for tool in materialized:
            thawed = thaw_json_value(tool)
            if not isinstance(thawed, dict):
                raise TypeError("provider tool declaration must be a JSON object")
            projected.append(thawed)

    frozen: list[Mapping[str, Any]] = []
    for declaration in projected:
        value = freeze_json_value(declaration)
        if not isinstance(value, Mapping):
            raise TypeError("provider tool declaration must be a JSON object")
        frozen.append(value)
    return ProviderToolProjection(wire_format, tuple(frozen))


__all__ = [
    "ProviderToolProjection",
    "project_provider_tools",
    "requires_gemini_json_schema",
    "sanitize_gemini_schema",
]
