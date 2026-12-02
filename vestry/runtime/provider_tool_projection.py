"""Canonical provider wire projections for Vestry tool declarations.

The execution snapshot and provider clients share this module so the shape
hashed before a request is exactly the shape later serialized on the wire.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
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


@dataclass(frozen=True, slots=True)
class PreparedProviderTools(Sequence[Mapping[str, Any]]):
    """One immutable advertised tool set and its already compiled wire view."""

    provider: str | None
    declarations: tuple[Mapping[str, Any], ...]
    projection: ProviderToolProjection
    gemini_vertex: bool = False
    schema_bytes: int = field(init=False)
    function_names: frozenset[str] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "schema_bytes",
            len(
                json.dumps(
                    self.projection.mutable_declarations(),
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
            ),
        )
        object.__setattr__(
            self, "function_names", _projected_function_names(self.projection)
        )

    @property
    def function_count(self) -> int:
        return len(self.function_names)

    def __len__(self) -> int:
        return len(self.declarations)

    def __getitem__(self, index: Any) -> Any:
        return self.declarations[index]


@dataclass(frozen=True, slots=True)
class ProviderToolPolicy:
    """Provider declarations plus Vestry-owned tool-selection semantics."""

    projection: ProviderToolProjection
    allowed_names: frozenset[str]
    requires_call: bool
    selection: Literal["auto", "none", "required", "specific"]
    required_name: str | None = None

    @property
    def declarations(self) -> tuple[Mapping[str, Any], ...]:
        return self.projection.declarations

    def mutable_declarations(self) -> list[dict[str, Any]]:
        return self.projection.mutable_declarations()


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


def _function_name_and_parameters(
    tool: Mapping[str, Any],
) -> tuple[str, Mapping[str, Any]]:
    name = tool.get("name")
    if not isinstance(name, str) or not name:
        raise TypeError("function tool declaration requires a non-empty name")
    parameters = tool.get("parameters")
    if not isinstance(parameters, Mapping) or parameters.get("type") != "object":
        raise TypeError(f"function tool {name!r} requires a JSON Schema object root")
    return name, parameters


def _openai_chat_declarations(
    tools: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    declarations: list[dict[str, Any]] = []
    for tool in tools:
        if tool.get("type") != "function":
            continue
        name, parameters = _function_name_and_parameters(tool)
        declarations.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": tool.get("description", "") or "",
                    "parameters": thaw_json_value(parameters),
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
            "deepseek_web_search",
        }:
            continue
        if tool_type == "function":
            _function_name_and_parameters(tool)
        thawed = thaw_json_value(tool)
        if not isinstance(thawed, dict):
            raise TypeError("provider tool declaration must be a JSON object")
        if tool_type == "function":
            thawed["strict"] = False
        projected.append(thawed)
        if tool_type == "deepseek_web_search":
            projected.append({"type": "deepseek_read_url"})
    return projected


def _gemini_projection(
    tools: tuple[Mapping[str, Any], ...],
    *,
    vertex: bool,
) -> list[dict[str, Any]]:
    projected = _gemini_declarations(tools)
    if vertex:
        for declaration in projected:
            if "google_search" in declaration:
                declaration["googleSearch"] = declaration.pop("google_search")
    return projected


def _freeze_declarations(
    declarations: Iterable[Mapping[str, Any]],
) -> tuple[Mapping[str, Any], ...]:
    frozen: list[Mapping[str, Any]] = []
    for declaration in declarations:
        value = freeze_json_value(declaration)
        if not isinstance(value, Mapping):
            raise TypeError("provider tool declaration must be a JSON object")
        frozen.append(value)
    return tuple(frozen)


def _strict_schema_compatible(schema: object) -> bool:
    """Do not alter optional/default/free-form argument semantics to force strict."""
    if not isinstance(schema, Mapping):
        return True
    if schema.get("type") == "object":
        properties = schema.get("properties", {})
        if schema.get("additionalProperties") is not False:
            return False
        if set(schema.get("required", ())) != set(properties):
            return False
    for key, value in schema.items():
        if key in {"properties", "$defs", "definitions"} and isinstance(value, Mapping):
            if not all(_strict_schema_compatible(child) for child in value.values()):
                return False
        elif key in {"items", "anyOf", "oneOf", "allOf"}:
            children = value if isinstance(value, (list, tuple)) else (value,)
            if not all(_strict_schema_compatible(child) for child in children):
                return False
    return True


def _openai_responses_declarations(
    tools: Iterable[Mapping[str, Any]],
    *,
    subscription: bool,
) -> list[dict[str, Any]]:
    functions: list[dict[str, Any]] = []
    native: list[dict[str, Any]] = []
    for tool in tools:
        item = thaw_json_value(tool)
        if item.get("type") == "namespace":
            if item.get("name") != "vestry":
                raise ValueError("Unsupported OpenAI function namespace")
            nested = _openai_responses_declarations(
                item.get("tools", ()), subscription=False
            )
            functions.extend(nested)
        elif item.get("type") == "function":
            _function_name_and_parameters(item)
            if "strict" not in item:
                item["strict"] = _strict_schema_compatible(item["parameters"])
            functions.append(item)
        elif item.get("type") == "web_search":
            native.append(item)
        else:
            raise ValueError(f"Unsupported Vestry OpenAI tool: {item.get('type')}")
    if subscription and functions:
        return [
            *native,
            {
                "type": "namespace",
                "name": "vestry",
                "description": "Vestry tools",
                "tools": functions,
            },
        ]
    return [*native, *functions]


def project_provider_tools(
    provider: str | None,
    tools: Iterable[Mapping[str, Any]],
    *,
    gemini_vertex: bool = False,
) -> ProviderToolProjection:
    """Return the exact provider request declarations for one tool snapshot."""

    if (
        isinstance(tools, PreparedProviderTools)
        and tools.provider == provider
        and tools.gemini_vertex == gemini_vertex
    ):
        return tools.projection

    materialized = tuple(tools)
    if provider in {"openai", "chatgpt"}:
        wire_format = "responses"
        projected = _openai_responses_declarations(
            materialized, subscription=provider == "chatgpt"
        )
    elif provider in {"glm", "qwen"}:
        wire_format: ProviderToolWireFormat = "openai_chat"
        projected = _openai_chat_declarations(materialized)
        if provider == "glm" and any(
            tool.get("type") == "web_search" for tool in materialized
        ):
            projected.append(
                {
                    "type": "web_search",
                    "web_search": {"enable": True, "search_result": True},
                }
            )
    elif provider == "deepseek":
        wire_format = "responses"
        projected = _deepseek_responses_declarations(materialized)
    elif provider == "gemini":
        wire_format = "gemini"
        projected = _gemini_projection(materialized, vertex=gemini_vertex)
    else:
        wire_format = "responses"
        projected = []
        for tool in materialized:
            thawed = thaw_json_value(tool)
            if not isinstance(thawed, dict):
                raise TypeError("provider tool declaration must be a JSON object")
            projected.append(thawed)

    return ProviderToolProjection(wire_format, _freeze_declarations(projected))


def _responses_function_names(
    declarations: Iterable[Mapping[str, Any]],
) -> set[str]:
    declarations = tuple(declarations)
    names = {
        name
        for declaration in declarations
        if declaration.get("type") == "function"
        and isinstance(name := declaration.get("name"), str)
    }
    for declaration in declarations:
        if declaration.get("type") == "namespace":
            names.update(_responses_function_names(declaration.get("tools", ())))
    return names


def _openai_chat_function_names(
    declarations: Iterable[Mapping[str, Any]],
) -> set[str]:
    names: set[str] = set()
    for declaration in declarations:
        function = declaration.get("function")
        if not isinstance(function, Mapping):
            continue
        name = function.get("name")
        if isinstance(name, str):
            names.add(name)
    return names


def _gemini_function_names(
    declarations: Iterable[Mapping[str, Any]],
) -> set[str]:
    names: set[str] = set()
    for declaration in declarations:
        functions = declaration.get("functionDeclarations")
        if not isinstance(functions, (list, tuple)):
            continue
        for function in functions:
            if not isinstance(function, Mapping):
                continue
            name = function.get("name")
            if isinstance(name, str):
                names.add(name)
    return names


def _projected_function_names(
    projection: ProviderToolProjection,
) -> frozenset[str]:
    if projection.wire_format == "responses":
        names = _responses_function_names(projection.declarations)
    elif projection.wire_format == "openai_chat":
        names = _openai_chat_function_names(projection.declarations)
    else:
        names = _gemini_function_names(projection.declarations)
    return frozenset(names)


def _normalize_tool_choice(tool_choice: Any | None) -> str | None:
    if tool_choice is None or isinstance(tool_choice, Mapping):
        return None
    if not isinstance(tool_choice, str):
        raise ValueError(f"Unsupported tool choice: {tool_choice!r}")
    normalized = tool_choice.strip().lower()
    if normalized not in {"auto", "none", "required"}:
        raise ValueError(f"Unsupported tool choice: {tool_choice!r}")
    return normalized


def _specific_function_name(tool_choice: Any | None) -> str | None:
    if not isinstance(tool_choice, Mapping):
        return None
    raw_name = tool_choice.get("name")
    if tool_choice.get("type") != "function" or not isinstance(raw_name, str):
        raise ValueError("Specific tool choice must use the canonical function shape")
    name = raw_name.strip()
    if not name:
        raise ValueError("Specific tool choice requires a function name")
    return name


def _has_native_required_candidate(
    provider: str | None,
    projection: ProviderToolProjection,
    *,
    required_name: str | None,
) -> bool:
    return (
        provider == "deepseek"
        and required_name is None
        and any(
            declaration.get("type") in {"web_search", "deepseek_web_search"}
            for declaration in projection.declarations
        )
    )


def _specific_glm_projection(
    provider: str | None,
    tools: tuple[Mapping[str, Any], ...],
    *,
    required_name: str | None,
    gemini_vertex: bool,
) -> ProviderToolProjection | None:
    if provider != "glm" or required_name is None:
        return None
    return project_provider_tools(
        provider,
        (
            tool
            for tool in tools
            if tool.get("type") == "function" and tool.get("name") == required_name
        ),
        gemini_vertex=gemini_vertex,
    )


def resolve_provider_tool_policy(
    provider: str | None,
    tools: Iterable[Mapping[str, Any]],
    tool_choice: Any | None,
    *,
    gemini_vertex: bool = False,
) -> ProviderToolPolicy:
    """Resolve canonical none/auto/required/specific-function semantics."""

    materialized_tools = (
        tools if isinstance(tools, PreparedProviderTools) else tuple(tools)
    )
    normalized_choice = _normalize_tool_choice(tool_choice)

    if normalized_choice == "none":
        projection = project_provider_tools(
            provider,
            materialized_tools if provider in {"deepseek", "qwen"} else (),
            gemini_vertex=gemini_vertex,
        )
        return ProviderToolPolicy(
            projection,
            frozenset(),
            False,
            selection="none",
        )

    projection = project_provider_tools(
        provider,
        materialized_tools,
        gemini_vertex=gemini_vertex,
    )
    projected_names = (
        materialized_tools.function_names
        if isinstance(materialized_tools, PreparedProviderTools)
        and projection is materialized_tools.projection
        else _projected_function_names(projection)
    )

    required_name = _specific_function_name(tool_choice)

    allowed_names = (
        frozenset({required_name}) if required_name is not None else projected_names
    )
    requires_call = normalized_choice == "required" or required_name is not None
    has_native_required_candidate = _has_native_required_candidate(
        provider,
        projection,
        required_name=required_name,
    )
    if (
        requires_call
        and not allowed_names.intersection(projected_names)
        and not has_native_required_candidate
    ):
        raise ValueError("Required tool choice has no declared tool")
    glm_projection = _specific_glm_projection(
        provider,
        materialized_tools,
        required_name=required_name,
        gemini_vertex=gemini_vertex,
    )
    if glm_projection is not None:
        projection = glm_projection
    selection: Literal["auto", "required", "specific"]
    if required_name is not None:
        selection = "specific"
    elif normalized_choice == "required":
        selection = "required"
    else:
        selection = "auto"
    return ProviderToolPolicy(
        projection,
        allowed_names,
        requires_call,
        selection=selection,
        required_name=required_name,
    )


__all__ = [
    "PreparedProviderTools",
    "ProviderToolPolicy",
    "ProviderToolProjection",
    "project_provider_tools",
    "requires_gemini_json_schema",
    "resolve_provider_tool_policy",
    "sanitize_gemini_schema",
]
