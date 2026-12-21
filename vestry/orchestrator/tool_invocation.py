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
from vestry.orchestrator.tool_outcome import (
    ToolHandlerExecutionState,
    ToolOutcome,
    ToolOutcomeKind,
    ToolResponseAction,
    ToolSideEffectState,
)
from vestry.orchestrator.tool_pool import (
    ToolExecutionSnapshot,
    ToolRegistry,
    is_tool_admitted,
)
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.runtime.contracts import activity_description
from vestry.runtime.json_types import thaw_json_value

_SEARCH_GRANT_SOURCES = frozenset({"exact", "browse", "bm25"})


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


def _schema_error_locations(error: JsonSchemaValidationError) -> list[tuple[Any, ...]]:
    """Locate authored keys, including every missing or undeclared property."""
    location = tuple(error.absolute_path)
    if "propertyNames" in error.absolute_schema_path and isinstance(
        error.instance, str
    ):
        return [(*location, error.instance)]
    if error.validator == "required" and isinstance(error.instance, Mapping):
        return [
            (*location, key)
            for key in error.validator_value
            if key not in error.instance
        ]
    if error.validator == "additionalProperties" and isinstance(
        error.instance, Mapping
    ):
        declared = error.schema.get("properties", {})
        patterns = error.schema.get("patternProperties", {})
        extras = [
            (*location, key)
            for key in sorted(error.instance)
            if key not in declared and not any(re.search(p, key) for p in patterns)
        ]
        return extras or [location]
    return [location]


def _schema_issue(error: JsonSchemaValidationError, location) -> dict[str, str]:
    """Describe a schema mismatch without echoing model-authored values."""

    path = render_json_path(location)
    validator = str(error.validator or "schema")
    if validator == "type":
        expected = error.validator_value
        if isinstance(expected, list):
            expected_text = " or ".join(str(item) for item in expected)
        else:
            expected_text = str(expected)
        reason = f"expected type {expected_text}"
    elif validator == "required":
        reason = f"missing required field {location[-1]!r}"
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
    return {"path": path, "code": str(validator or "schema"), "message": reason}


def _union_issues(error: JsonSchemaValidationError):
    """Use the validator's actual branch failures, without validating inputs twice."""
    branches = {}
    for child in error.context:
        # A literal false schema admits no inputs and has no keyword path.
        if child.relative_schema_path:
            branches.setdefault(child.relative_schema_path[0], []).append(child)

    # Prefer a branch whose required keys are present. When no selector
    # was supplied, use the shape of the submitted arguments instead.
    compatible = [
        children
        for children in branches.values()
        if not any(c.validator == "type" and not c.relative_path for c in children)
    ]
    selected = [
        children
        for children in compatible
        if not any(c.validator == "required" and not c.relative_path for c in children)
    ]
    if selected:
        compatible = selected
    else:
        compatible = [
            children
            for children in compatible
            if not any("propertyNames" in c.relative_schema_path for c in children)
        ]
    if len(compatible) > 1:
        mismatches = [
            {
                tuple(c.absolute_path): c
                for c in children
                if c.validator in ("const", "enum") and len(c.relative_path) == 1
            }
            for children in compatible
        ]
        matching = [
            children
            for children, tags in zip(compatible, mismatches, strict=True)
            if not tags
        ]
        if matching:
            compatible = matching
        else:
            issues = []
            for path in sorted(
                set.intersection(*(set(tags) for tags in mismatches)),
                key=render_json_path,
            ):
                allowed = []
                for tags in mismatches:
                    constraint = tags[path]
                    values = constraint.validator_value
                    for value in (
                        [values] if constraint.validator == "const" else values
                    ):
                        if value not in allowed:
                            allowed.append(value)
                issues.append(
                    {
                        "path": render_json_path(path),
                        "code": "enum",
                        "message": "expected one of "
                        + json.dumps(allowed, ensure_ascii=False),
                    }
                )
            if issues:
                return issues
    alternatives = [_schema_issues(children) for children in compatible]
    if len(alternatives) == 1:
        return alternatives[0]
    if alternatives:
        # Only report repairs required by every remaining alternative.
        shared = []
        for issue in alternatives[0]:
            if all(issue in alternative for alternative in alternatives[1:]):
                shared.append(issue)
            elif issue["code"] == "additionalProperties" and all(
                any(
                    i["path"] == issue["path"] and i["code"] == issue["code"]
                    for i in alt
                )
                for alt in alternatives[1:]
            ):
                shared.append(
                    {
                        **issue,
                        "message": "field is not declared by any matching alternative",
                    }
                )
        if shared:
            return shared
    return [_schema_issue(error, tuple(error.absolute_path))]


