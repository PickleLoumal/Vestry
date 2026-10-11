from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

SkillDomain = Literal[
    "psychology",
    "personal_finance",
    "finance",
    "investing",
    "markets",
    "travel",
    "reasoning",
    "general",
]
SKILL_DOMAINS = frozenset(SkillDomain.__args__)


@dataclass(frozen=True, slots=True)
class SkillManifest:
    """Author-facing manifest (no filesystem paths exposed to API)."""

    id: str
    display_name: str
    description: str
    when_to_use: str
    priority: int = 50
    allowed_tools: tuple[str, ...] = ()
    version: str = "1"
    aliases: tuple[str, ...] = ()
    domain: SkillDomain = "general"

    def listing_line(self, *, max_chars: int) -> str:
        # Discovery needs the trigger, not two descriptions whose concatenation
        # can truncate the actual scope out of the catalog.
        blob = self.when_to_use.strip() or self.description.strip()
        budget = max(1, max_chars)
        if len(blob) > budget:
            blob = blob[: budget - 1] + "\u2026"
        return blob
