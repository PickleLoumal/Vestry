from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError

from vestry.orchestrator.tool_contract import ToolDef, render_json_path
from vestry.orchestrator.tool_pool import (
    ToolExecutionSnapshot,
    ToolRegistry,
    is_tool_admitted,
)
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.runtime.json_types import thaw_json_value

USE_TOOL_NAME = "use_tool"
_DISCOVERY_GRANT_SOURCES = frozenset({"exact", "browse", "bm25"})


def _normalize_schema_encoded_structures(
    value: Any,
    schema: Mapping[str, Any],
) -> Any:
    """Decode one extra JSON serialization only for schema-declared structures."""

    expected_type = schema.get("type")
    expected_python_type: type[dict[Any, Any]] | type[list[Any]] | None = None
    if expected_type == "object":
        expected_python_type = dict
    elif expected_type == "array":
        expected_python_type = list

    if isinstance(value, str) and expected_python_type is not None:
        try:
            decoded = json.loads(value)
        except json.JSONDecodeError:
            decoded = None
        if isinstance(decoded, expected_python_type):
            value = decoded

    if expected_type == "object" and isinstance(value, Mapping):
        properties = schema.get("properties")
        additional = schema.get("additionalProperties")
        normalized = dict(value)
        if isinstance(properties, Mapping):
            for property_name, property_schema in properties.items():
                if property_name in normalized and isinstance(property_schema, Mapping):
                    normalized[property_name] = _normalize_schema_encoded_structures(
                        normalized[property_name],
                        property_schema,
                    )
        if isinstance(additional, Mapping):
            known = set(properties) if isinstance(properties, Mapping) else set()
            for property_name, item in list(normalized.items()):
                if property_name not in known:
                    normalized[property_name] = _normalize_schema_encoded_structures(
                        item,
                        additional,
                    )
        elif not isinstance(properties, Mapping):
            return dict(value)
        return normalized

    if expected_type == "array" and isinstance(value, list):
        item_schema = schema.get("items")
        if not isinstance(item_schema, Mapping):
            return value
        return [
            _normalize_schema_encoded_structures(item, item_schema) for item in value
        ]

    return value


def _schema_error_location(error: JsonSchemaValidationError) -> tuple[Any, ...]:
    """Locate the authored field owned by a JSON Schema validation failure."""

    location = list(error.absolute_path)
    if error.validator == "required" and isinstance(error.instance, Mapping):
        required = error.validator_value
        if isinstance(required, list):
            missing = [str(field) for field in required if field not in error.instance]
            if missing:
                location.append(missing[0])
    elif error.validator == "additionalProperties" and isinstance(
        error.instance, Mapping
    ):
        properties = error.schema.get("properties")
        declared = set(properties) if isinstance(properties, Mapping) else set()
        pattern_properties = error.schema.get("patternProperties")
        patterns = (
            tuple(str(pattern) for pattern in pattern_properties)
            if isinstance(pattern_properties, Mapping)
            else ()
        )
        undeclared = sorted(
            str(field)
            for field in error.instance
            if field not in declared
            and not any(re.search(pattern, str(field)) for pattern in patterns)
        )
        if undeclared:
            location.append(undeclared[0])
    return tuple(location)


def _schema_error_path(error: JsonSchemaValidationError) -> str:
    """Return the exact value-free JSON path for a provider argument error."""

    return render_json_path(_schema_error_location(error))


def _matching_discriminated_union_errors(
    error: JsonSchemaValidationError,
) -> list[JsonSchemaValidationError] | None:
    if error.validator not in {"anyOf", "oneOf"} or not isinstance(
        error.instance, Mapping
    ):
        return None
    branches = error.validator_value
    enum_fields = {
        name
        for branch in branches
        for name, schema in branch.get("properties", {}).items()
        if isinstance(schema, Mapping) and schema.get("enum")
    }
    if not enum_fields:
        return None

    def score(branch: Mapping[str, Any]) -> tuple[int, int, int]:
        properties = branch.get("properties", {})
        choices = {
            name: properties.get(name, {}).get("enum")
            for name in enum_fields
            if name in error.instance
        }
        matches = sum(
            values is not None and error.instance[name] in values
            for name, values in choices.items()
        )
        return (
            len(choices) - matches,
            -matches,
            -len(properties.keys() & error.instance.keys()),
        )

    scores = [score(branch) for branch in branches]
    best = min(scores)
    return [
        child
        for child in error.context
        if child.relative_schema_path and scores[child.relative_schema_path[0]] == best
    ]


