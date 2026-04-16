from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class SkillManifest:
    """Author-facing manifest (no filesystem paths exposed to API)."""

    id: str
    display_name: str
    description: str
    when_to_use: str
    priority: int = 50
    enabled_by_default: bool = True
    allowed_tools: tuple[str, ...] = ()
    version: str = "1"

    def listing_line(self, *, max_chars: int) -> str:
        desc = self.description.strip()
        wtu = self.when_to_use.strip()
        blob = f"{desc} - {wtu}" if wtu else desc
        if len(blob) > max_chars:
            return blob[: max_chars - 1] + "\u2026"
        return blob


@dataclass(slots=True)
class UserSkillPreferences:
    """Stored per actor; overrides defaults from manifest."""

    disabled_ids: frozenset[str] = field(default_factory=frozenset)
    version: int = 1

    def is_enabled(self, skill_id: str, manifest: SkillManifest) -> bool:
        if skill_id in self.disabled_ids:
            return False
        return manifest.enabled_by_default

    @classmethod
    def from_payload(cls, payload: dict[str, Any] | None) -> UserSkillPreferences:
        if not isinstance(payload, dict):
            return cls()
        raw = payload.get("disabled_ids")
        if isinstance(raw, list):
            disabled = frozenset(
                str(x).strip() for x in raw if isinstance(x, str) and str(x).strip()
            )
        else:
            disabled = frozenset()
        ver = payload.get("version")
        return cls(
            disabled_ids=disabled,
            version=int(ver) if isinstance(ver, int) else 1,
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "version": self.version,
            "disabled_ids": sorted(self.disabled_ids),
        }