def _schema_issues(errors):
    seen_constraints = set()
    issues = []
    for error in errors:
        # jsonschema emits one "required" error per missing sibling, owned
        # by the same keyword. Expand that keyword once per object.
        key = (tuple(error.absolute_path), tuple(error.absolute_schema_path))
        if key in seen_constraints:
            continue
        seen_constraints.add(key)
        if error.context and error.validator in ("anyOf", "oneOf"):
            issues.extend(_union_issues(error))
            continue
        issues.extend(
            _schema_issue(error, loc) for loc in _schema_error_locations(error)
        )
    return issues


class ToolInvocationResolutionError(ValueError):
    def __init__(
        self, code: str, message: str, *, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}

    @classmethod
    def invalid_schema(cls, tool_ref, issues):
        issues = list(
            {(i["path"], i["code"], i["message"]): i for i in issues}.values()
        )
        first = issues[0]
        summary = "; ".join(f"{i['path']}: {i['message']}" for i in issues)
        return cls(
            "schema_validation_failed",
            f"Arguments for {tool_ref} do not satisfy the declared schema "
            f"at {summary}. "
            + (
                "Revise that field and retry."
                if len(issues) == 1
                else "Revise these fields and retry."
            ),
            details={
                "tool_ref": tool_ref,
                "validation_path": first["path"],
                "validation_keyword": first["code"],
                **({"validation_issues": issues} if len(issues) > 1 else {}),
            },
        )

    def outcome(self, tool_name: str) -> ToolOutcome:
        if self.code in {
            "unknown_tool",
            "search_required",
            "capability_not_ready",
            "provider_incompatible",
            "capability_not_admitted",
        }:
            discover = self.code == "search_required"
            return ToolOutcome(
                tool_name=tool_name,
                kind=ToolOutcomeKind.BLOCKED,
                execution_state=ToolHandlerExecutionState.NOT_STARTED,
                side_effect_state=ToolSideEffectState.NONE,
                response_action=(
                    ToolResponseAction.DISCOVER
                    if discover
                    else ToolResponseAction.CONTINUE_WITHOUT_RESULT
                ),
                error_code=self.code,
                summary=str(self),
                details=self.details,
            )
        return ToolOutcome.input_rejected(
            tool_name=tool_name,
            summary=str(self),
            details={
                "retryable": True,
                "recovery": {"code": self.code, **self.details},
            },
        )


@dataclass(frozen=True, slots=True)
class EffectiveToolCall:
    call_id: str
    wire_tool_name: str
    effective_tool_name: str
    tool_ref: str
    arguments: dict[str, Any]
    tool_def: ToolDef
    discovery_provenance: dict[str, Any] | None = None
    activity_title: str | None = None


def validate_tool_arguments(
    tool_def: ToolDef,
    arguments: Mapping[str, Any],
) -> dict[str, Any]:
    """Normalize arguments, then validate with the tool's single input owner."""

    if tool_def.display.model_activity_title and "activity_title" in arguments:
        arguments = {k: v for k, v in arguments.items() if k != "activity_title"}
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
            issues = [
                {
                    "path": render_json_path(error["loc"]),
                    "code": error["type"],
                    "message": (
                        "expected a date-time with an explicit timezone: use Z for UTC "
                        "or an offset such as +08:00, for example "
                        "2026-01-01T00:00:00+08:00. Preserve the intended timezone; "
                        "do not assume UTC for a local date-time"
                        if error["type"] == "timezone_aware"
                        else f"violates the declared {error['type']!r} constraint"
                    ),
                }
                for error in exc.errors(
                    include_url=False, include_input=False, include_context=False
                )
            ]
            raise ToolInvocationResolutionError.invalid_schema(
                tool_def.tool_ref, issues
            ) from None
    else:
        issues = _schema_issues(Draft202012Validator(schema).iter_errors(normalized))
        if issues:
            raise ToolInvocationResolutionError.invalid_schema(
                tool_def.tool_ref, issues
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
        or (source != "skill" and source not in _SEARCH_GRANT_SOURCES)
    ):
        return None
    return DiscoveredCapability(
        tool_ref=tool_def.tool_ref,
        schema_digest=tool_def.schema_digest,
        catalog_revision=catalog_revision,
        discovered_at_turn=discovered_at_turn,
        source=source,
    )


