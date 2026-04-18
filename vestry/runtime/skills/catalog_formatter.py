"""Budgeted skill listing for system prompt (Claude Code-style discovery)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vestry.logging import get_logger
from vestry.runtime.skills.constants import (
    DEFAULT_SKILL_LISTING_CHAR_BUDGET,
    MAX_LISTING_ENTRY_CHARS,
)
from vestry.runtime.skills.models import SkillManifest, UserSkillPreferences
from vestry.runtime.skills.path_matcher import match_skill_paths
from vestry.runtime.skills.registry import SkillRegistry

logger = get_logger(__name__)


def _coerce_optional_str(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    stripped = value.strip()
    return stripped or None


def format_skill_catalog_markdown(
    registry: SkillRegistry,
    prefs: UserSkillPreferences,
    *,
    context_window_tokens: int | None = None,
    activation_ctx: Mapping[str, Any] | None = None,
) -> str:
    """Return markdown block: bullet list of `name: truncated desc` within char budget.

    ``activation_ctx`` may contain ``current_route``, ``active_ledger_id``, and
    ``actor_role`` strings. Skills whose ``paths`` don't match the context are
    filtered out before the budget pass. ``None`` (the default) disables
    filtering, preserving the previous behavior.
    """
    if context_window_tokens and context_window_tokens > 0:
        budget = max(
            2_000,
            int(context_window_tokens * 4 * 0.01),
        )
    else:
        budget = DEFAULT_SKILL_LISTING_CHAR_BUDGET

    apply_path_filter = activation_ctx is not None
    if activation_ctx is None:
        current_route = None
        active_ledger_id = None
        actor_role = None
    else:
        current_route = _coerce_optional_str(activation_ctx.get("current_route"))
        active_ledger_id = _coerce_optional_str(activation_ctx.get("active_ledger_id"))
        actor_role = _coerce_optional_str(activation_ctx.get("actor_role"))

    visible: list[SkillManifest] = []
    filtered_by_path = 0
    for m in registry.manifests_in_listing_order():
        if not prefs.is_enabled(m.id, m):
            continue
        if apply_path_filter and not match_skill_paths(
            m.paths,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            actor_role=actor_role,
        ):
            filtered_by_path += 1
            continue
        visible.append(m)

    if filtered_by_path:
        logger.debug(
            "skill_catalog_path_filter_applied",
            filtered=filtered_by_path,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            actor_role=actor_role,
        )

    if not visible:
        return "(No skills are enabled for your account.)"

    lines: list[str] = []
    for m in visible:
        entry = f"- `{m.id}`: {m.listing_line(max_chars=MAX_LISTING_ENTRY_CHARS)}"
        lines.append(entry)

    def joined(chunk: list[str]) -> str:
        return "\n".join(chunk)

    full = joined(lines)
    if len(full) <= budget:
        return full

    # Truncate from the end; keep higher-priority entries first (already sorted)
    kept: list[str] = []
    used = 0
    for line in lines:
        add = len(line) + (1 if kept else 0)
        if used + add > budget:
            break
        kept.append(line)
        used += add
    out = joined(kept)
    if len(kept) < len(lines):
        out += "\n- … (additional skills omitted; call Skill with a known id if needed)"
    logger.info(
        "skill_catalog_truncated",
        visible=len(visible),
        kept=len(kept),
        budget=budget,
    )
    return out


def skill_runtime_section(
    *,
    catalog_markdown: str,
) -> str:
    """Blocking protocol + catalog (always injected when skills exist)."""
    return f"""## Runtime skills (Claude Code protocol)

You have specialized **Skill** protocols shipped as `Skill` tool invocations.
Full skill text is **not** in this message — you must call the **`Skill`** tool to load it before applying that protocol to user-visible conclusions.

### Available skills (discovery only)

{catalog_markdown}

### Blocking rules

1. If this turn will call **quant / cashflow / market ledger** tools and your reply will include **numeric** conclusions, **`Skill` with `fact-citation` MUST be your first tool call** (once per turn is enough; skip only for pure chit-chat with no ledger tools). Load **fact-citation** before any other runtime skill when both apply.
2. When the user’s request matches another skill’s purpose (e.g. travel), call **`Skill`** for that id **after** **fact-citation** when rule 1 applies, then follow that protocol for tool choice.
3. **Never** claim you applied a skill protocol if you did not successfully call `Skill` for that id in this turn.
4. After each `Skill` returns, follow the loaded protocol; numeric output must still comply with **fact-citation** once you have loaded it.
5. For affordability / travel / scenario spending: after **fact-citation**, prefer **`travel-budget`** when relevant, then ledger tools as that skill directs (including `cashflow_project_runway` when the user gives explicit income assumptions).

### Skill tool parameters

- `skill` (string, required): skill id from the list above.
- `args` (string, optional): free-form args for future use; pass empty if unknown.
"""
