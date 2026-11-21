from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from time import monotonic

from vestry.logging import get_logger
from vestry.runtime.skills.constants import MAX_SKILL_BODY_BYTES
from vestry.runtime.skills.loader import (
    library_root,
    load_all_manifests,
    load_plugin_skill,
    load_skill_body,
    load_skill_source_file_markdown,
    skill_body_from_bytes,
)
from vestry.runtime.skills.models import SkillManifest

logger = get_logger(__name__)

SkillLibraryFingerprint = tuple[tuple[str, int, int], ...]

_registry_cache_lock = Lock()
_registry_cache: tuple[SkillLibraryFingerprint, SkillRegistry] | None = None
_registry_checked_at = 0.0
_registry_root: Path | None = None
SKILL_REGISTRY_RECHECK_SECONDS = 30.0


@dataclass(frozen=True, slots=True)
class PluginSkillSource:
    """An actor-owned skill component resolved from an immutable package revision."""

    owner_id: str
    installation_id: str
    package_id: str
    revision: str
    skill_name: str
    root: Path
    package_name: str = ""
    component_name: str = ""
    file_digests: Mapping[str, str] | None = None
    is_available: Callable[[], bool] | None = None

    def __post_init__(self) -> None:
        if not self.owner_id.strip() or not self.revision.strip():
            raise ValueError("Plugin skill source requires owner and revision")
        for value in (self.installation_id, self.skill_name):
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", value):
                raise ValueError("Invalid plugin skill component identity")

    @property
    def canonical_id(self) -> str:
        return f"plugin:{self.installation_id}:{self.skill_name}"


