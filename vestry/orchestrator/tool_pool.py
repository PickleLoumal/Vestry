from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from types import MappingProxyType
from typing import Any

from vestry.orchestrator.tool_contract import ToolDef, ToolHandler

_SEARCH_PROTOCOL_TOOL_NAMES = frozenset({"tool_search", "use_tool"})


@dataclass(frozen=True, slots=True)
class ToolPoolRequest:
    provider: str | None = None
    model: str | None = None
    route: str | None = None
    mode: str | None = None
    enabled_tool_names: frozenset[str] = field(default_factory=frozenset)
    disabled_tool_names: frozenset[str] = field(default_factory=frozenset)
    allow_native_tools: bool = True
    automation_id: str | None = None
    automation_user_id: str | None = None
    automation_grants: tuple[dict[str, Any], ...] = ()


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

    def __post_init__(self) -> None:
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
        manifest = [
            {
                "tool_ref": tool_def.tool_ref,
                "schema_digest": tool_def.schema_digest,
                "exposure": tool_def.catalog.exposure,
                "namespace": tool_def.catalog.namespace,
                "provider_compatibility": tool_def.catalog.provider_compatibility,
                "permission_class": tool_def.catalog.permission_class,
                "readiness": tool_def.catalog.readiness,
            }
            for tool_def in sorted(self.tool_defs, key=lambda item: item.tool_ref)
        ]
        encoded = json.dumps(
            manifest,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        object.__setattr__(self, "_by_name", MappingProxyType(by_name))
        object.__setattr__(self, "_by_ref", MappingProxyType(by_ref))
        object.__setattr__(
            self,
            "_catalog_revision",
            f"sha256:{hashlib.sha256(encoded).hexdigest()}",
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

        discovery_tool_defs = tuple(
            tool_def
            for tool_def in self.tool_defs
            if tool_def.name not in _SEARCH_PROTOCOL_TOOL_NAMES
        )
        if len(discovery_tool_defs) == len(self.tool_defs):
            return self._catalog_revision
        return ToolRegistry(discovery_tool_defs).catalog_revision


@dataclass(frozen=True, slots=True)
class RequestScopedToolPool:
    request: ToolPoolRequest
    tool_defs: tuple[ToolDef, ...]
    rendered_tools: tuple[dict[str, Any], ...]
    custom_tool_handlers: dict[str, ToolHandler]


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

    explicitly_enabled = _matches_requested_name(tool_def, request.enabled_tool_names)
    is_automation = request.mode == "automation" or request.automation_id is not None
    # Chat preserves the historical "empty means the default catalog" behavior.
    # An unattended Automation is the opposite: its frozen enabled-tool set is a
    # capability allowlist, so an empty set must expose nothing.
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

    # Searchable capabilities always execute through tool_search -> use_tool.
    # Automation's enabled-tool snapshot admits the eventual target for policy
    # evaluation; it must not project the target as a directly callable schema.
    return tool_def.catalog.exposure != "searchable"


def assemble_tool_pool(
    registry: ToolRegistry,
    request: ToolPoolRequest | None = None,
) -> RequestScopedToolPool:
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
    custom_tool_handlers: dict[str, ToolHandler] = {}

    for tool_def in registry.tool_defs:
        if not _is_tool_enabled(tool_def, resolved_request):
            continue

        selected_defs.append(tool_def)
        rendered_tools.append(tool_def.render_tool(resolved_request))

        handler = tool_def.custom_handler
        if handler is not None:
            custom_tool_handlers[tool_def.name] = handler

    return RequestScopedToolPool(
        request=resolved_request,
        tool_defs=tuple(selected_defs),
        rendered_tools=tuple(rendered_tools),
        custom_tool_handlers=custom_tool_handlers,
    )