def _most_actionable_schema_error(
    errors: list[JsonSchemaValidationError],
) -> JsonSchemaValidationError:
    """Select the authored branch and report its concrete field constraint."""
    leaves: list[JsonSchemaValidationError] = []

    def collect(candidate: JsonSchemaValidationError) -> None:
        if candidate.context:
            matching = _matching_discriminated_union_errors(candidate)
            for child in candidate.context if matching is None else matching:
                collect(child)
        else:
            leaves.append(candidate)

    for error in errors:
        collect(error)
    return (
        min(
            leaves,
            key=lambda candidate: (
                # A nullable branch's type failure does not explain what is wrong
                # with a value that matched the other branch's type.
                candidate.validator == "type",
                {"additionalProperties": 0, "enum": 0, "required": 1}.get(
                    str(candidate.validator), 2
                ),
                -len(candidate.absolute_path),
                len(candidate.absolute_schema_path),
            ),
        )
        if leaves
        else errors[0]
    )


def _schema_error_summary(
    *,
    tool_ref: str,
    error: JsonSchemaValidationError,
) -> str:
    """Describe a schema mismatch without echoing model-authored values."""

    path = _schema_error_path(error)
    validator = str(error.validator or "schema")
    if validator == "type":
        expected = error.validator_value
        if isinstance(expected, list):
            expected_text = " or ".join(str(item) for item in expected)
        else:
            expected_text = str(expected)
        reason = f"expected type {expected_text}"
    elif validator == "required":
        required = error.validator_value
        instance = error.instance
        missing = (
            [
                str(field)
                for field in required
                if isinstance(instance, Mapping) and field not in instance
            ]
            if isinstance(required, list)
            else []
        )
        reason = (
            f"missing required field {missing[0]!r}"
            if missing
            else "a required field is missing"
        )
    elif validator == "additionalProperties":
        reason = "contains undeclared fields"
    elif validator == "enum":
        reason = "expected one of " + json.dumps(
            error.validator_value, ensure_ascii=False
        )
    else:
        reason = f"violates the declared {validator!r} constraint"
    return (
        f"Arguments for {tool_ref} do not satisfy the declared schema at "
        f"{path}: {reason}. Revise that field and retry."
    )


class ToolInvocationResolutionError(ValueError):
    def __init__(
        self, code: str, message: str, *, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}

    def to_output(self) -> dict[str, Any]:
        return {
            "error": True,
            "retryable": True,
            "kind": "tool_invocation_resolution_error",
            "code": self.code,
            "summary": str(self),
            **self.details,
        }


@dataclass(frozen=True, slots=True)
class EffectiveToolCall:
    call_id: str
    wire_tool_name: str
    effective_tool_name: str
    tool_ref: str
    arguments: dict[str, Any]
    tool_def: ToolDef
    discovery_provenance: dict[str, Any] | None = None


