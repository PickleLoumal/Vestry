from __future__ import annotations

from dataclasses import dataclass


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

    def listing_line(self, *, max_chars: int) -> str:
        desc = self.description.strip()
        wtu = self.when_to_use.strip()
        blob = f"{desc} - {wtu}" if wtu else desc
        version = (self.version or "").strip()
        suffix = f" (v{version})" if version else ""
        budget = max(1, max_chars - len(suffix))
        if len(blob) > budget:
            blob = blob[: budget - 1] + "\u2026"
        return blob + suffix
