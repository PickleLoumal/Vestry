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
    skill_name: str | None = None
    plugin_namespace: str | None = None


PLUGIN_MENTION_DEFINITIONS: Final = MappingProxyType(
    {
        manifest.parent.name: PluginMentionDefinition(
            plugin_id=manifest.parent.name,
            label=entry["name"],
            description=entry["description"],
            overview=entry["overview"],
            skill_name=entry["skillName"],
            plugin_namespace=entry["pluginNamespace"],
        )
        for manifest in sorted(
            Path(__file__).with_name("plugins").glob("*/plugin.json")
        )
        for entry in [json.loads(manifest.read_text(encoding="utf-8"))]
    }
)


def get_plugin_mention(plugin_id: str) -> PluginMentionDefinition | None:
    return PLUGIN_MENTION_DEFINITIONS.get(plugin_id)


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
        lines.extend(
            [
                f"- [{definition.label}](plugin://{definition.plugin_id}): "
                f"{definition.description}. "
                f"{definition.overview}",
                (
                    f"  Runtime skill: `{definition.skill_name}` (load with Skill)."
                    if definition.skill_name
                    else (
                        "  Native tools: tool_search namespace "
                        f"`{definition.plugin_namespace}`."
                    )
                ),
            ]
        )
    return "\n".join(lines)


__all__ = [
    "PLUGIN_MENTION_DEFINITIONS",
    "PluginMentionDefinition",
    "get_plugin_mention",
    "render_plugin_mention_context",
]
