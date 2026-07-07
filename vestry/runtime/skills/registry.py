from __future__ import annotations

from pathlib import Path
from threading import Lock

from vestry.logging import get_logger
from vestry.runtime.skills.loader import (
    library_root,
    load_all_manifests,
    load_skill_body,
    load_skill_preview_markdown,
    load_skill_source_file_markdown,
)
from vestry.runtime.skills.models import SkillManifest

logger = get_logger(__name__)

SkillLibraryFingerprint = tuple[tuple[str, int, int], ...]

_registry_cache_lock = Lock()
_registry_cache: tuple[SkillLibraryFingerprint, SkillRegistry] | None = None


class SkillRegistry:
    def __init__(self, manifests: dict[str, SkillManifest]) -> None:
        self._manifests = dict(manifests)
        self._alias_to_id: dict[str, str] = {}
        self._build_alias_index()

    def _build_alias_index(self) -> None:
        # Aliases must not collide with another skill's canonical id, with one
        # of its own siblings' aliases, or with themselves. On any conflict we
        # log a warning and keep the first-seen mapping; later registrations
        # are dropped so behavior is deterministic and order-stable.
        canonical_ids = set(self._manifests.keys())
        for manifest in sorted(
            self._manifests.values(),
            key=lambda m: (-m.priority, m.id.lower()),
        ):
            for raw_alias in manifest.aliases:
                if not isinstance(raw_alias, str):
                    continue
                alias = raw_alias.strip()
                if not alias:
                    continue
                if alias == manifest.id:
                    continue
                if alias in canonical_ids:
                    logger.warning(
                        "skill_alias_conflicts_with_canonical_id",
                        alias=alias,
                        skill_id=manifest.id,
                    )
                    continue
                existing = self._alias_to_id.get(alias)
                if existing is not None and existing != manifest.id:
                    logger.warning(
                        "skill_alias_collision",
                        alias=alias,
                        kept_skill_id=existing,
                        dropped_skill_id=manifest.id,
                    )
                    continue
                self._alias_to_id[alias] = manifest.id

    @classmethod
    def default(cls) -> SkillRegistry:
        return cls(load_all_manifests())

    def manifests_in_listing_order(self) -> tuple[SkillManifest, ...]:
        return tuple(
            sorted(self._manifests.values(), key=lambda m: (-m.priority, m.id.lower()))
        )

    def get(self, skill_id: str) -> SkillManifest | None:
        manifest = self._manifests.get(skill_id)
        if manifest is not None:
            return manifest
        canonical = self._alias_to_id.get(skill_id)
        if canonical is None:
            return None
        return self._manifests.get(canonical)

    def resolve_alias(self, name: str) -> str | None:
        """Return the canonical id for ``name`` (alias or id)."""
        if name in self._manifests:
            return name
        return self._alias_to_id.get(name)

    def skill_dir(self, skill_id: str) -> Path | None:
        canonical = self.resolve_alias(skill_id) or skill_id
        d = library_root() / canonical
        return d if d.is_dir() else None

    def load_body(self, skill_id: str) -> str | None:
        manifest = self.get(skill_id)
        if manifest is None:
            return None
        path = self.skill_dir(manifest.id)
        if path is None:
            return None
        return load_skill_body(path)

    def load_preview_markdown(self, skill_id: str) -> str | None:
        manifest = self.get(skill_id)
        if manifest is None:
            return None
        path = self.skill_dir(manifest.id)
        if path is None:
            return None
        return load_skill_preview_markdown(path)

    def list_source_files(self, skill_id: str) -> tuple[str, ...]:
        manifest = self.get(skill_id)
        if manifest is None:
            return ()
        path = self.skill_dir(manifest.id)
        if path is None:
            return ()
        try:
            files = [
                child.relative_to(path).as_posix()
                for child in path.rglob("*.md")
                if child.is_file()
            ]
        except OSError:
            return ()
        return tuple(
            sorted(
                files,
                key=lambda name: (name != "SKILL.md", name.count("/"), name.lower()),
            )
        )

    def load_source_file_markdown(self, skill_id: str, file_name: str) -> str | None:
        manifest = self.get(skill_id)
        if manifest is None:
            return None
        if file_name not in self.list_source_files(manifest.id):
            return None
        path = self.skill_dir(manifest.id)
        if path is None:
            return None
        return load_skill_source_file_markdown(path, file_name)


def get_skill_registry() -> SkillRegistry:
    """Return the process-wide skill registry, refreshing when SKILL.md files change."""
    global _registry_cache

    fingerprint = _skill_library_fingerprint()
    with _registry_cache_lock:
        if _registry_cache is not None and _registry_cache[0] == fingerprint:
            return _registry_cache[1]
        registry = SkillRegistry.default()
        _registry_cache = (fingerprint, registry)
        return registry


def clear_skill_registry_cache() -> None:
    """Clear the cached registry.

    Tests and development utilities use this when they intentionally swap the
    skill library root. Normal app code should call :func:`get_skill_registry`.
    """
    global _registry_cache

    with _registry_cache_lock:
        _registry_cache = None


def _skill_library_fingerprint() -> SkillLibraryFingerprint:
    root = library_root()
    if not root.is_dir():
        return ()

    entries: list[tuple[str, int, int]] = []
    for entry in sorted(root.iterdir()):
        if not entry.is_dir():
            continue
        skill_md = entry / "SKILL.md"
        try:
            stat = skill_md.stat()
        except OSError:
            entries.append((entry.name, -1, -1))
            continue
        entries.append((entry.name, stat.st_mtime_ns, stat.st_size))
    return tuple(entries)
