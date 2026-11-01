"""Canonical product-plugin identities accepted by Chat mentions.

The frontend catalog owns presentation assets and marketing copy. This module
owns the server trust boundary and maps each product plugin to the runtime skill
that implements its behavior.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Final


@dataclass(frozen=True, slots=True)
class PluginMentionDefinition:
    plugin_id: str
    label: str
    skill_name: str | None = None
    plugin_namespace: str | None = None


PLUGIN_MENTION_DEFINITIONS: Final = MappingProxyType(
    {
        "spreadsheets": PluginMentionDefinition(
            plugin_id="spreadsheets",
            label="Spreadsheets",
            skill_name="spreadsheets",
        ),
        "pdf": PluginMentionDefinition(plugin_id="pdf", label="PDF", skill_name="pdf"),
        "gmail": PluginMentionDefinition(
            plugin_id="gmail", label="Gmail", plugin_namespace="gmail"
        ),
        "goal": PluginMentionDefinition(
            plugin_id="goal",
            label="Goal",
            skill_name="goal-builder",
        ),
        "budget": PluginMentionDefinition(
            plugin_id="budget",
            label="Budget",
            skill_name="budget-reallocation",
        ),
    }
)


def get_plugin_mention(plugin_id: str) -> PluginMentionDefinition | None:
    return PLUGIN_MENTION_DEFINITIONS.get(plugin_id)


__all__ = [
    "PLUGIN_MENTION_DEFINITIONS",
    "PluginMentionDefinition",
    "get_plugin_mention",
]
