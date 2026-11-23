"""Canonical product-plugin identities accepted by Chat mentions.

Each plugin owns its plugin.json metadata. Plugin pages and Chat input projection
read those manifests; only explicitly referenced plugins enter model input.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Final


@dataclass(frozen=True, slots=True)
class PluginMentionDefinition:
    plugin_id: str
    label: str
    description: str
    overview: str
    skill_ids: tuple[str, ...] = ()
    plugin_namespace: str | None = None


PLUGIN_MENTION_DEFINITIONS: Final = MappingProxyType(
    {
        manifest.parent.name: PluginMentionDefinition(
            plugin_id=manifest.parent.name,
            label=entry["name"],
            description=entry["description"],
            overview=entry["overview"],
            skill_ids=tuple(entry["skillNames"]),
            plugin_namespace=entry["pluginNamespace"],
        )
        for manifest in sorted(
            Path(__file__).with_name("plugins").glob("*/plugin.json")
        )
        for entry in [json.loads(manifest.read_text(encoding="utf-8"))]
    }
)


def get_plugin_mention(
    plugin_id: str, *, actor: str | None = None
) -> PluginMentionDefinition | None:
    builtin = PLUGIN_MENTION_DEFINITIONS.get(plugin_id)
    if builtin is not None:
        return builtin
    from vestry.plugins.platform.models import PluginPlatformError
    from vestry.plugins.platform.runtime import get_plugin_platform
    from vestry.runtime.skills.context import get_skill_invocation_context

    context = get_skill_invocation_context()
    owner = actor or (context.actor if context else None)
    if not owner or owner == "anonymous":
        return None
    platform = get_plugin_platform()
    try:
        installation = platform.store.get_installation(owner, plugin_id)
        if not installation.enabled or installation.status != "installed":
            return None
        manifest = platform.store.get_revision(installation.revision_id).manifest
    except PluginPlatformError:
        return None
    return PluginMentionDefinition(
        plugin_id=installation.id,
        label=manifest.name,
        description=manifest.description,
        overview=manifest.overview,
        skill_ids=tuple(
            f"plugin:{installation.id}:{skill.id}" for skill in manifest.skills
        ),
        plugin_namespace=installation.id if manifest.connectors else None,
    )


def render_plugin_mention_context(plugin_ids: Iterable[str]) -> str | None:
    """Describe selected capabilities without turning a mention into an action."""
    definitions = [
        definition
        for plugin_id in dict.fromkeys(plugin_ids)
        if (definition := get_plugin_mention(plugin_id)) is not None
    ]
    if not definitions:
        return None
    lines = ["Referenced plugins:"]
    for definition in definitions:
        lines.append(
            f"- [{definition.label}](plugin://{definition.plugin_id}): "
            f"{definition.description}. {definition.overview}"
        )
        lines.extend(
            f"  Runtime skill: `{skill_id}` (load with Skill)."
            for skill_id in definition.skill_ids
        )
        if definition.plugin_namespace:
            lines.append(
                "  Use declared tools directly. Find additional tools with "
                f"tool_search namespace `{definition.plugin_namespace}`."
            )
    return "\n".join(lines)


__all__ = [
    "PLUGIN_MENTION_DEFINITIONS",
    "PluginMentionDefinition",
    "get_plugin_mention",
    "render_plugin_mention_context",
]
