from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from functools import lru_cache
from types import MappingProxyType
from typing import Any, cast

from jsonschema.exceptions import SchemaError

from vestry.orchestrator.schema_validation import check_tool_schema
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ToolDef,
    ToolHandler,
    is_runtime_tool_handler_wrapper,
)
from vestry.orchestrator.tool_outcome import TOOL_INVOCATION_PIPELINE_REVISION
from vestry.runtime.json_types import freeze_json_value, thaw_json_value
from vestry.runtime.provider_tool_projection import (
    PreparedProviderTools,
    ProviderToolProjection,
    ProviderToolWireFormat,
    project_provider_tools,
)

_SEARCH_PROTOCOL_TOOL_NAMES = frozenset({"tool_search"})
_MODEL_AUTHORED_AUTOMATION_FINALIZER = "automation_finalize"


@lru_cache(maxsize=512)
def _check_json_schema(encoded_schema: str) -> None:
    """Reuse successful checks of identical schemas, never request admission.

    The canonical JSON key snapshots the content rather than object identity.
    Failed checks are not cached, and the bound keeps process memory finite.
    """
    check_tool_schema(json.loads(encoded_schema))


def _validate_json_schema(schema: dict[str, Any]) -> None:
    _check_json_schema(
        json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    )


def _catalog_revision(tool_defs: tuple[ToolDef, ...]) -> str:
    manifest = [
        {
            "tool_ref": tool_def.tool_ref,
            "schema_digest": tool_def.schema_digest,
            "contract_digest": tool_def.contract_digest,
            "exposure": tool_def.catalog.exposure,
            "namespace": tool_def.catalog.namespace,
            "provider_compatibility": tool_def.catalog.provider_compatibility,
            "permission_class": tool_def.catalog.permission_class,
            "readiness": tool_def.catalog.readiness,
        }
        for tool_def in sorted(tool_defs, key=lambda item: item.tool_ref)
    ]
    encoded = json.dumps(
        manifest,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(encoded).hexdigest()}"


