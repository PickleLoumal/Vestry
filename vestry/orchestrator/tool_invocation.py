from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from jsonschema import Draft202012Validator

from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    is_tool_admitted,
)
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)

USE_TOOL_NAME = "use_tool"
_DISCOVERY_GRANT_SOURCES = frozenset({"exact", "browse", "bm25"})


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
    registry: ToolRegistry,
    runtime_state: ToolRuntimeState,
    provider: str | None = None,
    enabled_tool_names: frozenset[str] = frozenset(),
    request_ctx: ToolPoolRequest | None = None,
) -> EffectiveToolCall:
    resolved_request = request_ctx or ToolPoolRequest(
        provider=provider,
        enabled_tool_names=enabled_tool_names,
    )
    provenance: dict[str, Any] | None = None
    if wire_tool_name == USE_TOOL_NAME:
        tool_ref = wire_arguments.get("tool_ref")
        arguments = wire_arguments.get("arguments")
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
                    "input_schema": tool_def.input_schema,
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
    schema = tool_def.input_schema or {"type": "object", "properties": {}}
    errors = sorted(
        Draft202012Validator(schema).iter_errors(arguments),
        key=lambda item: list(item.path),
    )
    if errors:
        raise ToolInvocationResolutionError(
            "schema_validation_failed",
            f"Arguments do not match {tool_def.tool_ref}: {errors[0].message}",
            details={"tool_ref": tool_def.tool_ref, "input_schema": schema},
        )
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
    "validated_discovery_grant",
]
