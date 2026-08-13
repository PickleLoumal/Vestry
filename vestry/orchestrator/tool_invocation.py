from __future__ import annotations

import json
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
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
_FORMULA_EXTRA_CONTEXT_KEYS = frozenset(
    {
        "value",
        "evidence_ref",
        "dimension",
        "provenance",
        "start_date",
        "end_date",
        "day_count",
        "conversion",
    }
)


def _coerce_formula_number(value: Any) -> Any:
    """Accept exact decimal strings on formula input values only."""

    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return value
    try:
        parsed = Decimal(text)
    except (InvalidOperation, ValueError):
        return value
    if not parsed.is_finite():
        return value
    if parsed == parsed.to_integral_value():
        return int(parsed)
    converted = float(parsed)
    if not math.isfinite(converted) or (converted == 0.0 and parsed != 0):
        return value
    return converted


def _normalize_formula_tool_arguments(arguments: Mapping[str, Any]) -> dict[str, Any]:
    """Recover common LLM formula argument mistakes before schema validation.

    - Drop misplaced fields on `extra_context` entries (`unit`/`currency` belong
      on the formula row).
    - Coerce exact decimal strings on `value` so `"7403.00"` validates as a
      number without weakening global schema normalization.
    """

    normalized = dict(arguments)
    extra_context = normalized.get("extra_context")
    if not isinstance(extra_context, Mapping):
        return normalized
    cleaned: dict[str, Any] = {}
    for name, raw in extra_context.items():
        if not isinstance(raw, Mapping):
            cleaned[str(name)] = raw
            continue
        item = {
            key: value
            for key, value in raw.items()
            if key in _FORMULA_EXTRA_CONTEXT_KEYS
        }
        if "value" in item:
            item["value"] = _coerce_formula_number(item["value"])
        cleaned[str(name)] = item
    normalized["extra_context"] = cleaned
    return normalized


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
                if (
                    property_name in normalized
                    and isinstance(property_schema, Mapping)
                ):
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
            _normalize_schema_encoded_structures(item, item_schema)
            for item in value
        ]

    return value


def _schema_error_location(error: JsonSchemaValidationError) -> tuple[Any, ...]:
    """Locate the authored field owned by a JSON Schema validation failure."""

    location = list(error.absolute_path)
    if error.validator == "required" and isinstance(error.instance, Mapping):
        required = error.validator_value
        if isinstance(required, list):
            missing = [
                str(field) for field in required if field not in error.instance
            ]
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
    if not isinstance(branches, list):
        return None

    branch_properties = [
        branch.get("properties") if isinstance(branch, Mapping) else None
        for branch in branches
    ]
    enum_signatures: dict[str, set[tuple[Any, ...] | None]] = {}
    for properties in branch_properties:
        if not isinstance(properties, Mapping):
            continue
        for name, property_schema in properties.items():
            if not isinstance(property_schema, Mapping):
                continue
            choices = property_schema.get("enum")
            if isinstance(choices, list) and choices:
                enum_signatures.setdefault(str(name), set())
    for name, signatures in enum_signatures.items():
        for properties in branch_properties:
            property_schema = (
                properties.get(name) if isinstance(properties, Mapping) else None
            )
            choices = (
                property_schema.get("enum")
                if isinstance(property_schema, Mapping)
                else None
            )
            signatures.add(tuple(choices) if isinstance(choices, list) else None)

    discriminator_names = {
        name for name, signatures in enum_signatures.items() if len(signatures) > 1
    }
    if not discriminator_names:
        return None

    branch_scores: dict[int, tuple[int, int, int]] = {}
    for index, properties in enumerate(branch_properties):
        if not isinstance(properties, Mapping):
            continue
        matches = 0
        mismatches = 0
        authored_properties = 0
        for name in error.instance:
            if name in properties:
                authored_properties += 1
        for name in discriminator_names:
            if name not in error.instance:
                continue
            property_schema = properties.get(name)
            choices = (
                property_schema.get("enum")
                if isinstance(property_schema, Mapping)
                else None
            )
            if isinstance(choices, list) and error.instance[name] in choices:
                matches += 1
            else:
                mismatches += 1
        branch_scores[index] = (mismatches, matches, authored_properties)
    if not branch_scores:
        return None
    minimum_mismatches = min(score[0] for score in branch_scores.values())
    maximum_matches = max(
        score[1]
        for score in branch_scores.values()
        if score[0] == minimum_mismatches
    )
    maximum_authored_properties = max(
        score[2]
        for score in branch_scores.values()
        if score[0] == minimum_mismatches and score[1] == maximum_matches
    )
    matching_indices = {
        index
        for index, score in branch_scores.items()
        if score
        == (
            minimum_mismatches,
            maximum_matches,
            maximum_authored_properties,
        )
    }
    return [
        child
        for child in error.context
        if child.relative_schema_path
        and child.relative_schema_path[0] in matching_indices
    ]


def _most_actionable_schema_error(
    errors: list[JsonSchemaValidationError],
) -> JsonSchemaValidationError:
    """Select the concrete leaf behind a union/conditional schema failure."""

    leaves: list[JsonSchemaValidationError] = []

    def collect(candidate: JsonSchemaValidationError) -> None:
        if candidate.context:
            matching = _matching_discriminated_union_errors(candidate)
            if matching == []:
                leaves.append(candidate)
                return
            for child in matching if matching is not None else candidate.context:
                collect(child)
            return
        leaves.append(candidate)

    for error in errors:
        collect(error)
    if not leaves:
        return errors[0]

    validator_priority = {
        # An authored invalid/extra field is more actionable than a different
        # union branch's downstream missing field. Missing-field errors remain
        # first-class when no authored field violates the selected branches.
        "type": 0,
        "additionalProperties": 0,
        "enum": 0,
        "required": 1,
    }
    return min(
        leaves,
        key=lambda candidate: (
            validator_priority.get(str(candidate.validator), 4),
            -len(candidate.absolute_path),
        ),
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
        reason = "value is not one of the declared choices"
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
    if tool_def.name == "quant_eval_formula":
        normalized = _normalize_formula_tool_arguments(normalized)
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
    """Bind a model-loop discovery grant to the current searchable catalog."""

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
        or catalog_revision != registry.discovery_catalog_revision
        or source not in _DISCOVERY_GRANT_SOURCES
    ):
        return None
    return DiscoveredCapability(
        tool_ref=tool_def.tool_ref,
        schema_digest=tool_def.schema_digest,
        catalog_revision=registry.discovery_catalog_revision,
        discovered_at_turn=discovered_at_turn,
        source=source,
    )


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
            if (
                candidate is not None
                and candidate.catalog.exposure == "searchable"
            ):
                tool_def = candidate
        if tool_def is None:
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
        if grant.catalog_revision != registry.discovery_catalog_revision:
            raise ToolInvocationResolutionError(
                "catalog_changed",
                (
                    "The capability catalog changed after discovery; search again "
                    "before calling this capability."
                ),
                details={
                    "tool_ref": tool_def.tool_ref,
                    "granted_catalog_revision": grant.catalog_revision,
                    "current_catalog_revision": registry.discovery_catalog_revision,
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
    "resolve_effective_tool_call",
    "validate_tool_arguments",
    "validated_discovery_grant",
]
