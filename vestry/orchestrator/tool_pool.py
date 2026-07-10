from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from vestry.orchestrator.tool_contract import ToolDef, ToolHandler


@dataclass(frozen=True, slots=True)
class ToolPoolRequest:
    provider: str | None = None
    model: str | None = None
    route: str | None = None
    mode: str | None = None
    enabled_tool_names: frozenset[str] = field(default_factory=frozenset)
    disabled_tool_names: frozenset[str] = field(default_factory=frozenset)
    discovered_tool_names: frozenset[str] = field(default_factory=frozenset)
    allow_native_tools: bool = True
    automation_id: str | None = None
    automation_user_id: str | None = None
    automation_grants: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True, slots=True)
class ToolRegistry:
    tool_defs: tuple[ToolDef, ...]

    def get(self, name: str) -> ToolDef | None:
        for tool_def in self.tool_defs:
            if tool_def.matches_name(name):
                return tool_def
        return None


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
    discovered_tool_names: frozenset[str] | None = None,
    allow_native_tools: bool = True,
) -> ToolPoolRequest:
    return ToolPoolRequest(
        provider=provider,
        model=model,
        route=route,
        mode=mode,
        enabled_tool_names=enabled_tool_names or frozenset(),
        disabled_tool_names=disabled_tool_names or frozenset(),
        discovered_tool_names=discovered_tool_names or frozenset(),
        allow_native_tools=allow_native_tools,
    )


def build_orchestrator_tool_pool_request(
    *,
    provider: str | None = None,
    model: str | None = None,
    discovered_tool_names: frozenset[str] | None = None,
) -> ToolPoolRequest:
    return build_tool_pool_request(
        provider=provider,
        model=model,
        route="orchestrator",
        mode="analysis",
        discovered_tool_names=discovered_tool_names,
    )


def build_langgraph_tool_pool_request(
    *,
    provider: str | None = None,
    model: str | None = None,
    discovered_tool_names: frozenset[str] | None = None,
) -> ToolPoolRequest:
    return build_tool_pool_request(
        provider=provider,
        model=model,
        route="langgraph",
        mode="chat",
        discovered_tool_names=discovered_tool_names,
    )


def _matches_requested_name(tool_def: ToolDef, requested_names: frozenset[str]) -> bool:
    return any(tool_def.matches_name(name) for name in requested_names)


def _is_tool_enabled(tool_def: ToolDef, request: ToolPoolRequest) -> bool:
    if tool_def.is_native and not request.allow_native_tools:
        return False

    explicitly_enabled = _matches_requested_name(
        tool_def, request.enabled_tool_names
    )
    is_automation = request.mode == "automation" or request.automation_id is not None
    # Chat preserves the historical "empty means the default catalog" behavior.
    # An unattended Automation is the opposite: its frozen enabled-tool set is a
    # capability allowlist, so an empty set must expose nothing.
    if is_automation and not explicitly_enabled:
        return False

    if request.enabled_tool_names and not explicitly_enabled:
        return False

    if request.disabled_tool_names and _matches_requested_name(
        tool_def, request.disabled_tool_names
    ):
        return False

    if (
        tool_def.semantics.should_defer
        and not tool_def.semantics.always_load
        and not (is_automation and explicitly_enabled)
        and not _matches_requested_name(tool_def, request.discovered_tool_names)
    ):
        return False

    predicate = tool_def.semantics.is_enabled
    return predicate is None or predicate(request)


def assemble_tool_pool(
    registry: ToolRegistry,
    request: ToolPoolRequest | None = None,
) -> RequestScopedToolPool:
    resolved_request = request or ToolPoolRequest()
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
