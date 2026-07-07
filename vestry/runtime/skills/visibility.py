"""Shared visibility checks for runtime skills."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vestry.runtime.skills.constants import USER_HIDDEN_SKILL_IDS
from vestry.runtime.skills.models import SkillManifest, UserSkillPreferences
from vestry.runtime.skills.path_matcher import match_skill_paths
from vestry.runtime.skills.registry import SkillRegistry


def _coerce_optional_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def skill_is_visible(
    manifest: SkillManifest,
    prefs: UserSkillPreferences,
    *,
    activation_ctx: Mapping[str, Any] | None = None,
) -> bool:
    """Return whether ``manifest`` is enabled and visible for this turn."""
    if not prefs.is_enabled(manifest.id, manifest):
        return False
    if activation_ctx is None:
        return True
    return match_skill_paths(
        manifest.paths,
        current_route=_coerce_optional_str(activation_ctx.get("current_route")),
        active_ledger_id=_coerce_optional_str(activation_ctx.get("active_ledger_id")),
        actor_role=_coerce_optional_str(activation_ctx.get("actor_role")),
    )


def visible_skill_manifests(
    registry: SkillRegistry,
    prefs: UserSkillPreferences,
    *,
    activation_ctx: Mapping[str, Any] | None = None,
) -> tuple[SkillManifest, ...]:
    """Return registry manifests visible under preferences and activation context."""
    return tuple(
        manifest
        for manifest in registry.manifests_in_listing_order()
        if skill_is_visible(manifest, prefs, activation_ctx=activation_ctx)
    )


def skill_is_user_visible(manifest: SkillManifest) -> bool:
    """Return whether a skill belongs in user-facing management UI."""
    return manifest.id not in USER_HIDDEN_SKILL_IDS


def user_visible_skill_manifests(registry: SkillRegistry) -> tuple[SkillManifest, ...]:
    """Return registry manifests suitable for the public skill catalog API."""
    return tuple(
        manifest
        for manifest in registry.manifests_in_listing_order()
        if skill_is_user_visible(manifest)
    )


__all__ = [
    "skill_is_user_visible",
    "skill_is_visible",
    "user_visible_skill_manifests",
    "visible_skill_manifests",
]
