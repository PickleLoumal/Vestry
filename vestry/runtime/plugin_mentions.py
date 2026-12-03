"""Canonical product-plugin identities accepted by Chat mentions.

Each plugin owns its plugin.json metadata. Plugin pages and Chat input projection
read those manifests; only explicitly referenced plugins enter model input.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from vestry.orchestrator.tool_pool import ToolExecutionSnapshot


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
    plugin_id: str, *, actor: str | None
) -> PluginMentionDefinition | None:
    builtin = PLUGIN_MENTION_DEFINITIONS.get(plugin_id)
    if builtin is not None:
        return builtin
    from vestry.plugins.platform.models import PluginPlatformError
    from vestry.plugins.platform.runtime import get_plugin_platform

    if not actor or actor == "anonymous":
        return None
    platform = get_plugin_platform()
    try:
        installation = platform.store.get_installation(actor, plugin_id)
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


_PLUGIN_LINK = re.compile(r"\[@[A-Za-z0-9_:-]+\][ \t\r\n]*\(\s*plugin://([^)]*?)\s*\)")


def selected_plugin_instructions(
    items: Iterable[Mapping[str, object]],
    *,
    snapshot: ToolExecutionSnapshot,
    actor: str | None,
) -> Iterator[str]:
    """Project explicit selections against this request's callable capabilities."""
    from vestry.orchestrator.tool_pool import is_discoverable_tool_admitted
    from vestry.runtime.skills.constants import SKILL_TOOL_NAME
    from vestry.runtime.skills.context import get_skill_invocation_context
    from vestry.runtime.skills.registry import get_skill_registry

    ids: dict[str, None] = {}
    for item in items:
        path = item.get("path")
        if (
            item.get("type") == "mention"
            and isinstance(path, str)
            and path.startswith("plugin://")
        ):
            ids[path.removeprefix("plugin://").strip()] = None
        elif item.get("type") == "text" and isinstance(text := item.get("text"), str):
            ids.update(dict.fromkeys(_PLUGIN_LINK.findall(text)))
    if not ids:
        return

    direct = {tool.name for tool in snapshot.exposed_tool_defs}
    scope = get_skill_invocation_context()
    for plugin_id in ids:
        plugin = get_plugin_mention(plugin_id, actor=actor)
        if plugin is None:
            continue
        capabilities = []
        if plugin.skill_ids and SKILL_TOOL_NAME in direct:
            registry = get_skill_registry()
            skills = [
                skill
                for skill in plugin.skill_ids
                if registry.is_available(skill)
                and (
                    scope is None
                    or scope.allowed_skill_ids is None
                    or skill in scope.allowed_skill_ids
                )
            ]
            if skills:
                capabilities.append(
                    "- Skills from this plugin: "
                    + ", ".join(f"`{skill}`" for skill in skills)
                    + "."
                )
        namespace = plugin.plugin_namespace
        if namespace and any(
            tool.catalog.namespace == namespace
            and (
                tool.name in direct
                or (
                    "tool_search" in direct
                    and tool.catalog.exposure == "searchable"
                    and is_discoverable_tool_admitted(tool, snapshot.request)
                )
            )
            for tool in snapshot.tool_defs
        ):
            if plugin_id in PLUGIN_MENTION_DEFINITIONS:
                capabilities.append(
                    f"- Apps from this plugin available in this session: `{namespace}`."
                )
                if "tool_search" in direct:
                    capabilities.append(
                        "- For the user request that explicitly selected this plugin, "
                        "and only for that request, if `tool_search` is available and "
                        "an app from this plugin may help, search for its tools "
                        "before falling back to unrelated or built-in tools."
                    )
            else:
                capabilities.append(
                    "- MCP tools from this plugin available in this session: "
                    f"`{namespace}`."
                )
        if capabilities:
            # Installed manifests are user-supplied. Only server-owned identifiers
            # belong in a developer message.
            label = (
                plugin.label
                if plugin_id in PLUGIN_MENTION_DEFINITIONS
                else plugin.plugin_id
            )
            body = "\n".join(
                [
                    f"Capabilities from the `{label}` plugin:",
                    *capabilities,
                    "Use these plugin-associated capabilities to help solve the task.",
                ]
            )
            if len(body.encode()) > 4096:
                suffix = "\n- Additional plugin capabilities omitted."
                body = (
                    body.encode()[: 4096 - len(suffix)].decode(errors="ignore") + suffix
                )
            yield body
