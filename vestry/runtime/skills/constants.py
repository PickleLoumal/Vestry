"""Runtime skill limits (aligned with Claude Code listing budget ideas)."""

from __future__ import annotations

# ~1% of 200k context × 4 chars/token heuristic (see claude_code_leaked SkillTool/prompt.ts)
DEFAULT_SKILL_LISTING_CHAR_BUDGET = 8_000
MAX_LISTING_ENTRY_CHARS = 250
# Below this adaptive per-entry description length, the catalog degrades to a
# names-only listing instead of dropping skills (matches Claude Code's
# formatCommandsWithinBudget: every skill stays discoverable).
MIN_LISTING_DESC_CHARS = 20
MAX_SKILL_BODY_BYTES = 96_000
MAX_SKILL_BODY_CHARS = 48_000

SKILL_TOOL_NAME = "Skill"

# Internal scaffolding skills remain available to the model, but should not
# surface in user-facing management or thinking timeline UI.
USER_HIDDEN_SKILL_IDS = frozenset({"fact-citation"})
