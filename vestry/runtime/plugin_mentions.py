"""Canonical product-plugin identities accepted by Chat mentions.

Plugin pages and model context share plugin_catalog.json. This module resolves
server-owned identities and renders the same capability context for start/steer.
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
        plugin_id: PluginMentionDefinition(
            plugin_id=plugin_id,
            label=entry["name"],
            description=entry["description"],
            overview=entry["overview"],
            skill_name=entry["skillName"],
            plugin_namespace=entry["pluginNamespace"],
        )
        for plugin_id, entry in json.loads(
            Path(__file__).with_name("plugin_catalog.json").read_text(encoding="utf-8")
        ).items()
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
    lines = [
        "## Referenced plugins",
        "A plugin mention selects relevant capabilities for the user's request. "
        "For an introduction or capability question, answer from the descriptions "
        "below. "
        "For a task requiring the plugin's workflow, load its runtime skill or "
        "discover "
        "its tools, then use only what the requested outcome needs.",
    ]
    for definition in definitions:
        lines.extend(
            [
                f"- {definition.label}: {definition.description}. "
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
