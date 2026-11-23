from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JsonSchemaValidationError
from pydantic import ValidationError as PydanticValidationError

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
    discriminants = {
        name
        for branch in branches
        for name, schema in branch.get("properties", {}).items()
        if isinstance(schema, Mapping) and ("const" in schema or "enum" in schema)
    }
    if not discriminants:
        return None

    def matches(branch: Mapping[str, Any]) -> bool:
        properties = branch.get("properties", {})
        return all(
            Draft202012Validator(properties[name]).is_valid(error.instance[name])
            if name in error.instance
            else name not in branch.get("required", ())
            for name in discriminants
            if name in properties
        )

    selected = {index for index, branch in enumerate(branches) if matches(branch)}
    if not selected:
        return None
    return [
        child
        for child in error.context
        if child.relative_schema_path and child.relative_schema_path[0] in selected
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
                {"additionalProperties": 0, "enum": 0, "const": 0, "required": 1}.get(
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
        owner = render_json_path(tuple(error.absolute_path))
        fields = json.dumps(
            list(error.schema.get("properties", {})), ensure_ascii=False
        )
        reason = f"field is not declared; allowed fields on {owner} are {fields}"
    elif validator == "enum":
        reason = "expected one of " + json.dumps(
            error.validator_value, ensure_ascii=False
        )
    elif validator == "const":
        reason = "expected " + json.dumps(error.validator_value, ensure_ascii=False)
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
    """Normalize arguments, then validate with the tool's single input owner."""

    validator = tool_def.permissions.validate_input
    if validator is None and tool_def.runtime.input_validation == "preparation":
        return dict(arguments)
    schema = thaw_json_value(
        tool_def.input_schema or {"type": "object", "properties": {}}
    )
    if not isinstance(schema, dict):
        raise TypeError("tool input schema must be a JSON object")
    normalized = _normalize_schema_encoded_structures(dict(arguments), schema)
    if validator is not None:
        try:
            normalized = validator(normalized)
        except PydanticValidationError as exc:
            error = exc.errors(
                include_url=False, include_input=False, include_context=False
            )[0]
            path = render_json_path(error["loc"])
            keyword = error["type"]
            # A custom validator's message can interpolate private arguments.
            # Expose the field and constraint, never the authored input or ctx.
            reason = (
                "expected a date-time with an explicit timezone: use Z for UTC "
                "or an offset such as +08:00, for example "
                "2026-01-01T00:00:00+08:00. Preserve the intended timezone; "
                "do not assume UTC for a local date-time"
                if keyword == "timezone_aware"
                else f"violates the declared {keyword!r} constraint"
            )
            raise ToolInvocationResolutionError(
                "schema_validation_failed",
                f"Arguments for {tool_def.tool_ref} do not satisfy the declared "
                f"schema at {path}: {reason}. "
                "Revise that field and retry.",
                details={
                    "tool_ref": tool_def.tool_ref,
                    "validation_path": path,
                    "validation_keyword": keyword,
                },
            ) from None
    else:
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


def record_search_result(
    output: object,
    *,
    registry: ToolRegistry,
    runtime_state: ToolRuntimeState,
    provider_turn: int,
) -> None:
    """Activate the same contracts on live completion and durable replay."""
    if (
        not isinstance(output, dict)
        or output.get("catalog_revision") != registry.discovery_catalog_revision
    ):
        return
    grants = output.get("discovery_grants")
    if not isinstance(grants, list):
        return
    for raw in grants:
        if isinstance(raw, Mapping):
            grant = validated_discovery_grant(
                raw_grant=raw,
                registry=registry,
                discovered_at_turn=provider_turn,
            )
            if grant is not None:
                runtime_state.grant_capability(grant)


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
    advertised_names: frozenset[str] | None = None,
) -> EffectiveToolCall:
    registry = snapshot.registry
    resolved_request = snapshot.request
    provenance: dict[str, Any] | None = None
    tool_def = registry.get(wire_tool_name)
    if tool_def is None:
        raise ToolInvocationResolutionError(
            "unknown_tool", f"Unknown tool {wire_tool_name!r}."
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
    if not is_tool_admitted(
        tool_def,
        resolved_request,
        ignore_enabled_name_allowlist=(
            tool_def.catalog.exposure == "searchable"
            and resolved_request.mode == "chat"
            and resolved_request.automation_id is None
        ),
    ):
        if not tool_def.supports_provider(resolved_request.provider):
            raise ToolInvocationResolutionError(
                "provider_incompatible",
                f"Capability {tool_ref!r} is not compatible with "
                f"provider {resolved_request.provider!r}.",
                details={"tool_ref": tool_ref, "provider": resolved_request.provider},
            )
        raise ToolInvocationResolutionError(
            "capability_not_admitted",
            (
                f"Capability {tool_def.name!r} is outside this turn's "
                "durable admission snapshot."
            ),
            details={"tool_ref": tool_def.tool_ref},
        )
    if tool_def.catalog.exposure == "searchable":
        if advertised_names is None:
            advertised_names = snapshot.prepared_provider_tools(
                runtime_state.discovered_capabilities
            ).function_names
        grant = runtime_state.capability_grant(tool_ref)
        if tool_def.name not in advertised_names:
            action = "Reactivate" if grant else "Discover"
            raise ToolInvocationResolutionError(
                "search_required",
                f"{action} {tool_def.name!r} with tool_search before calling it.",
                details={"tool_ref": tool_ref},
            )
        provenance = grant.to_dict() if grant else None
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
    "EffectiveToolCall",
    "ToolInvocationResolutionError",
    "reconcile_discovery_grants",
    "resolve_effective_tool_call",
    "validate_tool_arguments",
    "validated_discovery_grant",
]
