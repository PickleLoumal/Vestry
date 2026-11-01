"""Shared visibility checks for runtime skills."""

from __future__ import annotations

from collections.abc import Collection

from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry


def skill_is_visible(
    manifest: SkillManifest,
    *,
    allowed_skill_ids: Collection[str] | None = None,
) -> bool:
    """Chat permits all skills; assigned runs permit only their canonical ids."""
    return allowed_skill_ids is None or manifest.id in allowed_skill_ids


def visible_skill_manifests(
    registry: SkillRegistry,
    *,
    allowed_skill_ids: Collection[str] | None = None,
) -> tuple[SkillManifest, ...]:
    """Return registry manifests visible permitted by this turn's assignment."""
    return tuple(
        manifest
        for manifest in registry.manifests_in_listing_order()
        if skill_is_visible(manifest, allowed_skill_ids=allowed_skill_ids)
    )


__all__ = ["skill_is_visible", "visible_skill_manifests"]