class SkillRegistry:
    def __init__(
        self,
        manifests: dict[str, SkillManifest],
        *,
        roots: dict[str, Path] | None = None,
        owner_id: str | None = None,
        resource_digests: dict[str, dict[str, str]] | None = None,
        availability: dict[str, Callable[[], bool]] | None = None,
        plugin_metadata: dict[str, dict[str, str]] | None = None,
    ) -> None:
        self._manifests = dict(manifests)
        self._roots = dict(roots or {})
        self._resource_digests = dict(resource_digests or {})
        self._availability = dict(availability or {})
        self._plugin_metadata = dict(plugin_metadata or {})
        self.owner_id = owner_id
        self.rejected_sources: dict[str, str] = {}
        self._alias_to_id: dict[str, str] = {}
        self._listing = tuple(
            sorted(self._manifests.values(), key=lambda m: (-m.priority, m.id.lower()))
        )
        self._search_text = {
            manifest.id: " ".join(
                (
                    manifest.id,
                    manifest.display_name,
                    manifest.description,
                    manifest.when_to_use,
                    *self._plugin_metadata.get(manifest.id, {}).values(),
                )
            ).casefold()
            for manifest in self._listing
        }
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
        return self._listing

    def search(
        self,
        query: str = "",
        *,
        allowed_skill_ids: Collection[str] | None = None,
        package_id: str | None = None,
        installation_id: str | None = None,
        offset: int = 0,
        limit: int = 10,
    ) -> tuple[tuple[SkillManifest, ...], int]:
        allowed = (
            frozenset(allowed_skill_ids) if allowed_skill_ids is not None else None
        )
        candidates = [
            m
            for m in self._listing
            if (allowed is None or m.id in allowed)
            and (
                package_id is None
                or self._plugin_metadata.get(m.id, {}).get("package_id") == package_id
            )
            and (
                installation_id is None
                or self._plugin_metadata.get(m.id, {}).get("installation_id")
                == installation_id
            )
        ]
        query = query.strip().casefold()
        if query:
            exact = self.get(query)
            terms = re.findall(r"\w+", query)
            scored = []
            for manifest in candidates:
                text = self._search_text[manifest.id]
                score = (1000 if manifest is exact else 0) + 10 * (query in text)
                score += sum(term in text for term in terms)
                if score:
                    scored.append((score, manifest))
            scored.sort(key=lambda item: (-item[0], -item[1].priority, item[1].id))
            candidates = [manifest for _, manifest in scored]
        return tuple(candidates[offset : offset + limit]), len(candidates)

    def with_plugin_skills(
        self, actor: str, sources: Iterable[PluginSkillSource]
    ) -> SkillRegistry:
        """Compile an actor-specific overlay; a malformed package is quarantined.

        Callers cache this snapshot by installation revision, not per tool call.
        Cross-actor sources are programming/authorization errors and fail closed.
        """
        if not actor.strip() or self.owner_id not in (None, actor):
            raise ValueError("Skill registry belongs to another actor")
        manifests = dict(self._manifests)
        roots = dict(self._roots)
        resources = dict(self._resource_digests)
        availability = dict(self._availability)
        metadata = dict(self._plugin_metadata)
        rejected = {}
        for source in sources:
            if source.owner_id != actor:
                raise ValueError("Plugin skill source belongs to another actor")
            canonical_id = source.canonical_id
            if canonical_id in manifests:
                raise ValueError("Duplicate plugin skill component identity")
            try:
                manifest, pinned = load_plugin_skill(
                    Path(source.root),
                    canonical_id=canonical_id,
                    revision=source.revision,
                    expected_digests=source.file_digests,
                )
            except (OSError, ValueError, UnicodeError):
                rejected[canonical_id] = "invalid_plugin_skill"
                logger.warning("plugin_skill_quarantined", skill_id=canonical_id)
                continue
            manifests[canonical_id] = manifest
            roots[canonical_id] = Path(source.root).resolve()
            resources[canonical_id] = pinned
            metadata[canonical_id] = {
                "package_id": source.package_id,
                "package_name": source.package_name,
                "installation_id": source.installation_id,
                "component_id": source.skill_name,
                "component_name": source.component_name,
            }
            if source.is_available is not None:
                availability[canonical_id] = source.is_available
        registry = SkillRegistry(
            manifests,
            roots=roots,
            owner_id=actor,
            resource_digests=resources,
            availability=availability,
            plugin_metadata=metadata,
        )
        registry.rejected_sources = rejected
        return registry

    def get(self, skill_id: str) -> SkillManifest | None:
        manifest = self._manifests.get(skill_id)
        if manifest is not None:
            return manifest
        canonical = self._alias_to_id.get(skill_id)
        if canonical is None:
            return None
        return self._manifests.get(canonical)

    def source_metadata(self, skill_id: str) -> dict[str, str]:
        """Return structured package identity without exposing file locations."""
        canonical = self.resolve_alias(skill_id)
        return dict(self._plugin_metadata.get(canonical, {}))

    def is_available(self, skill_id: str) -> bool:
        canonical = self.resolve_alias(skill_id)
        if canonical is None:
            return False
        check = self._availability.get(canonical)
        try:
            return check is None or bool(check())
        except Exception:
            return False

    def resolve_alias(self, name: str) -> str | None:
        """Return the canonical id for ``name`` (alias or id)."""
        if name in self._manifests:
            return name
        return self._alias_to_id.get(name)

    def skill_dir(self, skill_id: str) -> Path | None:
        canonical = self.resolve_alias(skill_id) or skill_id
        if canonical not in self._manifests:
            return None
        d = self._roots.get(canonical, library_root() / canonical)
        return d if d.is_dir() else None

    def load_body(self, skill_id: str) -> str | None:
        if skill_id in self._resource_digests:
            return self.load_source_file_markdown(skill_id, "SKILL.md")
        manifest = self.get(skill_id)
        if manifest is None or not self.is_available(skill_id):
            return None
        path = self.skill_dir(manifest.id)
        if path is None:
            return None
        return load_skill_body(path)

    def list_source_files(self, skill_id: str) -> tuple[str, ...]:
        manifest = self.get(skill_id)
        if manifest is None:
            return ()
        path = self.skill_dir(manifest.id)
        if path is None:
            return ()
        pinned = self._resource_digests.get(manifest.id)
        if pinned is not None:
            return tuple(sorted(pinned, key=lambda name: (name != "SKILL.md", name)))
        try:
            files = [
                child.relative_to(path).as_posix()
                for child in path.rglob("*.md")
                if child.is_file() and child.resolve().is_relative_to(path.resolve())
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
        if manifest is None or not self.is_available(skill_id):
            return None
        if file_name not in self.list_source_files(manifest.id):
            return None
        path = self.skill_dir(manifest.id)
        if path is None:
            return None
        pinned = self._resource_digests.get(manifest.id)
        if pinned is not None:
            try:
                resource = path / file_name
                if resource.is_symlink() or not resource.resolve().is_relative_to(path):
                    return None
                with resource.open("rb") as stream:
                    raw = stream.read(MAX_SKILL_BODY_BYTES + 1)
                if hashlib.sha256(raw).hexdigest() != pinned[file_name]:
                    return None
            except OSError:
                return None
            # Decode exactly the bytes whose package digest was checked.
            return (
                skill_body_from_bytes(raw)
                if file_name == "SKILL.md"
                else raw.decode("utf-8")
            )
        return load_skill_source_file_markdown(path, file_name)


def get_skill_registry(
    *, refresh: bool = False, builtin_only: bool = False
) -> SkillRegistry:
    """Read the actor snapshot or cached built-ins without per-request disk scans.

    Installation revisions explicitly rebuild scoped snapshots. Built-in source
    changes are rechecked at most once per interval; development tools can request
    immediate refresh. No credential or actor overlay enters the process cache.
    """
    from vestry.runtime.skills.context import get_skill_invocation_context

    context = get_skill_invocation_context()
    if not builtin_only and context is not None and context.registry is not None:
        if context.registry.owner_id not in (None, context.actor):
            raise ValueError("Skill registry belongs to another actor")
        return context.registry
    global _registry_cache, _registry_checked_at, _registry_root

    root = library_root()
    with _registry_cache_lock:
        now = monotonic()
        same_root = _registry_root == root
        if (
            not refresh
            and _registry_cache is not None
            and same_root
            and now - _registry_checked_at < SKILL_REGISTRY_RECHECK_SECONDS
        ):
            return _registry_cache[1]
        try:
            fingerprint = _skill_library_fingerprint()
            if (
                same_root
                and _registry_cache is not None
                and _registry_cache[0] == fingerprint
            ):
                _registry_checked_at = now
                return _registry_cache[1]
            registry = SkillRegistry.default()
        except Exception:
            # Once a refresh discovers invalid built-ins, never serve the old
            # snapshot as healthy during the next TTL interval. Repair can
            # recover on the next lookup without waiting for a timer.
            _registry_cache = None
            _registry_checked_at = 0.0
            _registry_root = None
            raise
        _registry_cache = (fingerprint, registry)
        _registry_checked_at = now
        _registry_root = root
        return registry


def clear_skill_registry_cache() -> None:
    """Clear the cached registry.

    Tests and development utilities use this when they intentionally swap the
    skill library root. Normal app code should call :func:`get_skill_registry`.
    """
    global _registry_cache, _registry_checked_at, _registry_root

    with _registry_cache_lock:
        _registry_cache = None
        _registry_checked_at = 0.0
        _registry_root = None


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