def record_skill_dependencies(
    skill_id: str,
    *,
    version: str,
    snapshot: ToolExecutionSnapshot,
    runtime_state: ToolRuntimeState,
    provider_turn: int,
    restore: bool = False,
) -> None:
    from vestry.runtime.skills.context import get_skill_invocation_context
    from vestry.runtime.skills.registry import get_skill_registry
    from vestry.runtime.skills.visibility import skill_is_visible

    skills = get_skill_registry()
    manifest = skills.get(skill_id)
    context = get_skill_invocation_context()
    if (
        manifest is None
        or manifest.version != version
        or not skills.is_available(skill_id)
        or not skill_is_visible(
            manifest, allowed_skill_ids=context.allowed_skill_ids if context else None
        )
    ):
        return
    for name in manifest.allowed_tools:
        tool = snapshot.registry.get(name)
        if tool is None or tool.catalog.exposure != "searchable":
            continue
        if not is_tool_admitted(tool, snapshot.request):
            continue
        if restore and runtime_state.capability_grant(tool.tool_ref) is not None:
            continue
        runtime_state.grant_capability(
            DiscoveredCapability(
                tool_ref=tool.tool_ref,
                schema_digest=tool.schema_digest,
                catalog_revision=snapshot.registry.discovery_catalog_revision,
                discovered_at_turn=provider_turn,
                source="skill",
            )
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
            if grant is not None and grant.source in _SEARCH_GRANT_SOURCES:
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
    advertised_names: frozenset[str],
) -> EffectiveToolCall:
    registry = snapshot.registry
    resolved_request = snapshot.request
    tool_def = registry.get(wire_tool_name)
    if tool_def is None:
        raise ToolInvocationResolutionError(
            "unknown_tool", f"Unknown tool {wire_tool_name!r}. Use an advertised tool."
        )
    tool_ref = tool_def.tool_ref
    arguments = wire_arguments
    if not is_tool_admitted(tool_def, resolved_request):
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
    grant = (
        runtime_state.capability_grant(tool_ref)
        if tool_def.catalog.exposure == "searchable"
        else None
    )
    if tool_def.name not in advertised_names:
        if (
            tool_def.catalog.exposure == "searchable"
            and "tool_search" in advertised_names
        ):
            action = "Reactivate" if grant else "Discover"
            raise ToolInvocationResolutionError(
                "search_required",
                f"{action} {tool_def.name!r} with tool_search before calling it.",
                details={"tool_ref": tool_ref},
            )
        raise ToolInvocationResolutionError(
            "capability_not_admitted",
            f"{tool_def.name!r} is unavailable in this turn. Use an advertised tool.",
            details={"tool_ref": tool_ref},
        )
    title = None
    if tool_def.display.model_activity_title:
        try:
            title = activity_description.validate_python(arguments.get("activity_title"))
        except PydanticValidationError as exc:
            error = exc.errors(include_input=False, include_url=False)[0]
            raise ToolInvocationResolutionError.invalid_schema(tool_ref, [{
                "path": "$.activity_title",
                "code": error["type"] if "activity_title" in arguments else "required",
                "message": error["msg"] if "activity_title" in arguments else "a short action description is required",
            }]) from None
    arguments = validate_tool_arguments(tool_def, arguments)
    return EffectiveToolCall(
        call_id=call_id,
        wire_tool_name=wire_tool_name,
        effective_tool_name=tool_def.name,
        tool_ref=tool_def.tool_ref,
        arguments=dict(arguments),
        tool_def=tool_def,
        discovery_provenance=grant.to_dict() if grant else None,
        activity_title=title,
    )


__all__ = [
    "EffectiveToolCall",
    "ToolInvocationResolutionError",
    "reconcile_discovery_grants",
    "record_search_result",
    "record_skill_dependencies",
    "resolve_effective_tool_call",
    "validate_tool_arguments",
    "validated_discovery_grant",
]
