"""Content-addressed plugin packages with bounded, non-executing ZIP import."""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import shutil
import stat
import tempfile
import zipfile
from collections import OrderedDict
from pathlib import Path
from threading import RLock

from pydantic import ValidationError

from .models import (
    PackageRevision,
    PluginManifest,
    PluginPlatformError,
    relative_package_path,
)
from .persistence import sync_directory

MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
MAX_EXTRACTED_BYTES = 20 * 1024 * 1024
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_PACKAGE_FILES = 1000
MAX_PACKAGE_CACHE_BYTES = 32 * 1024 * 1024


def _encoded(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()


class PackageRepository:
    """Validates packages before activation; never executes archive contents."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self._lock = RLock()
        self._cache: OrderedDict[str, tuple[tuple[int, int, int], PackageRevision]] = (
            OrderedDict()
        )
        self._cache_bytes = 0

    def _directory(self, revision_id: str) -> Path:
        if len(revision_id) != 64 or any(
            c not in "0123456789abcdef" for c in revision_id
        ):
            raise PluginPlatformError("invalid_package_revision")
        return self.root / revision_id

    def get(self, revision_id: str) -> PackageRevision:
        path = self._directory(revision_id) / "revision.json"
        try:
            stat = path.stat()
            fingerprint = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
            with self._lock:
                cached = self._cache.get(revision_id)
                if cached is not None and cached[0] == fingerprint:
                    self._cache.move_to_end(revision_id)
                    return cached[1].model_copy(deep=True)
            revision = PackageRevision.model_validate_json(path.read_bytes())
        except FileNotFoundError:
            raise PluginPlatformError("package_revision_not_found") from None
        except (OSError, ValueError, ValidationError):
            raise PluginPlatformError("package_revision_invalid") from None
        if revision.revision_id != revision_id:
            raise PluginPlatformError("package_revision_invalid")
        with self._lock:
            self.evict(revision_id)
            self._cache[revision_id] = (fingerprint, revision.model_copy(deep=True))
            self._cache_bytes += stat.st_size
            self._cache.move_to_end(revision_id)
            while (
                len(self._cache) > 4096 or self._cache_bytes > MAX_PACKAGE_CACHE_BYTES
            ):
                _, removed = self._cache.popitem(last=False)
                self._cache_bytes -= removed[0][2]
        return revision

    def evict(self, revision_id: str) -> None:
        with self._lock:
            previous = self._cache.pop(revision_id, None)
            if previous is not None:
                self._cache_bytes -= previous[0][2]

    def directory(self, revision_id: str) -> Path:
        self.get(revision_id)
        return self._directory(revision_id) / "content"

    def read_file(self, revision_id: str, relative_path: str) -> bytes:
        revision = self.get(revision_id)
        try:
            relative_package_path(relative_path)
        except ValueError:
            raise PluginPlatformError("invalid_package_path") from None
        if relative_path not in revision.file_digests:
            raise PluginPlatformError("package_file_not_found")
        root = self.directory(revision_id)
        path = root / relative_path
        if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            raise PluginPlatformError("invalid_package_path")
        try:
            content = path.read_bytes()
        except OSError:
            raise PluginPlatformError("package_file_unavailable") from None
        if hashlib.sha256(content).hexdigest() != revision.file_digests[relative_path]:
            raise PluginPlatformError("package_file_changed")
        return content

    def prepare(
        self,
        manifest: PluginManifest,
        *,
        files: dict[str, bytes] | None = None,
        source: str = "local",
    ) -> PackageRevision:
        manifest = PluginManifest.model_validate(manifest)
        files = dict(files or {})
        files["plugin.json"] = _encoded(manifest.model_dump(mode="json"))
        if any(not isinstance(value, bytes) for value in files.values()):
            raise PluginPlatformError("invalid_package_content")
        if (
            len(files) > MAX_PACKAGE_FILES
            or sum(map(len, files.values())) > MAX_EXTRACTED_BYTES
        ):
            raise PluginPlatformError("package_resource_limit")
        for name, content in files.items():
            if any(
                parent.as_posix() in files
                for parent in Path(name).parents
                if parent.as_posix() != "."
            ):
                raise PluginPlatformError("invalid_package_path")
            try:
                relative_package_path(name)
            except ValueError:
                raise PluginPlatformError("invalid_package_path") from None
            if len(content) > MAX_FILE_BYTES:
                raise PluginPlatformError("package_resource_limit")
        for skill in manifest.skills:
            if skill.path not in files:
                raise PluginPlatformError("package_skill_missing")
            from vestry.runtime.skills.loader import validate_plugin_skill_files

            parent = Path(skill.path).parent
            prefix = "" if parent == Path(".") else parent.as_posix() + "/"
            try:
                validate_plugin_skill_files(
                    {
                        name.removeprefix(prefix): content
                        for name, content in files.items()
                        if name.startswith(prefix) and name.endswith(".md")
                    },
                    canonical_id=skill.id,
                    revision="pending",
                )
            except ValueError:
                raise PluginPlatformError("package_skill_invalid") from None
        digests = {
            name: hashlib.sha256(value).hexdigest() for name, value in files.items()
        }
        digest = hashlib.sha256(_encoded(digests)).hexdigest()
        revision = PackageRevision(
            revision_id=digest,
            manifest=manifest,
            source=source,
            files=tuple(sorted(files)),
            file_digests=digests,
            size_bytes=sum(map(len, files.values())),
        )
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self._directory(digest)
            if target.exists():
                existing = self.get(digest)
                if existing.manifest != manifest or existing.file_digests != digests:
                    raise PluginPlatformError("package_revision_invalid")
                return existing
            stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=self.root))
            try:
                content_root = stage / "content"
                content_root.mkdir(mode=0o700)
                for name, content in files.items():
                    path = content_root / name
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with path.open("xb") as output:
                        output.write(content)
                        output.flush()
                        os.fsync(output.fileno())
                    path.chmod(0o600)
                with (stage / "revision.json").open("xb") as output:
                    output.write(_encoded(revision.model_dump(mode="json")))
                    output.flush()
                    os.fsync(output.fileno())
                for directory in sorted(
                    (path for path in stage.rglob("*") if path.is_dir()),
                    key=lambda path: len(path.parts),
                    reverse=True,
                ):
                    sync_directory(directory)
                sync_directory(stage)
                # Immutable directory becomes visible only after every file validates.
                try:
                    os.rename(stage, target)
                    sync_directory(self.root)
                except OSError as exc:
                    if exc.errno not in {errno.EEXIST, errno.ENOTEMPTY}:
                        raise
                    return self.get(digest)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
        return revision

    def import_zip(
        self, archive: bytes, *, source: str = "local:zip"
    ) -> PackageRevision:
        if len(archive) > MAX_ARCHIVE_BYTES:
            raise PluginPlatformError("package_resource_limit")
        files: dict[str, bytes] = {}
        total = 0
        try:
            with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
                if len(bundle.infolist()) > MAX_PACKAGE_FILES:
                    raise PluginPlatformError("package_resource_limit")
                seen: set[str] = set()
                for info in bundle.infolist():
                    name = info.filename.rstrip("/") if info.is_dir() else info.filename
                    try:
                        relative_package_path(name)
                    except ValueError:
                        raise PluginPlatformError("invalid_package_path") from None
                    if name in seen:
                        raise PluginPlatformError("duplicate_package_path")
                    seen.add(name)
                    mode = info.external_attr >> 16
                    kind = stat.S_IFMT(mode)
                    if kind not in {0, stat.S_IFREG, stat.S_IFDIR}:
                        raise PluginPlatformError("unsupported_package_entry")
                    if info.flag_bits & 1:
                        raise PluginPlatformError("encrypted_package_unsupported")
                    if info.is_dir():
                        continue
                    total += info.file_size
                    if info.file_size > MAX_FILE_BYTES or total > MAX_EXTRACTED_BYTES:
                        raise PluginPlatformError("package_resource_limit")
                    with bundle.open(info) as entry:
                        content = entry.read(MAX_FILE_BYTES + 1)
                    if len(content) != info.file_size or len(content) > MAX_FILE_BYTES:
                        raise PluginPlatformError("package_resource_limit")
                    files[name] = content
        except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError):
            raise PluginPlatformError("invalid_plugin_archive") from None
        if "plugin.json" not in files:
            raise PluginPlatformError("package_manifest_missing")
        try:
            manifest = PluginManifest.model_validate_json(files["plugin.json"])
        except ValueError:
            raise PluginPlatformError("package_manifest_invalid") from None
        return self.prepare(manifest, files=files, source=source)
