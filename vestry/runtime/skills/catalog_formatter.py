"""Budgeted skill listing for system prompt (Claude Code-style discovery)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vestry.logging import get_logger
from vestry.runtime.skills.constants import (
    ALWAYS_LOADED_SKILL_IDS,
    DEFAULT_SKILL_LISTING_CHAR_BUDGET,
    MAX_LISTING_ENTRY_CHARS,
    MIN_LISTING_DESC_CHARS,
)
from vestry.runtime.skills.models import SkillManifest, UserSkillPreferences
from vestry.runtime.skills.path_matcher import match_skill_paths
from vestry.runtime.skills.registry import SkillRegistry, get_skill_registry
from vestry.runtime.skills.visibility import visible_skill_manifests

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

    visible = [
        manifest
        for manifest in visible_skill_manifests(
            registry,
            prefs,
            activation_ctx=activation_ctx,
        )
        if manifest.id not in ALWAYS_LOADED_SKILL_IDS
    ]
    filtered_by_path = 0
    if apply_path_filter:
        for m in registry.manifests_in_listing_order():
            if not prefs.is_enabled(m.id, m):
                continue
            if not match_skill_paths(
                m.paths,
                current_route=current_route,
                active_ledger_id=active_ledger_id,
                actor_role=actor_role,
            ):
                filtered_by_path += 1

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

    # Adaptive budgeting (mirrors Claude Code formatCommandsWithinBudget):
    # never drop a skill — shrink per-entry descriptions to fit, and degrade
    # to a names-only listing only when descriptions can't fit at all. Every
    # skill therefore stays discoverable regardless of how many are installed.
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
        logger.info(
            "skill_catalog_names_only",
            visible=len(visible),
            budget=budget,
            max_desc_len=max_desc_len,
        )
        return "\n".join(_name_only_entry(m) for m in visible)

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


def _recommended_block(recommended_ids: list[str] | tuple[str, ...] | None) -> str:
    """Render the optional fast-classifier recommendation block.

    A background discovery pass (Layer 3) pre-classifies which skills best
    match this turn. These are pre-matched to the request, so loading them
    falls under blocking rule 2 — not an optional hint. The model may skip a
    recommendation only when the request clearly does not involve its purpose.
    """
    if not recommended_ids:
        return ""
    seen: list[str] = []
    for sid in recommended_ids:
        sid = str(sid).strip()
        if sid and sid not in ALWAYS_LOADED_SKILL_IDS and sid not in seen:
            seen.append(sid)
    if not seen:
        return ""
    ids_csv = ", ".join(f"`{sid}`" for sid in seen)
    return (
        "\n### Recommended for this turn\n"
        "A fast pre-classifier matched these skills to the current request: "
        f"{ids_csv}.\n"
        "These count as matched skills under blocking rule 1: loading the "
        "relevant one(s) via `Skill` is a BLOCKING REQUIREMENT before you "
        "produce user-visible conclusions. Skip a recommended skill only when "
        "the request clearly "
        "does not involve its purpose.\n"
    )


def _always_loaded_protocol_block() -> str:
    """Render server-owned protocols whose absence would break output safety."""

    registry = get_skill_registry()
    rendered: list[str] = []
    for skill_id in ALWAYS_LOADED_SKILL_IDS:
        manifest = registry.get(skill_id)
        body = registry.load_body(skill_id)
        if manifest is None or body is None or not body.strip():
            raise RuntimeError(
                f"Required runtime skill protocol {skill_id!r} is unavailable"
            )
        skill_dir = registry.skill_dir(skill_id)
        base_directory = (
            f"Base directory for this skill: {skill_dir}\n\n"
            if skill_dir is not None
            else ""
        )
        rendered.append(
            f"#### `{manifest.id}` (already loaded)\n\n"
            f'<required-skill-protocol id="{manifest.id}" '
            f'version="{manifest.version}">\n'
            f"{base_directory}{body.strip()}\n"
            "</required-skill-protocol>"
        )
    if not rendered:
        return ""
    return (
        "### Always-loaded internal protocols\n\n"
        "The server has already loaded the complete protocol(s) below. Their "
        "requirements are a **BLOCKING REQUIREMENT** whenever their stated "
        "scope applies. Do not call `Skill` again for an always-loaded protocol; "
        "follow it directly.\n\n"
        + "\n\n".join(rendered)
        + "\n"
    )


def skill_runtime_section(
    *,
    catalog_markdown: str,
    recommended_ids: list[str] | tuple[str, ...] | None = None,
) -> str:
    """Blocking protocol + catalog (always injected when skills exist).

    ``recommended_ids`` (optional) carries the output of the Layer 3 background
    skill-discovery classifier. When present, a "Recommended for this turn"
    hint block is appended after the blocking rules.
    """
    always_loaded_block = _always_loaded_protocol_block()
    recommended_block = _recommended_block(recommended_ids)
    return f"""## Runtime skills (Claude Code protocol)

Some internal protocols are loaded in full by the server below. Other
specialized **Skill** protocols are discoverable through the catalog and must
be loaded with the **`Skill`** tool before you apply them to user-visible conclusions.

{always_loaded_block}

### Available skills (discovery only)

{catalog_markdown}

### Blocking rules

1. When the user's request matches **any** listed skill's purpose, invoking that
`Skill` is a **BLOCKING REQUIREMENT** before you produce user-visible
conclusions. Call **`Skill`** for that id, then follow that protocol for tool
choice. Never claim a skill's method or framework without having called `Skill`
for its id this turn.
2. **Never** claim you applied a skill protocol if you did not successfully call
`Skill` for that id in this turn.
3. After each `Skill` returns, follow the loaded protocol.
4. For affordability / travel / scenario spending, prefer **`travel-budget`**
when relevant, then ledger tools as that skill directs
(including `cashflow_project_runway` when the user gives explicit income
assumptions).
{recommended_block}
### Skill tool parameters

- `skill` (string, required): skill id from the list above.
- `args` (string, optional): free-form args for future use; pass empty if unknown.
"""