@dataclass(frozen=True, slots=True)
class ToolPoolRequest:
    provider: str | None = None
    model: str | None = None
    provider_tool_variant: str | None = None
    route: str | None = None
    mode: str | None = None
    enabled_tool_names: frozenset[str] = field(default_factory=frozenset)
    disabled_tool_names: frozenset[str] = field(default_factory=frozenset)
    allow_native_tools: bool = True
    automation_id: str | None = None
    automation_user_id: str | None = None
    automation_grants: tuple[Mapping[str, Any], ...] = ()
    unlimited: bool = False
    auto_approval_grant: str | None = None

    def __post_init__(self) -> None:
        if self.auto_approval_grant is not None and (
            self.unlimited
            or not isinstance(self.auto_approval_grant, str)
            or not self.auto_approval_grant.strip()
        ):
            raise ValueError("Automatic approval requires a grant in proposal mode")
        frozen_grants: list[Mapping[str, Any]] = []
        for grant in self.automation_grants:
            frozen = freeze_json_value(grant)
            if not isinstance(frozen, Mapping):
                raise TypeError("automation grants must be JSON objects")
            frozen_grants.append(frozen)
        object.__setattr__(self, "automation_grants", tuple(frozen_grants))

    def __hash__(self) -> int:
        grants = json.dumps(
            [thaw_json_value(grant) for grant in self.automation_grants],
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hash(
            (
                self.provider,
                self.model,
                self.provider_tool_variant,
                self.route,
                self.mode,
                self.enabled_tool_names,
                self.disabled_tool_names,
                self.allow_native_tools,
                self.automation_id,
                self.automation_user_id,
                grants,
                self.unlimited,
                self.auto_approval_grant,
            )
        )


@dataclass(frozen=True, slots=True)
class ToolRegistry:
    tool_defs: tuple[ToolDef, ...]
    _by_name: Mapping[str, ToolDef] = field(
        init=False,
        repr=False,
        compare=False,
    )
    _by_ref: Mapping[str, ToolDef] = field(
        init=False,
        repr=False,
        compare=False,
    )
    _catalog_revision: str = field(
        init=False,
        repr=False,
        compare=False,
    )
    _discovery_catalog_revision: str = field(
        init=False,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        frozen_tool_defs = tuple(
            tool_def.freeze_contract() for tool_def in self.tool_defs
        )
        object.__setattr__(self, "tool_defs", frozen_tool_defs)
        names = [tool_def.name for tool_def in self.tool_defs]
        refs = [tool_def.tool_ref for tool_def in self.tool_defs]
        if len(names) != len(set(names)):
            raise ValueError(
                "capability catalog contains duplicate canonical tool names"
            )
        if len(refs) != len(set(refs)):
            raise ValueError(
                "capability catalog contains duplicate versioned tool refs"
            )
        aliases: dict[str, str] = {}
        canonical_names = set(names)
        by_name = {tool_def.name: tool_def for tool_def in self.tool_defs}
        by_ref = {tool_def.tool_ref: tool_def for tool_def in self.tool_defs}
        for tool_def in self.tool_defs:
            for alias in tool_def.semantics.aliases:
                owner = aliases.get(alias)
                if alias in canonical_names or (
                    owner is not None and owner != tool_def.name
                ):
                    raise ValueError(f"capability alias {alias!r} is ambiguous")
                aliases[alias] = tool_def.name
                by_name[alias] = tool_def
        object.__setattr__(self, "_by_name", MappingProxyType(by_name))
        object.__setattr__(self, "_by_ref", MappingProxyType(by_ref))
        revision = _catalog_revision(self.tool_defs)
        object.__setattr__(self, "_catalog_revision", revision)
        discovery_defs = tuple(
            tool_def
            for tool_def in self.tool_defs
            if tool_def.name not in _SEARCH_PROTOCOL_TOOL_NAMES
        )
        # Both identities belong to this immutable registry. Recomputing a
        # digest after a handler updates a captured cache or execution log
        # would invalidate discoveries without any catalog change.
        object.__setattr__(
            self,
            "_discovery_catalog_revision",
            _catalog_revision(discovery_defs)
            if len(discovery_defs) != len(self.tool_defs)
            else revision,
        )

    def get(self, name: str) -> ToolDef | None:
        return self._by_name.get(name)

    def resolve_ref(self, tool_ref: str) -> ToolDef | None:
        return self._by_ref.get(tool_ref)

    @property
    def catalog_revision(self) -> str:
        return self._catalog_revision

    @property
    def discovery_catalog_revision(self) -> str:
        """Catalog revision minted by tool_search, excluding protocol tools."""
        return self._discovery_catalog_revision


class ToolContractCompilationError(ValueError):
    """The canonical catalog cannot produce a coherent execution snapshot."""


@dataclass(frozen=True, slots=True)
class ToolExecutionSnapshot:
    """One immutable provider declaration and execution view.

    The snapshot retains the complete catalog because deferred capabilities
    must remain resolvable even when only direct tools are rendered to the
    provider. Handler bindings may be replaced only as a complete set, which
    keeps run-owned attribution wrappers inside the same compiled view.
    """

    registry: ToolRegistry
    request: ToolPoolRequest
    exposed_tool_defs: tuple[ToolDef, ...]
    rendered_tools: tuple[Mapping[str, Any], ...]
    wire_tools: tuple[Mapping[str, Any], ...]
    wire_format: ProviderToolWireFormat
    handlers: Mapping[str, ToolHandler]
    snapshot_id: str
    resume_contract_id: str | None = None

    @property
    def tool_defs(self) -> tuple[ToolDef, ...]:
        return self.registry.tool_defs

    @property
    def catalog_revision(self) -> str:
        return self.registry.catalog_revision

    @property
    def automation_terminal_tool(self) -> ToolDef | None:
        terminals = tuple(
            tool_def
            for tool_def in self.exposed_tool_defs
            if tool_def.name != _MODEL_AUTHORED_AUTOMATION_FINALIZER
            and tool_def.results.automation_completion_resolver is not None
        )
        if len(terminals) > 1:
            raise ToolContractCompilationError(
                "an Automation snapshot cannot expose multiple terminal tools"
            )
        return terminals[0] if terminals else None

    def get_tool_def(self, name: str) -> ToolDef | None:
        return self.registry.get(name)

    def get_tool_def_by_ref(self, tool_ref: str) -> ToolDef | None:
        return self.registry.resolve_ref(tool_ref)

    def get_handler(self, name: str) -> ToolHandler | None:
        tool_def = self.registry.get(name)
        if tool_def is None:
            return None
        return self.handlers.get(tool_def.name)

    def provider_tools(
        self, discovered_refs: Iterable[str] = ()
    ) -> list[dict[str, Any]]:
        tools = [
            cast(dict[str, Any], thaw_json_value(tool)) for tool in self.rendered_tools
        ]
        tools.extend(
            tool_def.render_tool(self.request)
            for tool_def in self._discovered_tool_defs(discovered_refs)
        )
        return tools

    def _discovered_tool_defs(
        self, discovered_refs: Iterable[str]
    ) -> Iterable[ToolDef]:
        for reference in discovered_refs:
            tool_def = self.registry.resolve_ref(reference)
            if (
                tool_def is not None
                and tool_def.catalog.exposure == "searchable"
                and tool_def.catalog.readiness == "ready"
                and is_tool_admitted(
                    tool_def,
                    self.request,
                    ignore_enabled_name_allowlist=(
                        self.request.mode == "chat"
                        and self.request.automation_id is None
                    ),
                )
            ):
                yield tool_def

    def prepared_provider_tools(
        self, discovered_refs: Iterable[str] = ()
    ) -> PreparedProviderTools:
        discovered = tuple(self._discovered_tool_defs(discovered_refs))
        tools = self.rendered_tools
        if discovered:
            tools = (
                *tools,
                *(
                    cast(
                        Mapping[str, Any],
                        freeze_json_value(tool.render_tool(self.request)),
                    )
                    for tool in discovered
                ),
            )
            projection = project_provider_tools(
                self.request.provider,
                tools,
                gemini_vertex=self.request.provider_tool_variant == "vertex",
            )
        else:
            projection = ProviderToolProjection(self.wire_format, self.wire_tools)
        return PreparedProviderTools(
            self.request.provider,
            tools,
            projection,
            gemini_vertex=self.request.provider_tool_variant == "vertex",
        )

    def with_runtime_handlers(
        self,
        handlers: Mapping[str, ToolHandler],
    ) -> ToolExecutionSnapshot:
        expected = frozenset(self.handlers)
        received = frozenset(handlers)
        if received != expected:
            missing = sorted(expected - received)
            unknown = sorted(received - expected)
            details: list[str] = []
            if missing:
                details.append(f"missing={missing}")
            if unknown:
                details.append(f"unknown={unknown}")
            raise ToolContractCompilationError(
                "runtime handler bindings must exactly match the compiled "
                f"catalog ({', '.join(details)})"
            )
        invalid = sorted(
            name
            for name, candidate in handlers.items()
            if candidate is not self.handlers[name]
            and not is_runtime_tool_handler_wrapper(
                candidate,
                origin=self.handlers[name],
            )
        )
        if invalid:
            raise ToolContractCompilationError(
                "runtime handler replacements must be marked one-for-one wrappers: "
                + ", ".join(invalid)
            )
        return replace(self, handlers=MappingProxyType(dict(handlers)))

    def recompile(self, request: ToolPoolRequest) -> ToolExecutionSnapshot:
        compiled = compile_tool_execution_snapshot(self.registry, request)
        return compiled.with_runtime_handlers(self.handlers)


def build_tool_pool_request(
    *,
    route: str,
    mode: str,
    provider: str | None = None,
    model: str | None = None,
    enabled_tool_names: frozenset[str] | None = None,
    disabled_tool_names: frozenset[str] | None = None,
    allow_native_tools: bool = True,
) -> ToolPoolRequest:
    return ToolPoolRequest(
        provider=provider,
        model=model,
        route=route,
        mode=mode,
        enabled_tool_names=enabled_tool_names or frozenset(),
        disabled_tool_names=disabled_tool_names or frozenset(),
        allow_native_tools=allow_native_tools,
    )


def build_vestry_loop_tool_pool_request(
    *,
    provider: str | None = None,
    model: str | None = None,
) -> ToolPoolRequest:
    return build_tool_pool_request(
        provider=provider,
        model=model,
        route="vestry_loop",
        mode="chat",
    )


def _matches_requested_name(tool_def: ToolDef, requested_names: frozenset[str]) -> bool:
    return any(tool_def.matches_name(name) for name in requested_names)


def is_tool_admitted(
    tool_def: ToolDef,
    request: ToolPoolRequest,
    *,
    ignore_enabled_name_allowlist: bool = False,
) -> bool:
    """Return whether the request policy admits a capability for execution."""

    if tool_def.is_native and not request.allow_native_tools:
        return False

    if request.unlimited and tool_def.display.interaction_kind == "proposal":
        return False

    # Background prompt research uses the canonical discovery/execution path,
    # but cannot ask questions, request permission, or mutate business state.
    # Apply this before discovery allowlists so discovery cannot bypass it.
    if request.mode == "chat_suggestions" and (
        tool_def.execution_mode is ExecutionMode.EXTERNAL_WRITE
        or not tool_def.is_read_only
        or tool_def.semantics.requires_user_interaction
        or tool_def.display.interaction_kind != "none"
    ):
        return False

    explicitly_enabled = _matches_requested_name(tool_def, request.enabled_tool_names)
    is_automation = request.mode == "automation" or request.automation_id is not None
    # Only scheduled Automations have a frozen tool allowlist. Mission planning
    # uses the same analysis catalog as its owning Chat turn.
    if is_automation and not explicitly_enabled:
        return False

    if (
        request.enabled_tool_names
        and not explicitly_enabled
        and not ignore_enabled_name_allowlist
    ):
        return False

    if request.disabled_tool_names and _matches_requested_name(
        tool_def, request.disabled_tool_names
    ):
        return False

    exposure = tool_def.catalog.exposure
    if exposure == "internal" and not (is_automation and explicitly_enabled):
        return False

    if not tool_def.supports_provider(request.provider):
        return False

    predicate = tool_def.semantics.is_enabled
    return predicate is None or predicate(request)


def _is_tool_enabled(tool_def: ToolDef, request: ToolPoolRequest) -> bool:
    if not is_tool_admitted(tool_def, request):
        return False

    # Searchable declarations join the provider view after discovery.
    return tool_def.catalog.exposure != "searchable"


def _contract_error(tool_def: ToolDef, message: str) -> ToolContractCompilationError:
    return ToolContractCompilationError(f"{tool_def.tool_ref}: {message}")


def _is_bounded_object_schema(schema: Mapping[str, object]) -> bool:
    if schema.get("type") not in (None, "object"):
        return False

    additional = schema.get("additionalProperties", None)
    if additional is False or isinstance(additional, Mapping):
        return True

    for union_key in ("anyOf", "oneOf"):
        variants = schema.get(union_key)
        if isinstance(variants, (list, tuple)) and variants:
            return all(
                isinstance(variant, Mapping) and _is_bounded_object_schema(variant)
                for variant in variants
            )
    return False


def _validate_bounded_input_schema(
    tool_def: ToolDef,
    schema: object,
    *,
    path: str = "$",
) -> None:
    if isinstance(schema, Mapping):
        if "nullable" in schema:
            raise _contract_error(
                tool_def,
                f"provider-specific nullable at {path} must use a JSON Schema "
                "null union",
            )
        if (
            schema.get("type") == "object"
            and not _is_bounded_object_schema(schema)
            and path not in tool_def.catalog.open_input_schema_paths
        ):
            raise _contract_error(
                tool_def,
                f"unbounded input object at {path} must be explicitly declared",
            )
        for key, value in schema.items():
            _validate_bounded_input_schema(
                tool_def,
                value,
                path=f"{path}.{key}",
            )
    elif isinstance(schema, (list, tuple)):
        for index, value in enumerate(schema):
            _validate_bounded_input_schema(
                tool_def,
                value,
                path=f"{path}[{index}]",
            )


def _validate_execution_contract(tool_def: ToolDef) -> None:
    if tool_def.display.capability_kind is None:
        raise _contract_error(tool_def, "capability_kind is required")

    if tool_def.is_native:
        if tool_def.catalog.permission_class == "dynamic":
            raise _contract_error(
                tool_def,
                "provider-native tools require a concrete permission_class",
            )
    elif tool_def.display.transparent_wrapper:
        if tool_def.handler is not None:
            raise _contract_error(
                tool_def,
                "transparent protocol wrappers cannot own a handler",
            )
        if tool_def.catalog.permission_class != "dynamic":
            raise _contract_error(
                tool_def,
                "transparent protocol wrappers must resolve permission dynamically",
            )
    else:
        if tool_def.catalog.permission_class == "dynamic":
            raise _contract_error(
                tool_def,
                "dynamic permission is reserved for transparent protocol wrappers",
            )
        if tool_def.custom_handler is None:
            raise _contract_error(tool_def, "a local handler is required")

    execution_mode = tool_def.execution_mode
    permission_class = tool_def.catalog.permission_class
    if execution_mode is ExecutionMode.WORKSPACE_WRITE and permission_class == "write":
        raise _contract_error(
            tool_def,
            "workspace_write execution cannot request business write approval",
        )
    if (
        permission_class == "write"
        and execution_mode is not ExecutionMode.EXTERNAL_WRITE
    ):
        raise _contract_error(
            tool_def,
            "business write permission requires external_write execution mode",
        )
    if execution_mode is ExecutionMode.EXTERNAL_WRITE and permission_class != "write":
        raise _contract_error(
            tool_def,
            "external_write execution requires business write permission",
        )
    if tool_def.is_native and (
        tool_def.runtime.logical_identity_builder is not None
        or tool_def.runtime.prepare_arguments is not None
    ):
        raise _contract_error(
            tool_def,
            "provider-native tools cannot own local runtime hooks",
        )
    if tool_def.display.transparent_wrapper and (
        execution_mode is not ExecutionMode.READ
        or tool_def.runtime.logical_identity_builder is not None
        or tool_def.runtime.prepare_arguments is not None
    ):
        raise _contract_error(
            tool_def,
            "transparent protocol wrappers cannot own physical execution semantics",
        )

    if not tool_def.is_native:
        schema = tool_def.input_schema
        if not isinstance(schema, Mapping):
            raise _contract_error(tool_def, "input_schema must be a JSON object")
        mutable_schema = thaw_json_value(schema)
        if not isinstance(mutable_schema, dict):
            raise _contract_error(tool_def, "input_schema must be a JSON object")
        try:
            _validate_json_schema(mutable_schema)
        except SchemaError as exc:
            raise _contract_error(
                tool_def,
                f"input_schema is not valid JSON Schema: {exc.message}",
            ) from exc
        if schema.get("type") != "object":
            raise _contract_error(
                tool_def,
                "input_schema root must declare type object",
            )
        _validate_bounded_input_schema(tool_def, mutable_schema)

    has_output_validator = tool_def.results.validate_output is not None
    if tool_def.results.output_schema is not None:
        output_schema = thaw_json_value(tool_def.results.output_schema)
        if not isinstance(output_schema, dict):
            raise _contract_error(tool_def, "output_schema must be a JSON object")
        try:
            _validate_json_schema(output_schema)
        except SchemaError as exc:
            raise _contract_error(
                tool_def,
                f"output_schema is not valid JSON Schema: {exc.message}",
            ) from exc
    if tool_def.results.automation_completion_resolver is not None:
        if not has_output_validator:
            raise _contract_error(
                tool_def,
                "automation completion requires a validated output contract",
            )
        if tool_def.execution_mode is not ExecutionMode.EXTERNAL_WRITE:
            raise _contract_error(
                tool_def,
                "automation completion is reserved for external_write capabilities",
            )
    if tool_def.evidence.requires_evidence and not tool_def.evidence.extractors:
        raise _contract_error(
            tool_def,
            "requires_evidence needs at least one evidence extractor",
        )

    claims = tool_def.catalog.resource_claims
    if not callable(claims):
        if execution_mode is ExecutionMode.READ and any(
            claim.access == "write" for claim in claims
        ):
            raise _contract_error(
                tool_def,
                "read executions cannot declare write resource claims",
            )
        if (
            execution_mode is not ExecutionMode.READ
            and not tool_def.is_native
            and not claims
        ):
            raise _contract_error(
                tool_def,
                "local write executions require a resource claim",
            )
        if execution_mode is not ExecutionMode.READ and not any(
            claim.access == "write" for claim in claims
        ):
            raise _contract_error(
                tool_def,
                "local write executions require a write resource claim",
            )

    interaction = tool_def.display.interaction_kind
    if interaction == "proposal":
        if tool_def.catalog.permission_class != "write":
            raise _contract_error(tool_def, "proposal capabilities must be writes")
        if execution_mode is not ExecutionMode.EXTERNAL_WRITE:
            raise _contract_error(
                tool_def,
                "proposal capabilities require external_write execution",
            )
        if tool_def.results.model_view != "interaction_ref":
            raise _contract_error(
                tool_def,
                "proposal capabilities require interaction_ref model projection",
            )
        if tool_def.display.result_surface != "answer_body":
            raise _contract_error(
                tool_def,
                "proposal capabilities must render on the answer body surface",
            )
    elif tool_def.results.model_view == "interaction_ref":
        raise _contract_error(
            tool_def,
            "interaction_ref is reserved for proposal capabilities",
        )

    if interaction == "question":
        if not tool_def.semantics.requires_user_interaction:
            raise _contract_error(
                tool_def,
                "question capabilities must require user interaction",
            )
        if tool_def.display.result_surface != "interaction":
            raise _contract_error(
                tool_def,
                "question capabilities must render on the interaction surface",
            )


def _request_manifest(request: ToolPoolRequest) -> dict[str, Any]:
    return {
        **({"unlimited": True} if request.unlimited else {}),
        **(
            {"auto_approval_grant": request.auto_approval_grant}
            if request.auto_approval_grant
            else {}
        ),
        "provider": request.provider,
        "model": request.model,
        "provider_tool_variant": request.provider_tool_variant,
        "route": request.route,
        "mode": request.mode,
        "enabled_tool_names": sorted(request.enabled_tool_names),
        "disabled_tool_names": sorted(request.disabled_tool_names),
        "allow_native_tools": request.allow_native_tools,
        "automation_id": request.automation_id,
        "automation_user_id": request.automation_user_id,
        "automation_grants": [
            thaw_json_value(grant) for grant in request.automation_grants
        ],
    }


def tool_pool_request_payload(request: ToolPoolRequest) -> dict[str, Any]:
    return _request_manifest(request)


def tool_pool_request_from_payload(payload: Mapping[str, Any]) -> ToolPoolRequest:
    required_keys = frozenset(
        {
            "provider",
            "model",
            "provider_tool_variant",
            "route",
            "mode",
            "enabled_tool_names",
            "disabled_tool_names",
            "allow_native_tools",
            "automation_id",
            "automation_user_id",
            "automation_grants",
        }
    )
    if frozenset(payload) - {"unlimited", "auto_approval_grant"} != required_keys:
        raise ValueError("tool-pool request payload has an invalid field set")
    if not isinstance(payload.get("unlimited", False), bool):
        raise ValueError("tool-pool request unlimited must be boolean")

    def _optional_string(key: str) -> str | None:
        value = payload[key]
        if value is None or isinstance(value, str):
            return value
        raise ValueError(f"tool-pool request {key} must be a string or null")

    def _names(key: str) -> frozenset[str]:
        raw = payload[key]
        if not isinstance(raw, (list, tuple)) or not all(
            isinstance(item, str) and item.strip() for item in raw
        ):
            raise ValueError(f"tool-pool request {key} must contain names")
        return frozenset(item.strip() for item in raw)

    raw_grants = payload["automation_grants"]
    if not isinstance(raw_grants, (list, tuple)) or not all(
        isinstance(item, Mapping) for item in raw_grants
    ):
        raise ValueError("tool-pool request automation_grants must be objects")
    if not isinstance(payload["allow_native_tools"], bool):
        raise ValueError("tool-pool request allow_native_tools must be boolean")
    return ToolPoolRequest(
        provider=_optional_string("provider"),
        model=_optional_string("model"),
        provider_tool_variant=_optional_string("provider_tool_variant"),
        route=_optional_string("route"),
        mode=_optional_string("mode"),
        enabled_tool_names=_names("enabled_tool_names"),
        disabled_tool_names=_names("disabled_tool_names"),
        allow_native_tools=payload["allow_native_tools"],
        automation_id=_optional_string("automation_id"),
        automation_user_id=_optional_string("automation_user_id"),
        automation_grants=tuple(raw_grants),
        unlimited=payload.get("unlimited", False),
        auto_approval_grant=payload.get("auto_approval_grant"),
    )


def compile_tool_execution_snapshot(
    registry: ToolRegistry,
    request: ToolPoolRequest | None = None,
) -> ToolExecutionSnapshot:
    resolved_request = request or ToolPoolRequest()
    if resolved_request.enabled_tool_names and any(
        tool_def.catalog.exposure == "searchable"
        and _matches_requested_name(tool_def, resolved_request.enabled_tool_names)
        for tool_def in registry.tool_defs
    ):
        resolved_request = replace(
            resolved_request,
            enabled_tool_names=frozenset(
                {
                    *resolved_request.enabled_tool_names,
                    *_SEARCH_PROTOCOL_TOOL_NAMES,
                }
            ),
        )
    selected_defs: list[ToolDef] = []
    rendered_tools: list[dict[str, Any]] = []
    catalog_handlers = {
        tool_def.name: handler
        for tool_def in registry.tool_defs
        if (handler := tool_def.custom_handler) is not None
    }

    for tool_def in registry.tool_defs:
        _validate_execution_contract(tool_def)

    is_automation_request = (
        resolved_request.mode == "automation"
        or resolved_request.automation_id is not None
    )
    terminal_tools = (
        tuple(
            tool_def
            for tool_def in registry.tool_defs
            if tool_def.name != _MODEL_AUTHORED_AUTOMATION_FINALIZER
            and tool_def.results.automation_completion_resolver is not None
            and _is_tool_enabled(tool_def, resolved_request)
        )
        if is_automation_request
        else ()
    )
    if len(terminal_tools) > 1:
        refs = ", ".join(tool_def.tool_ref for tool_def in terminal_tools)
        raise ToolContractCompilationError(
            "an Automation request cannot enable multiple terminal tools: " + refs
        )
    if terminal_tools and _MODEL_AUTHORED_AUTOMATION_FINALIZER in (
        resolved_request.enabled_tool_names
    ):
        resolved_request = replace(
            resolved_request,
            enabled_tool_names=frozenset(
                name
                for name in resolved_request.enabled_tool_names
                if name != _MODEL_AUTHORED_AUTOMATION_FINALIZER
            ),
        )

    for tool_def in registry.tool_defs:
        if not _is_tool_enabled(tool_def, resolved_request):
            continue

        selected_defs.append(tool_def)
        rendered_tools.append(tool_def.render_tool(resolved_request))

    frozen_tools: list[Mapping[str, Any]] = []
    for tool in rendered_tools:
        frozen = freeze_json_value(tool)
        if not isinstance(frozen, Mapping):
            raise ToolContractCompilationError(
                "rendered provider tool must be a JSON object"
            )
        frozen_tools.append(frozen)

    # The catalog stays complete for handler/discovery resolution. The
    # provider request view contains only declarations that survive the
    # canonical wire projection, so request schemas and capability admission
    # cannot disagree.
    if resolved_request.provider in {"deepseek", "openai", "chatgpt"}:
        projection = project_provider_tools(resolved_request.provider, frozen_tools)
        if resolved_request.provider == "deepseek":
            # This projection preserves input tool types and order, so its
            # accepted types select the corresponding advertised view directly.
            accepted_types = {tool["type"] for tool in projection.declarations}
            request_tools = [
                tool for tool in frozen_tools if tool.get("type") in accepted_types
            ]
        else:
            request_tools = frozen_tools
    else:
        request_tools = [
            tool
            for tool in frozen_tools
            if project_provider_tools(
                resolved_request.provider,
                (tool,),
                gemini_vertex=resolved_request.provider_tool_variant == "vertex",
            ).declarations
        ]
        projection = project_provider_tools(
            resolved_request.provider,
            request_tools,
            gemini_vertex=resolved_request.provider_tool_variant == "vertex",
        )

    snapshot_manifest = {
        "catalog_revision": registry.catalog_revision,
        "invocation_pipeline_revision": TOOL_INVOCATION_PIPELINE_REVISION,
        "request": _request_manifest(resolved_request),
        "rendered_tools": [thaw_json_value(tool) for tool in request_tools],
        "wire_format": projection.wire_format,
        "wire_tools": [
            thaw_json_value(declaration) for declaration in projection.declarations
        ],
    }
    encoded_snapshot = json.dumps(
        snapshot_manifest,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    snapshot_id = f"sha256:{hashlib.sha256(encoded_snapshot).hexdigest()}"

    # Catalog identity and executable compatibility are different contracts.
    # Every turn uses the same admitted capability set for resume compatibility.
    resume_manifest = {
        **snapshot_manifest,
        "catalog_revision": _catalog_revision(
            tuple(
                tool
                for tool in registry.tool_defs
                if is_tool_admitted(
                    tool,
                    resolved_request,
                    ignore_enabled_name_allowlist=(
                        tool.catalog.exposure == "searchable"
                        and resolved_request.mode == "chat"
                        and resolved_request.automation_id is None
                    ),
                )
            )
        ),
        # Keep the existing manifest bytes valid for persisted Automation proofs.
        "automation_resume_contract_version": 1,
    }
    encoded_resume = json.dumps(
        resume_manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    resume_contract_id = f"sha256:{hashlib.sha256(encoded_resume).hexdigest()}"

    return ToolExecutionSnapshot(
        registry=registry,
        request=resolved_request,
        exposed_tool_defs=tuple(selected_defs),
        rendered_tools=tuple(request_tools),
        wire_tools=projection.declarations,
        wire_format=projection.wire_format,
        handlers=MappingProxyType(catalog_handlers),
        snapshot_id=snapshot_id,
        resume_contract_id=resume_contract_id,
    )
