"""Budgeted skill listing for system prompt (Claude Code-style discovery)."""

from __future__ import annotations

from collections.abc import Collection

from vestry.logging import get_logger
from vestry.runtime.skills.constants import (
    DEFAULT_SKILL_LISTING_CHAR_BUDGET,
    MAX_LISTING_ENTRY_CHARS,
    MIN_LISTING_DESC_CHARS,
)
from vestry.runtime.skills.models import SkillManifest
from vestry.runtime.skills.registry import SkillRegistry
from vestry.runtime.skills.visibility import visible_skill_manifests

logger = get_logger(__name__)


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
    if context_window_tokens and context_window_tokens > 0:
        budget = max(
            2_000,
            int(context_window_tokens * 4 * 0.01),
        )
    else:
        budget = DEFAULT_SKILL_LISTING_CHAR_BUDGET

    visible = visible_skill_manifests(
        registry,
        allowed_skill_ids=allowed_skill_ids,
    )
    if not visible:
        return "(No skills are available in this context.)"

    # Keep small catalogs complete, but make the prompt budget a hard boundary.
    # Omitted entries remain discoverable through Skill(action="search").
    def _full_entry(m: SkillManifest) -> str:
        return f"- `{m.id}`: {m.listing_line(max_chars=MAX_LISTING_ENTRY_CHARS)}"

    def _name_only_entry(m: SkillManifest) -> str:
        return f"- `{m.id}`"

    full_lines = [_full_entry(m) for m in visible]
    # join("\n") adds (n - 1) newline chars for n entries.
    full_total = sum(len(line) for line in full_lines) + (len(full_lines) - 1)
    if full_total <= budget:
        return "\n".join(full_lines)

    # Over budget: compute the max description length each entry can take so all
    # entries still fit. ``- `{id}`: `` fixed overhead is len(id) + 6 chars.
    name_overhead = sum(len(m.id) + 6 for m in visible) + (len(visible) - 1)
    available_for_descs = budget - name_overhead
    max_desc_len = available_for_descs // len(visible)

    if max_desc_len < MIN_LISTING_DESC_CHARS:
        names_only = "\n".join(_name_only_entry(m) for m in visible)
        if len(names_only) > budget:
            return _bounded_catalog(visible, budget=budget)
        logger.info(
            "skill_catalog_names_only",
            visible=len(visible),
            budget=budget,
            max_desc_len=max_desc_len,
        )
        return names_only

    entry_cap = min(MAX_LISTING_ENTRY_CHARS, max_desc_len)
    truncated_lines = [
        f"- `{m.id}`: {m.listing_line(max_chars=entry_cap)}" for m in visible
    ]
    logger.info(
        "skill_catalog_descriptions_trimmed",
        visible=len(visible),
        budget=budget,
        max_desc_len=max_desc_len,
    )
    return "\n".join(truncated_lines)


def _bounded_catalog(visible, *, budget: int) -> str:
    def notice(omitted: int) -> str:
        return (
            f"({omitted} additional skills omitted from this prompt. "
            'Use Skill with action="search" and query to discover them; '
            "offset/limit browse further pages.)"
        )

    remaining = budget - len(notice(len(visible))) - 2
    lines = []
    for manifest in visible:
        line = (
            f"- `{manifest.id}`: "
            f"{manifest.listing_line(max_chars=MIN_LISTING_DESC_CHARS)}"
        )
        cost = len(line) + bool(lines)
        if cost > remaining:
            continue
        lines.append(line)
        remaining -= cost
    result = "\n".join(lines)
    return result + ("\n\n" if result else "") + notice(len(visible) - len(lines))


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
    return (
        "\n### Recommended for this turn\n"
        "Relevant skill candidates: "
        f"{ids_csv}.\n"
        "Use these candidates as starting points for selecting the method "
        "that best serves the requested outcome.\n"
    )


def skill_runtime_section(
    *,
    catalog_markdown: str,
    recommended_ids: list[str] | tuple[str, ...] | None = None,
    skill_tool_available: bool = True,
) -> str:
    """Skill usage protocol and discovery catalog.

    ``recommended_ids`` carries explicit workflow skill assignments. When present,
    a "Recommended for this turn" block follows the discovery catalog.
    """
    if not skill_tool_available:
        return ""
    recommended_block = _recommended_block(recommended_ids)
    return f"""## Runtime skills

Load a user-requested skill with **`Skill`**. Otherwise select the method whose
scope fits the request. Load the matching ledger workflow before preparing a
specialized change. Read the selected protocol before applying it to
user-visible conclusions.

### Available skills (discovery only)

{catalog_markdown}

Use **`Skill`** with `action="search"` and a task query to discover protocols not
shown here. Search returns metadata only; load the exact returned skill id before
using its protocol. Use `offset`/`limit` to browse further results.

{recommended_block}
"""
