"""Orchestration adapter for the dependency-neutral Automation catalog."""

from __future__ import annotations

from dataclasses import dataclass

from vestry.automation.capabilities import (
    AutomationCapability,
    AutomationCapabilityCatalog,
    legacy_aliases_for_capability,
)
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_pool import ToolPoolRequest

_INTERNAL_AUTOMATION_TOOL_NAMES = frozenset(
    {
        "Skill",
        "automation_manage",
        "automation_memory_append",
        "automation_query",
        "tool_result_fetch",
        "tool_search",
        "use_tool",
    }
)


@dataclass(frozen=True, slots=True)
class AutomationCapabilityProjection:
    name: str
    display_name: str
    description: str
    group: str
    capability_kind: str
    interaction_kind: str
    activity_surface: str
    result_surface: str
    is_read_only: bool
    requires_user_interaction: bool
    is_executable: bool

    def model_payload(self) -> dict[str, object]:
        return {
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "group": self.group,
            "capability_kind": self.capability_kind,
            "interaction_kind": self.interaction_kind,
            "activity_surface": self.activity_surface,
            "result_surface": self.result_surface,
            "is_read_only": self.is_read_only,
            "requires_user_interaction": self.requires_user_interaction,
            "is_executable": self.is_executable,
        }


@dataclass(frozen=True, slots=True)
class _AutomationCapabilityCandidate:
    tool_def: ToolDef
    aliases: tuple[str, ...]
    is_read_only: bool
    is_executable: bool

    def capability(self) -> AutomationCapability:
        return AutomationCapability(
            name=self.tool_def.name,
            aliases=self.aliases,
            is_read_only=self.is_read_only,
            is_executable=self.is_executable,
        )


def _automation_capability_candidates(
    tool_defs: tuple[ToolDef, ...],
    *,
    request: ToolPoolRequest,
) -> tuple[_AutomationCapabilityCandidate, ...]:
    candidates: list[_AutomationCapabilityCandidate] = []
    for tool_def in tool_defs:
        if (
            tool_def.name in _INTERNAL_AUTOMATION_TOOL_NAMES
            or tool_def.is_native
            or tool_def.catalog.exposure == "internal"
        ):
            continue

        try:
            is_read_only = bool(tool_def.semantics.is_read_only(request))
        except Exception:
            is_read_only = False
        try:
            predicate = tool_def.semantics.is_enabled
            is_enabled = predicate is None or bool(predicate(request))
        except Exception:
            is_enabled = False
        candidates.append(
            _AutomationCapabilityCandidate(
                tool_def=tool_def,
                aliases=tuple(
                    dict.fromkeys(
                        (
                            *tool_def.semantics.aliases,
                            *legacy_aliases_for_capability(tool_def.name),
                        )
                    )
                ),
                is_read_only=is_read_only,
                is_executable=(
                    tool_def.custom_handler is not None
                    and is_enabled
                    and tool_def.catalog.readiness == "ready"
                ),
            )
        )
    return tuple(candidates)


def project_automation_capabilities(
    tool_defs: tuple[ToolDef, ...],
    *,
    request: ToolPoolRequest | None = None,
) -> tuple[AutomationCapabilityProjection, ...]:
    """Project one safe Automation catalog for REST, Chat, and persistence."""

    resolved_request = request or ToolPoolRequest(
        route="/automations",
        mode="automation",
    )
    items: list[AutomationCapabilityProjection] = []
    for candidate in _automation_capability_candidates(
        tool_defs,
        request=resolved_request,
    ):
        tool_def = candidate.tool_def
        capability_kind = tool_def.display.capability_kind
        if capability_kind is None:
            raise ValueError(
                f"tool {tool_def.name!r} is missing capability metadata"
            )
        items.append(
            AutomationCapabilityProjection(
                name=tool_def.name,
                display_name=tool_def.display.user_facing_name or tool_def.name,
                description=(
                    tool_def.display.search_hint
                    or tool_def.render_description(resolved_request)
                ),
                group=tool_def.display.group,
                capability_kind=capability_kind,
                interaction_kind=tool_def.display.interaction_kind,
                activity_surface=tool_def.display.activity_surface,
                result_surface=tool_def.display.result_surface,
                is_read_only=candidate.is_read_only,
                requires_user_interaction=(
                    tool_def.semantics.requires_user_interaction
                ),
                is_executable=candidate.is_executable,
            )
        )
    items.sort(key=lambda item: (item.group, item.display_name.lower(), item.name))
    return tuple(items)


def build_automation_capability_catalog(
    tool_defs: tuple[ToolDef, ...],
    *,
    request: ToolPoolRequest | None = None,
) -> AutomationCapabilityCatalog:
    resolved_request = request or ToolPoolRequest(
        route="/automations",
        mode="automation",
    )
    return AutomationCapabilityCatalog(
        tuple(
            candidate.capability()
            for candidate in _automation_capability_candidates(
                tool_defs,
                request=resolved_request,
            )
        )
    )


__all__ = [
    "AutomationCapabilityProjection",
    "build_automation_capability_catalog",
    "project_automation_capabilities",
]
