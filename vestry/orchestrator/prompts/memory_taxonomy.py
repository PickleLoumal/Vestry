"""Memory taxonomy and hygiene prompts for Vestry's curated memory layer.

Adapted from Claude Code's `memdir/memoryTypes.ts` and localized for the
Vestry (virtual CFO) domain. The four CC types
(`user`, `feedback`, `project`, `reference`) map to Vestry's four types:

    user        -> user_profile
    feedback    -> feedback
    project     -> financial_state
    reference   -> playbook

These prompt fragments are read by the strategist / orchestrator system
prompt and the AI critic. They encode three things:

1. ``MEMORY_TAXONOMY_SECTION`` — what each memory type is, when to write
   it, how to use it, and a few worked examples in financial language.
2. ``WHAT_NOT_TO_SAVE_SECTION`` — anti-patterns specific to a financial
   assistant (no turn-local evidence aliases/markers, no live numbers,
   no tax/legal conclusions).
3. ``TRUSTING_RECALL_SECTION`` — once a memory is recalled, treat it as a
   point-in-time observation and re-verify against ledger/market tools
   before quoting numbers in the user-facing answer.

PR1 only ships the prompt strings. Storage, writing, freshness rendering,
and LLM-driven selection arrive in PR2+.
"""

from __future__ import annotations

from typing import Final

from vestry.prompts.registry import get_prompt

# ---------------------------------------------------------------------------
# Type taxonomy (4 closed categories)
# ---------------------------------------------------------------------------

MEMORY_TYPES: Final[tuple[str, ...]] = (
    "user_profile",
    "feedback",
    "financial_state",
    "playbook",
)


MEMORY_TAXONOMY_SECTION: Final[str] = get_prompt("shared/memory/taxonomy-v1")


# ---------------------------------------------------------------------------
# What NOT to save (anti-patterns specific to a financial assistant)
# ---------------------------------------------------------------------------

WHAT_NOT_TO_SAVE_SECTION: Final[str] = get_prompt("shared/memory/what-not-to-save-v1")


# ---------------------------------------------------------------------------
# Trusting recall (how to handle a memory once it has surfaced)
# ---------------------------------------------------------------------------

TRUSTING_RECALL_SECTION: Final[str] = get_prompt("shared/memory/trusting-recall-v1")


# ---------------------------------------------------------------------------
# Freshness template (used in PR2+ once mtime is plumbed through)
# ---------------------------------------------------------------------------

# Adapted from claude_code_leaked/src/memdir/memoryAge.ts memoryFreshnessNote.
# Format placeholder ``{age_days}`` is filled in by the caller. Returns the
# wrapped <system-reminder> string when age >= 2 days, else "".
MEMORY_FRESHNESS_TEMPLATE: Final[str] = (
    "<system-reminder>This curated memory is {age_days} days old. "
    "Curated memories are point-in-time observations, not live state — "
    "any number, account name, or balance claim may be outdated. "
    "Re-fetch via `quant_*` tools before quoting it to the user."
    "</system-reminder>"
)


# ---------------------------------------------------------------------------
# When to call the `remember` tool (PR3)
# ---------------------------------------------------------------------------

REMEMBER_TOOL_USAGE_NUDGE: Final[str] = get_prompt(
    "shared/memory/remember-tool-usage-v1"
)


# ---------------------------------------------------------------------------
# Combined hygiene block (taxonomy + what-not + trusting-recall + remember)
# ---------------------------------------------------------------------------

MEMORY_HYGIENE_SECTION: Final[str] = "\n\n".join(
    [
        MEMORY_TAXONOMY_SECTION.strip(),
        WHAT_NOT_TO_SAVE_SECTION.strip(),
        TRUSTING_RECALL_SECTION.strip(),
        REMEMBER_TOOL_USAGE_NUDGE.strip(),
    ]
)


__all__ = [
    "MEMORY_FRESHNESS_TEMPLATE",
    "MEMORY_HYGIENE_SECTION",
    "MEMORY_TAXONOMY_SECTION",
    "MEMORY_TYPES",
    "REMEMBER_TOOL_USAGE_NUDGE",
    "TRUSTING_RECALL_SECTION",
    "WHAT_NOT_TO_SAVE_SECTION",
]
