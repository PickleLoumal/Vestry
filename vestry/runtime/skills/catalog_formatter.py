"""Budgeted skill listing for system prompt (Claude Code-style discovery)."""

from __future__ import annotations

from collections.abc import Collection

from vestry.runtime.skills.constants import (
    DEFAULT_SKILL_LISTING_CHAR_BUDGET,
    MAX_LISTING_ENTRY_CHARS,
)
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.skills.visibility import visible_skill_manifests


def format_skill_catalog_markdown(
    registry: SkillRegistry,
    *,
    context_window_tokens: int | None = None,
    allowed_skill_ids: Collection[str] | None = None,
) -> str:
    """Return markdown block: bullet list of `name: truncated desc` within char budget.

    Only explicit turn assignments constrain discovery; page, ledger, and role
    do not change which protocols exist. ``None`` permits the full catalog.
    """
    budget = DEFAULT_SKILL_LISTING_CHAR_BUDGET
    if context_window_tokens and context_window_tokens > 0:
        budget = min(budget, max(2_000, int(context_window_tokens * 4 * 0.01)))

    visible = visible_skill_manifests(registry, allowed_skill_ids=allowed_skill_ids)
    if not visible:
        return "(No skills are available in this context.)"

    notice = 'More skills available via Skill(action="search").'
    lines: list[str] = []
    length = 0
    for manifest in visible:
        trigger = manifest.listing_line(max_chars=MAX_LISTING_ENTRY_CHARS)
        line = f"- `{manifest.id}`: {trigger}"
        cost = len(line) + bool(lines)
        if length + cost > budget:
            while lines and length + 1 + len(notice) > budget:
                length -= len(lines.pop()) + bool(lines)
            lines.append(notice)
            break
        lines.append(line)
        length += cost
    return "\n".join(lines)


def _recommended_block(recommended_ids: list[str] | tuple[str, ...] | None) -> str:
    """Expose discovery candidates; overlapping matches are alternatives."""
    if not recommended_ids:
        return ""
    seen: list[str] = []
    for sid in recommended_ids:
        sid = str(sid).strip()
        if sid and sid not in seen:
            seen.append(sid)
    if not seen:
        return ""
    ids_csv = ", ".join(f"`{sid}`" for sid in seen)
    return f"\n\n### Recommended for this turn\nSkill candidates: {ids_csv}."


def skill_runtime_section(
    *,
    catalog_markdown: str,
    recommended_ids: list[str] | tuple[str, ...] | None = None,
    skill_tool_available: bool = True,
    citation_available: bool = False,
) -> str:
    """Skill usage protocol and discovery catalog.

    ``recommended_ids`` carries explicit workflow skill assignments. When present,
    a "Recommended for this turn" block follows the discovery catalog.
    """
    if not skill_tool_available:
        return ""
    recommended_block = _recommended_block(recommended_ids)
    citation_routing = (
        " Use Skill(skill=\"citation\") before drafting claims from source evidence."
        if citation_available
        else ""
    )
    return (
        "## Runtime skills\n\n"
        "Load the requested or matching skill before the first domain query or action, including "
        f"specialized ledger changes.{citation_routing}\n\n"
        f"{catalog_markdown}{recommended_block}"
    )