def validate_tool_arguments(
    tool_def: ToolDef,
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    """Normalize and validate arguments against the canonical ToolDef schema."""

    schema = thaw_json_value(
        tool_def.input_schema or {"type": "object", "properties": {}}
    )
    if not isinstance(schema, dict):
        raise TypeError("tool input schema must be a JSON object")
    normalized = _normalize_schema_encoded_structures(dict(arguments), schema)
    errors = sorted(
        Draft202012Validator(schema).iter_errors(normalized),
        key=lambda item: list(item.path),
    )
    if errors:
        first_error = _most_actionable_schema_error(errors)
        raise ToolInvocationResolutionError(
            "schema_validation_failed",
            _schema_error_summary(
                tool_ref=tool_def.tool_ref,
                error=first_error,
            ),
            details={
                "tool_ref": tool_def.tool_ref,
                "validation_path": _schema_error_path(first_error),
                "validation_keyword": str(first_error.validator or "schema"),
            },
        )
    if not isinstance(normalized, dict):
        raise ToolInvocationResolutionError(
            "invalid_arguments_envelope",
            f"Arguments for {tool_def.tool_ref} must be a JSON object.",
            details={"tool_ref": tool_def.tool_ref},
        )
    return normalized


def validated_discovery_grant(
    *,
    raw_grant: Mapping[str, Any],
    registry: ToolRegistry,
    discovered_at_turn: int,
) -> DiscoveredCapability | None:
    """Retain discovery while the individual searchable tool contract is valid."""

    try:
        tool_ref = str(raw_grant["tool_ref"])
        schema_digest = str(raw_grant["schema_digest"])
        catalog_revision = str(raw_grant["catalog_revision"])
        source = str(raw_grant["source"])
    except (KeyError, TypeError, ValueError):
        return None
    tool_def = registry.resolve_ref(tool_ref)
    if (
        discovered_at_turn < 0
        or tool_def is None
        or tool_def.catalog.exposure != "searchable"
        or tool_ref != tool_def.tool_ref
        or schema_digest != tool_def.schema_digest
        or not catalog_revision
        or source not in _DISCOVERY_GRANT_SOURCES
    ):
        return None
    return DiscoveredCapability(
        tool_ref=tool_def.tool_ref,
        schema_digest=tool_def.schema_digest,
        catalog_revision=catalog_revision,
        discovered_at_turn=discovered_at_turn,
        source=source,
    )


def reconcile_discovery_grants(
    *,
    runtime_state: ToolRuntimeState,
    registry: ToolRegistry,
) -> tuple[DiscoveredCapability, ...]:
    """Keep session discoveries whose tool version and schema remain valid."""

    validated: list[DiscoveredCapability] = []
    for grant in runtime_state.discovered_capabilities.values():
        current = validated_discovery_grant(
            raw_grant=grant.to_dict(),
            registry=registry,
            discovered_at_turn=grant.discovered_at_turn,
        )
        if current is not None:
            validated.append(current)
    runtime_state.replace_discovered_capabilities(validated)
    return tuple(validated)


def resolve_effective_tool_call(
    *,
    call_id: str,
    wire_tool_name: str,
    wire_arguments: dict[str, Any],
    snapshot: ToolExecutionSnapshot,
    runtime_state: ToolRuntimeState,
) -> EffectiveToolCall:
    registry = snapshot.registry
    resolved_request = snapshot.request
    provenance: dict[str, Any] | None = None
    if wire_tool_name == USE_TOOL_NAME:
        tool_ref = wire_arguments.get("tool_ref")
        arguments = _normalize_schema_encoded_structures(
            wire_arguments.get("arguments"),
            {"type": "object"},
        )
        if not isinstance(tool_ref, str) or not tool_ref.strip():
            raise ToolInvocationResolutionError(
                "missing_tool_ref", "use_tool requires an exact tool_ref"
            )
        if not isinstance(arguments, dict):
            raise ToolInvocationResolutionError(
                "invalid_arguments_envelope", "use_tool arguments must be a JSON object"
            )
        # Prefer the versioned ref from tool_search. Also accept a bare
        # canonical/alias name for searchable capabilities so a model that
        # rediscovers the logical name after search does not fail closed as
        # "not in catalog" — discovery grant still keys off the versioned ref.
        tool_def = registry.resolve_ref(tool_ref)
        if tool_def is None:
            candidate = registry.get(tool_ref)
            if candidate is not None and candidate.catalog.exposure == "searchable":
                tool_def = candidate
        if tool_def is None:
            direct = registry.get(tool_ref.partition("@")[0])
            if direct is not None and direct.catalog.exposure == "direct":
                raise ToolInvocationResolutionError(
                    "call_directly",
                    f"Capability {direct.name!r} is direct; call its native tool name "
                    "with the supplied native schema. "
                    "Do not guess versioned references.",
                    details={"tool_ref": direct.tool_ref},
                )
            raise ToolInvocationResolutionError(
                "tool_unavailable",
                f"Capability {tool_ref!r} is not present in the current catalog.",
                details={
                    "tool_ref": tool_ref,
                    "catalog_revision": registry.catalog_revision,
                },
            )
        if tool_def.catalog.exposure != "searchable":
            raise ToolInvocationResolutionError(
                "call_directly",
                (
                    f"Capability {tool_def.name!r} is direct; call it by its "
                    "native tool name."
                ),
                details={"tool_ref": tool_def.tool_ref},
            )
        grant = runtime_state.capability_grant(tool_def.tool_ref)
        if grant is None:
            raise ToolInvocationResolutionError(
                "capability_not_discovered",
                (
                    f"Capability {tool_def.tool_ref!r} must be returned by "
                    "tool_search before use_tool can call it."
                ),
                details={"tool_ref": tool_def.tool_ref},
            )
        if grant.schema_digest != tool_def.schema_digest:
            raise ToolInvocationResolutionError(
                "schema_changed",
                (
                    f"Capability {tool_def.tool_ref!r} has an incompatible "
                    "schema revision; search again and reconstruct the arguments."
                ),
                details={
                    "tool_ref": tool_def.tool_ref,
                    "granted_schema_digest": grant.schema_digest,
                    "current_schema_digest": tool_def.schema_digest,
                    "input_schema": thaw_json_value(tool_def.input_schema),
                    "catalog_revision": registry.catalog_revision,
                },
            )
        provenance = grant.to_dict()
        tool_ref = tool_def.tool_ref
    else:
        tool_def = registry.get(wire_tool_name)
        if tool_def is None:
            raise ToolInvocationResolutionError(
                "unknown_tool", f"Unknown tool {wire_tool_name!r}."
            )
        if tool_def.catalog.exposure == "searchable":
            raise ToolInvocationResolutionError(
                "search_required",
                (
                    f"Capability {tool_def.name!r} is searchable; discover it "
                    "with tool_search and call it through use_tool."
                ),
                details={"tool_ref": tool_def.tool_ref},
            )
        tool_ref = tool_def.tool_ref
        arguments = wire_arguments

    if tool_def.catalog.readiness != "ready":
        raise ToolInvocationResolutionError(
            "capability_not_ready",
            (
                f"Capability {tool_def.tool_ref!r} is currently "
                f"{tool_def.catalog.readiness}."
            ),
            details={
                "tool_ref": tool_def.tool_ref,
                "readiness": tool_def.catalog.readiness,
            },
        )
    if not tool_def.supports_provider(resolved_request.provider):
        raise ToolInvocationResolutionError(
            "provider_incompatible",
            (
                f"Capability {tool_def.tool_ref!r} is not compatible with "
                f"provider {resolved_request.provider!r}."
            ),
            details={
                "tool_ref": tool_def.tool_ref,
                "provider": resolved_request.provider,
            },
        )
    admitted = is_tool_admitted(tool_def, resolved_request)
    if (
        not admitted
        and wire_tool_name == USE_TOOL_NAME
        and provenance is not None
        and resolved_request.mode == "chat"
        and resolved_request.automation_id is None
    ):
        # A versioned discovery grant is the bounded Chat escape hatch promised
        # by tool_search/use_tool. Ignore only the explicit-name allowlist that
        # projected the current direct schemas; every other request policy
        # (disabled tools, native/internal exposure, provider support, and
        # tool-owned enablement) remains in force.
        admitted = is_tool_admitted(
            tool_def,
            resolved_request,
            ignore_enabled_name_allowlist=True,
        )
    if not admitted:
        raise ToolInvocationResolutionError(
            "capability_not_admitted",
            (
                f"Capability {tool_def.name!r} is outside this turn's "
                "durable admission snapshot."
            ),
            details={"tool_ref": tool_def.tool_ref},
        )
    arguments = validate_tool_arguments(tool_def, arguments)
    return EffectiveToolCall(
        call_id=call_id,
        wire_tool_name=wire_tool_name,
        effective_tool_name=tool_def.name,
        tool_ref=tool_def.tool_ref,
        arguments=dict(arguments),
        tool_def=tool_def,
        discovery_provenance=provenance,
    )


__all__ = [
    "USE_TOOL_NAME",
    "EffectiveToolCall",
    "ToolInvocationResolutionError",
    "reconcile_discovery_grants",
    "resolve_effective_tool_call",
    "validate_tool_arguments",
    "validated_discovery_grant",
]
