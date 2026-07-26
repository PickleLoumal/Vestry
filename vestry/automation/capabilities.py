"""Canonical Automation capability and grant invariants.

This module is dependency-neutral so persistence and runtime snapshots can
normalize historical Automation definitions without importing orchestration
tool implementations.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

LEGACY_AUTOMATION_CAPABILITY_ALIASES: Mapping[str, str] = MappingProxyType(
    {
        "ledger_recent_spending_read": "ledger_transactions_query",
    }
)


def canonical_automation_capability_name(value: object) -> str:
    """Normalize a persisted capability name without requiring a live catalog."""

    name = str(value).strip()
    return LEGACY_AUTOMATION_CAPABILITY_ALIASES.get(name, name)


def legacy_aliases_for_capability(name: str) -> tuple[str, ...]:
    """Return persisted aliases owned by one canonical capability."""

    return tuple(
        alias
        for alias, canonical in LEGACY_AUTOMATION_CAPABILITY_ALIASES.items()
        if canonical == name
    )


@dataclass(frozen=True, slots=True)
class AutomationCapability:
    """Automation-relevant semantics projected from one executable tool."""

    name: str
    aliases: tuple[str, ...] = ()
    is_read_only: bool = True
    is_executable: bool = True


@dataclass(frozen=True, slots=True)
class AutomationCapabilityCatalog:
    """Own validation, alias migration, and least-privilege grant shaping."""

    capabilities: tuple[AutomationCapability, ...] = ()
    _by_name: Mapping[str, AutomationCapability] = field(
        init=False,
        repr=False,
        compare=False,
    )
    _canonical_by_name: Mapping[str, str] = field(
        init=False,
        repr=False,
        compare=False,
    )

    def __post_init__(self) -> None:
        by_name: dict[str, AutomationCapability] = {}
        canonical_by_name: dict[str, str] = {}
        canonical_names = {capability.name for capability in self.capabilities}
        if len(canonical_names) != len(self.capabilities):
            raise ValueError("Automation capability catalog contains duplicate names")

        for capability in self.capabilities:
            if not capability.name:
                raise ValueError("Automation capability names cannot be empty")
            by_name[capability.name] = capability
            canonical_by_name[capability.name] = capability.name
            aliases = (
                *capability.aliases,
                *legacy_aliases_for_capability(capability.name),
            )
            for alias in dict.fromkeys(aliases):
                if not alias:
                    continue
                owner = canonical_by_name.get(alias)
                if alias in canonical_names or (
                    owner is not None and owner != capability.name
                ):
                    raise ValueError(
                        f"Automation capability alias {alias!r} is ambiguous"
                    )
                canonical_by_name[alias] = capability.name

        object.__setattr__(self, "_by_name", MappingProxyType(by_name))
        object.__setattr__(
            self,
            "_canonical_by_name",
            MappingProxyType(canonical_by_name),
        )

    @property
    def instruction_names(self) -> frozenset[str]:
        """Names forbidden as tool-call syntax inside authored instructions."""

        return frozenset(self._canonical_by_name)

    def canonical_name(self, value: object) -> str | None:
        """Resolve a live canonical capability name, including persisted aliases."""

        normalized = canonical_automation_capability_name(value)
        return self._canonical_by_name.get(normalized)

    def normalize_enabled(self, values: object) -> list[str]:
        """Return a canonical, ordered Automation allowlist or fail closed."""

        if values is None:
            return []
        if not isinstance(values, (list, tuple)):
            raise ValueError("enabled_tool_names must be an array")

        normalized: list[str] = []
        unknown: list[str] = []
        unavailable: list[str] = []
        for value in values:
            if not isinstance(value, str):
                raise ValueError("enabled_tool_names entries must be strings")
            requested = value.strip()
            if not requested:
                continue
            canonical = self.canonical_name(requested)
            if canonical is None:
                unknown.append(requested)
                continue
            capability = self._by_name[canonical]
            if not capability.is_executable:
                unavailable.append(canonical)
                continue
            if canonical not in normalized:
                normalized.append(canonical)

        if unknown:
            raise ValueError(
                f"unknown Automation capabilities: {', '.join(dict.fromkeys(unknown))}"
            )
        if unavailable:
            raise ValueError(
                "unavailable Automation capabilities: "
                f"{', '.join(dict.fromkeys(unavailable))}"
            )
        return normalized

    def build_grants(
        self,
        enabled_names: object,
        *,
        scope: Mapping[str, Any] | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Authorize only enabled mutating tools; reads need no grant snapshot."""

        _enabled, grants = self.normalize_selection(enabled_names, scope=scope)
        return grants

    def normalize_selection(
        self,
        enabled_names: object,
        *,
        scope: Mapping[str, Any] | None = None,
    ) -> tuple[list[str], tuple[dict[str, Any], ...]]:
        """Normalize an allowlist and derive its least-privilege grants once."""

        enabled = self.normalize_enabled(enabled_names)
        normalized_scope = dict(scope or {})
        grants = tuple(
            {
                "tool_name": name,
                "actions": ["invoke"],
                "scope": dict(normalized_scope),
            }
            for name in enabled
            if not self._by_name[name].is_read_only
        )
        return enabled, grants

    def normalize_grants(
        self,
        grants: Sequence[Mapping[str, Any]],
        *,
        enabled_names: object,
    ) -> tuple[dict[str, Any], ...]:
        """Canonicalize confirmed grants and remove redundant read grants."""

        enabled = frozenset(self.normalize_enabled(enabled_names))
        normalized: list[dict[str, Any]] = []
        for raw_grant in grants:
            if not isinstance(raw_grant, Mapping):
                raise ValueError("Automation grants must be objects")
            raw_name = raw_grant.get("tool_name")
            canonical = self.canonical_name(raw_name)
            if canonical is None:
                raise ValueError(f"unknown Automation capability grant: {raw_name}")
            if canonical not in enabled:
                raise ValueError(
                    f"Automation grant is outside enabled tool set: {canonical}"
                )
            capability = self._by_name[canonical]
            if capability.is_read_only:
                continue

            actions = raw_grant.get("actions", ["invoke"])
            if not isinstance(actions, (list, tuple)) or list(actions) != ["invoke"]:
                raise ValueError(
                    f"Automation grant for {canonical} must authorize invoke"
                )
            scope = raw_grant.get("resource_scope", raw_grant.get("scope", {}))
            if not isinstance(scope, Mapping):
                raise ValueError(
                    f"Automation grant scope for {canonical} must be an object"
                )
            grant = {
                "tool_name": canonical,
                "actions": ["invoke"],
                "scope": dict(scope),
            }
            if grant not in normalized:
                normalized.append(grant)
        return tuple(normalized)


def normalize_automation_grants(
    grants: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """Migrate historical grant names when no live catalog is available."""

    normalized: list[dict[str, Any]] = []
    for raw_grant in grants:
        grant = dict(raw_grant)
        if grant.get("tool_name") is not None:
            grant["tool_name"] = canonical_automation_capability_name(
                grant["tool_name"]
            )
        if grant not in normalized:
            normalized.append(grant)
    return tuple(normalized)


__all__ = [
    "LEGACY_AUTOMATION_CAPABILITY_ALIASES",
    "AutomationCapability",
    "AutomationCapabilityCatalog",
    "canonical_automation_capability_name",
    "legacy_aliases_for_capability",
    "normalize_automation_grants",
]
