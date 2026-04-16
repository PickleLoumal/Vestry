from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from vestry.runtime.skills.loader import load_all_manifests, load_skill_body, library_root
from vestry.runtime.skills.models import SkillManifest


class SkillRegistry:
    def __init__(self, manifests: dict[str, SkillManifest]) -> None:
        self._manifests = dict(manifests)

    @classmethod
    def default(cls) -> SkillRegistry:
        return cls(load_all_manifests())

    def manifests_in_listing_order(self) -> tuple[SkillManifest, ...]:
        return tuple(
            sorted(self._manifests.values(), key=lambda m: (-m.priority, m.id.lower()))
        )

    def get(self, skill_id: str) -> SkillManifest | None:
        return self._manifests.get(skill_id)

    def skill_dir(self, skill_id: str) -> Path | None:
        d = library_root() / skill_id
        return d if d.is_dir() else None

    def load_body(self, skill_id: str) -> str | None:
        mid = self.get(skill_id)
        if mid is None:
            return None
        path = self.skill_dir(skill_id)
        if path is None:
            return None
        return load_skill_body(path)


@lru_cache(maxsize=1)
def get_skill_registry() -> SkillRegistry:
    return SkillRegistry.default()
