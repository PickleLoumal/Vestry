"""Persistent session workspaces and immutable host data projections."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO

from pydantic import JsonValue

from vestry.analysis_runtime.contracts import (
    AnalysisArtifact,
    AnalysisArtifactRegistration,
    AnalysisDataBinding,
    AnalysisDataFile,
    AnalysisExecutionPolicy,
    AnalysisExecutionResult,
    AnalysisStoredArtifact,
    AnalysisStructuredOutput,
    AnalysisWorkspaceFile,
    AnalysisWorkspaceScope,
    analysis_data_manifest_sha256,
    materialize_analysis_values,
    sha256_hex,
)
from vestry.canonical_json import canonical_json_bytes


class AnalysisWorkspaceError(RuntimeError):
    pass


class AnalysisWorkspaceBusyError(AnalysisWorkspaceError):
    pass


class AnalysisWorkspaceResourceLimitError(AnalysisWorkspaceError):
    pass


@dataclass(frozen=True, slots=True)
class WorkspaceLayout:
    root: Path
    work_dir: Path
    data_dir: Path
    execution_dir: Path
    outputs_dir: Path
    home_dir: Path
    tmp_dir: Path
    results_path: Path
    receipts_dir: Path


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _directory_size(path: Path, *, stop_after: int | None = None) -> int:
    total = 0
    for root, _directories, files in os.walk(path, followlinks=False):
        for filename in files:
            candidate = Path(root) / filename
            try:
                stat = candidate.lstat()
            except FileNotFoundError:
                continue
            if candidate.is_symlink():
                continue
            total += stat.st_size
            if stop_after is not None and total > stop_after:
                return total
    return total


def _file_identity(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    byte_length = 0
    with path.open("rb") as handle:
        while chunk := handle.read(64 * 1024):
            digest.update(chunk)
            byte_length += len(chunk)
    return digest.hexdigest(), byte_length


class AnalysisWorkspaceStore:
    """Own one ordinary persistent work directory per actor-scoped Chat session."""

    def __init__(self, root: Path, *, policy: AnalysisExecutionPolicy) -> None:
        self.root = root.resolve()
        self.policy = policy
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        self._file_hashes: dict[Path, tuple[tuple[int, ...], str, int]] = {}
        self._session_locks_guard = threading.Lock()
        self._session_locks: dict[str, threading.RLock] = {}

    @contextmanager
    def _locked_sessions(self, *session_scope_ids: str) -> Iterator[None]:
        with self._session_locks_guard:
            locks = [
                self._session_locks.setdefault(scope_id, threading.RLock())
                for scope_id in sorted(set(session_scope_ids))
            ]
        for lock in locks:
            lock.acquire()
        try:
            yield
        finally:
            for lock in reversed(locks):
                lock.release()

    def prune_expired(self) -> tuple[str, ...]:
        cutoff = time.time() - self.policy.workspace_ttl_seconds
        removed: list[str] = []
        for candidate in self.root.iterdir():
            if not candidate.is_dir() or candidate.is_symlink():
                continue
            if candidate.name.startswith(".clone-"):
                try:
                    if candidate.stat().st_mtime < cutoff:
                        shutil.rmtree(candidate)
                        removed.append(candidate.name)
                except FileNotFoundError:
                    pass
                continue
            # Session data is the Chat's persistent cwd-equivalent and is removed
            # only by the Chat deletion lifecycle. TTL applies to execution
            # workspaces, which are identified by their immutable scope record.
            if not (candidate / "scope.json").is_file():
                for temporary in candidate.glob("artifacts/*/.publish-*"):
                    if temporary.is_dir() and temporary.stat().st_mtime < cutoff:
                        shutil.rmtree(temporary)
                staging_dir = candidate / "staging"
                try:
                    staging_expired = (
                        staging_dir.is_dir() and staging_dir.stat().st_mtime < cutoff
                    )
                except FileNotFoundError:
                    staging_expired = False
                if staging_expired:
                    shutil.rmtree(staging_dir)
                    if not any(candidate.iterdir()):
                        candidate.rmdir()
                        removed.append(candidate.name)
                continue
            try:
                if candidate.stat().st_mtime >= cutoff:
                    continue
            except FileNotFoundError:
                continue
            shutil.rmtree(candidate)
            removed.append(candidate.name)
        return tuple(removed)

    def prepare(
        self,
        scope: AnalysisWorkspaceScope,
        *,
        execution_id: str,
        data_files: tuple[AnalysisDataFile, ...],
    ) -> tuple[
        WorkspaceLayout,
        tuple[AnalysisDataBinding, ...],
        tuple[AnalysisWorkspaceFile, ...],
    ]:
        workspace = self._workspace_path(scope.workspace_id)
        workspace.mkdir(parents=True, exist_ok=True, mode=0o700)
        scope_path = workspace / "scope.json"
        scope_bytes = canonical_json_bytes(scope.model_dump(mode="json"))
        if scope_path.exists():
            if scope_path.read_bytes() != scope_bytes:
                raise AnalysisWorkspaceError("analysis workspace scope changed")
        else:
            _atomic_write(scope_path, scope_bytes)

        work_dir = workspace / "work"
        data_dir = workspace / "data"
        receipts_dir = workspace / "receipts"
        execution_dir = workspace / "executions" / execution_id
        outputs_dir = execution_dir / "outputs"
        home_dir = execution_dir / "home"
        tmp_dir = execution_dir / "tmp"
        for directory in (work_dir, data_dir, receipts_dir):
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)

        existing = {item.relative_path: item for item in self.data_bindings(scope)}
        with self._locked_sessions(scope.session_scope_id):
            self._project_session_data_files(
                session_scope_id=scope.session_scope_id,
                container=workspace,
                data_dir=data_dir,
                existing=existing,
            )
        bindings = self._project_data_files(
            container=workspace,
            data_dir=data_dir,
            existing=existing,
            data_files=data_files,
        )

        self.enforce_workspace_limit(scope.workspace_id)
        for directory in (outputs_dir, home_dir, tmp_dir):
            directory.mkdir(parents=True, exist_ok=False, mode=0o700)
        workspace_files = self.workspace_files(work_dir)
        os.utime(workspace, None)
        return (
            WorkspaceLayout(
                root=workspace,
                work_dir=work_dir,
                data_dir=data_dir,
                execution_dir=execution_dir,
                outputs_dir=outputs_dir,
                home_dir=home_dir,
                tmp_dir=tmp_dir,
                results_path=outputs_dir / "results.json",
                receipts_dir=receipts_dir,
            ),
            bindings,
            workspace_files,
        )

    def stage_session_data_file(
        self,
        session_scope_id: str,
        *,
        source_id: str,
        relative_path: str,
        media_type: str,
        handle: BinaryIO,
        metadata: dict[str, JsonValue],
    ) -> AnalysisDataBinding:
        """Stream one immutable attachment into the session's pending turn data."""

        with self._locked_sessions(session_scope_id):
            session_root = self._workspace_path(session_scope_id)
            data_dir = session_root / "staging"
            session_root.mkdir(parents=True, exist_ok=True, mode=0o700)
            data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            existing = {
                item.relative_path: item
                for item in self._data_bindings_from_directory(data_dir)
            }
            if any(item.source_id == source_id for item in existing.values()):
                raise AnalysisWorkspaceError("analysis data source already exists")
            target = self._contained(data_dir, relative_path)
            if target.exists() or relative_path in existing:
                raise AnalysisWorkspaceError("analysis data path already exists")

            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".upload-",
                dir=data_dir,
            )
            temporary = Path(temporary_name)
            digest = hashlib.sha256()
            byte_length = 0
            try:
                with os.fdopen(descriptor, "wb") as output:
                    while chunk := handle.read(64 * 1024):
                        byte_length += len(chunk)
                        if byte_length > self.policy.max_file_bytes:
                            raise AnalysisWorkspaceResourceLimitError(
                                "analysis data file exceeds the configured file limit"
                            )
                        digest.update(chunk)
                        output.write(chunk)
                    if byte_length == 0:
                        raise ValueError("analysis data file is empty")
                    output.flush()
                    os.fsync(output.fileno())

                binding = AnalysisDataBinding(
                    source_id=source_id,
                    relative_path=relative_path,
                    media_type=media_type,
                    metadata=metadata,
                    sha256=digest.hexdigest(),
                    byte_length=byte_length,
                )
                bindings = tuple(
                    sorted(
                        (*existing.values(), binding),
                        key=lambda item: (item.relative_path, item.source_id),
                    )
                )
                manifest_bytes = self._data_manifest_bytes(bindings)
                current_size = _directory_size(session_root)
                manifest_path = data_dir / "_manifest.json"
                previous_manifest_size = (
                    manifest_path.stat().st_size if manifest_path.exists() else 0
                )
                projected_size = (
                    current_size
                    - temporary.stat().st_size
                    - previous_manifest_size
                    + byte_length
                    + len(manifest_bytes)
                )
                if projected_size > self.policy.max_workspace_bytes:
                    raise AnalysisWorkspaceResourceLimitError(
                        "analysis workspace exceeds the configured size limit"
                    )

                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(temporary, target)
                os.chmod(target, 0o400)
                try:
                    _atomic_write(manifest_path, manifest_bytes)
                    os.chmod(manifest_path, 0o400)
                except Exception:
                    target.unlink(missing_ok=True)
                    raise
                os.utime(session_root, None)
                os.utime(data_dir, None)
                return binding
            finally:
                temporary.unlink(missing_ok=True)

    def commit_staged_session_data_files(
        self,
        session_scope_id: str,
        *,
        source_ids: frozenset[str],
    ) -> tuple[str, ...]:
        """Publish selected staged files through the canonical data manifest."""

        if not source_ids:
            return ()
        with self._locked_sessions(session_scope_id):
            session_root = self._workspace_path(session_scope_id)
            staging_dir = session_root / "staging"
            data_dir = session_root / "data"
            committed = self._data_bindings_from_directory(data_dir)
            staged = self._data_bindings_from_directory(staging_dir)
            committed_by_source = {item.source_id: item for item in committed}
            staged_by_source = {item.source_id: item for item in staged}
            missing = source_ids.difference(committed_by_source, staged_by_source)
            if missing:
                raise AnalysisWorkspaceError(
                    "staged Chat attachment no longer exists: "
                    + ", ".join(sorted(missing))
                )

            recovered = tuple(
                staged_by_source[source_id]
                for source_id in sorted(source_ids)
                if source_id in committed_by_source and source_id in staged_by_source
            )
            for binding in recovered:
                if committed_by_source[binding.source_id] != binding:
                    raise AnalysisWorkspaceError(
                        "staged attachment identity changed during commit recovery"
                    )

            selected = tuple(
                staged_by_source[source_id]
                for source_id in sorted(source_ids)
                if source_id not in committed_by_source
            )
            if not selected and not recovered:
                return ()
            data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            committed_paths = {item.relative_path: item for item in committed}
            for binding in selected:
                previous = committed_paths.get(binding.relative_path)
                if previous is not None and previous != binding:
                    raise AnalysisWorkspaceError(
                        "analysis data path already contains another immutable source"
                    )
                committed_paths[binding.relative_path] = binding
            published = tuple(
                sorted(
                    committed_paths.values(),
                    key=lambda item: (item.relative_path, item.source_id),
                )
            )
            manifest_bytes = self._data_manifest_bytes(published)
            remaining_staged = tuple(
                item for item in staged if item.source_id not in source_ids
            )
            remaining_staging_manifest_bytes = (
                self._data_manifest_bytes(remaining_staged) if remaining_staged else b""
            )
            already_published: list[AnalysisDataBinding] = []
            for binding in selected:
                target = self._contained(data_dir, binding.relative_path)
                if not target.exists():
                    continue
                if not target.is_file() or target.is_symlink():
                    raise AnalysisWorkspaceError(
                        "partially committed attachment is not a regular file"
                    )
                sha256, byte_length = _file_identity(target)
                if sha256 != binding.sha256 or byte_length != binding.byte_length:
                    raise AnalysisWorkspaceError(
                        "partially committed attachment identity changed"
                    )
                already_published.append(binding)
            committed_manifest_path = data_dir / "_manifest.json"
            staging_manifest_path = staging_dir / "_manifest.json"
            current_size = _directory_size(
                session_root,
                stop_after=self.policy.max_workspace_bytes,
            )
            projected_size = (
                current_size
                - sum(binding.byte_length for binding in recovered)
                - sum(binding.byte_length for binding in already_published)
                - (
                    committed_manifest_path.stat().st_size
                    if committed_manifest_path.exists()
                    else 0
                )
                - (
                    staging_manifest_path.stat().st_size
                    if staging_manifest_path.exists()
                    else 0
                )
                + len(manifest_bytes)
                + len(remaining_staging_manifest_bytes)
            )
            if projected_size > self.policy.max_workspace_bytes:
                raise AnalysisWorkspaceResourceLimitError(
                    "analysis workspace exceeds the configured size limit"
                )

            linked: list[Path] = []
            try:
                for binding in selected:
                    source = self._contained(staging_dir, binding.relative_path)
                    target = self._contained(data_dir, binding.relative_path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if binding not in already_published:
                        os.link(source, target)
                        os.chmod(target, 0o400)
                        linked.append(target)
                _atomic_write(data_dir / "_manifest.json", manifest_bytes)
                os.chmod(data_dir / "_manifest.json", 0o400)
            except Exception:
                for target in reversed(linked):
                    target.unlink(missing_ok=True)
                raise

            self._replace_manifest(staging_dir, remaining_staged)
            for binding in (*selected, *recovered):
                self._contained(staging_dir, binding.relative_path).unlink(
                    missing_ok=True
                )
            self._remove_empty_parents(staging_dir)
            os.utime(session_root, None)
            return tuple(item.source_id for item in (*selected, *recovered))

    def rollback_session_data_files(
        self,
        session_scope_id: str,
        *,
        source_ids: frozenset[str],
    ) -> None:
        """Return a failed turn's newly committed files to staged state."""

        if not source_ids:
            return
        with self._locked_sessions(session_scope_id):
            session_root = self._workspace_path(session_scope_id)
            data_dir = session_root / "data"
            staging_dir = session_root / "staging"
            committed = self._data_bindings_from_directory(data_dir)
            committed_by_source = {item.source_id: item for item in committed}
            selected = tuple(
                committed_by_source[source_id]
                for source_id in sorted(source_ids)
                if source_id in committed_by_source
            )
            if not selected:
                return
            staging_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            staged = self._data_bindings_from_directory(staging_dir)
            staged_by_source = {item.source_id: item for item in staged}
            linked: list[Path] = []
            try:
                for binding in selected:
                    previous = staged_by_source.get(binding.source_id)
                    if previous is not None:
                        if previous != binding:
                            raise AnalysisWorkspaceError(
                                "staged attachment identity changed during rollback"
                            )
                        continue
                    source = self._contained(data_dir, binding.relative_path)
                    target = self._contained(staging_dir, binding.relative_path)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.link(source, target)
                    os.chmod(target, 0o400)
                    linked.append(target)
                    staged_by_source[binding.source_id] = binding
                staged_bindings = tuple(
                    sorted(
                        staged_by_source.values(),
                        key=lambda item: (item.relative_path, item.source_id),
                    )
                )
                self._replace_manifest(staging_dir, staged_bindings)
            except Exception:
                for target in reversed(linked):
                    target.unlink(missing_ok=True)
                raise

            remaining = tuple(
                item for item in committed if item.source_id not in source_ids
            )
            self._replace_manifest(data_dir, remaining)
            for binding in selected:
                self._contained(data_dir, binding.relative_path).unlink(missing_ok=True)
            self._remove_empty_parents(data_dir)
            os.utime(staging_dir, None)
            os.utime(session_root, None)

    def discard_staged_session_data_files(
        self,
        session_scope_id: str,
        *,
        source_ids: frozenset[str],
    ) -> tuple[str, ...]:
        """Delete selected pending attachments that were never admitted."""

        if not source_ids:
            return ()
        with self._locked_sessions(session_scope_id):
            session_root = self._workspace_path(session_scope_id)
            staging_dir = session_root / "staging"
            staged = self._data_bindings_from_directory(staging_dir)
            selected = tuple(item for item in staged if item.source_id in source_ids)
            remaining = tuple(
                item for item in staged if item.source_id not in source_ids
            )
            self._replace_manifest(staging_dir, remaining)
            for binding in selected:
                self._contained(staging_dir, binding.relative_path).unlink(
                    missing_ok=True
                )
            self._remove_empty_parents(staging_dir)
            if not any(session_root.iterdir()):
                session_root.rmdir()
            return tuple(item.source_id for item in selected)

    def session_data_bindings(
        self, session_scope_id: str
    ) -> tuple[AnalysisDataBinding, ...]:
        with self._locked_sessions(session_scope_id):
            return self._data_bindings_from_directory(
                self._workspace_path(session_scope_id) / "data"
            )

    def session_data_files(
        self,
        session_scope_id: str,
        *,
        source_ids: frozenset[str] | None = None,
    ) -> tuple[AnalysisDataFile, ...]:
        """Return verified session attachments for projection or thread forking."""

        with self._locked_sessions(session_scope_id):
            data_dir = self._workspace_path(session_scope_id) / "data"
            files: list[AnalysisDataFile] = []
            for binding in self._data_bindings_from_directory(data_dir):
                if source_ids is not None and binding.source_id not in source_ids:
                    continue
                path = self._contained(data_dir, binding.relative_path)
                try:
                    content = path.read_bytes()
                except FileNotFoundError as exc:
                    raise AnalysisWorkspaceError(
                        f"analysis session data is missing: {binding.relative_path}"
                    ) from exc
                files.append(
                    AnalysisDataFile.from_bytes(
                        source_id=binding.source_id,
                        relative_path=binding.relative_path,
                        media_type=binding.media_type,
                        content=content,
                        metadata=dict(binding.metadata),
                    )
                )
            return tuple(files)

    def clone_session_data_files(
        self,
        *,
        source_session_scope_id: str,
        target_session_scope_id: str,
        source_ids: frozenset[str],
    ) -> tuple[AnalysisDataBinding, ...]:
        with self._locked_sessions(
            source_session_scope_id,
            target_session_scope_id,
        ):
            target_root = self._workspace_path(target_session_scope_id)
            if target_root.exists():
                raise AnalysisWorkspaceError("fork target data already exists")
            available = {
                item.source_id: item
                for item in self._data_bindings_from_directory(
                    self._workspace_path(source_session_scope_id) / "data"
                )
            }
            if missing := source_ids.difference(available):
                raise AnalysisWorkspaceError(
                    "fork attachment snapshot is missing sources: "
                    + ", ".join(sorted(missing))
                )
            source_bindings = tuple(
                available[source_id] for source_id in sorted(source_ids)
            )
            temporary_root = Path(tempfile.mkdtemp(prefix=".clone-", dir=self.root))
            try:
                target_data_dir = temporary_root / "data"
                target_data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
                bindings = self._project_bound_data_files(
                    source_data_dir=(
                        self._workspace_path(source_session_scope_id) / "data"
                    ),
                    container=temporary_root,
                    data_dir=target_data_dir,
                    existing={},
                    source_bindings=source_bindings,
                )
                self._write_data_manifest(target_data_dir, bindings)
                os.replace(temporary_root, target_root)
                return bindings
            finally:
                if temporary_root.exists():
                    shutil.rmtree(temporary_root)

    def session_data_binding(
        self,
        session_scope_id: str,
        source_id: str,
    ) -> AnalysisDataBinding | None:
        with self._locked_sessions(session_scope_id):
            session_root = self._workspace_path(session_scope_id)
            for directory in (session_root / "data", session_root / "staging"):
                binding = next(
                    (
                        item
                        for item in self._data_bindings_from_directory(directory)
                        if item.source_id == source_id
                    ),
                    None,
                )
                if binding is not None:
                    return binding
            return None

    def open_session_data_file(
        self,
        session_scope_id: str,
        source_id: str,
    ) -> tuple[AnalysisDataBinding, BinaryIO] | None:
        with self._locked_sessions(session_scope_id):
            root = self._workspace_path(session_scope_id)
            for directory in (root / "data", root / "staging"):
                binding = next(
                    (
                        item
                        for item in self._data_bindings_from_directory(directory)
                        if item.source_id == source_id
                    ),
                    None,
                )
                if binding is not None:
                    return binding, self.open_generated_file(
                        directory, binding.relative_path
                    )
            return None

    def session_data_file(
        self,
        session_scope_id: str,
        source_id: str,
    ) -> AnalysisDataFile | None:
        opened = self.open_session_data_file(session_scope_id, source_id)
        if opened is None:
            return None
        binding, handle = opened
        with handle:
            return AnalysisDataFile.from_bytes(
                source_id=binding.source_id,
                relative_path=binding.relative_path,
                media_type=binding.media_type,
                content=handle.read(),
                metadata=dict(binding.metadata),
            )

    def _replace_manifest(
        self,
        data_dir: Path,
        bindings: tuple[AnalysisDataBinding, ...],
    ) -> None:
        manifest_path = data_dir / "_manifest.json"
        if bindings:
            self._write_data_manifest(data_dir, bindings)
        else:
            manifest_path.unlink(missing_ok=True)

    @staticmethod
    def _remove_empty_parents(root: Path) -> None:
        if not root.exists():
            return
        directories = sorted(
            (path for path in root.rglob("*") if path.is_dir()),
            key=lambda path: len(path.parts),
            reverse=True,
        )
        for directory in directories:
            with suppress(OSError):
                directory.rmdir()
        with suppress(OSError):
            root.rmdir()

    def _project_session_data_files(
        self,
        *,
        session_scope_id: str,
        container: Path,
        data_dir: Path,
        existing: dict[str, AnalysisDataBinding],
    ) -> None:
        source_data_dir = self._workspace_path(session_scope_id) / "data"
        source_bindings = self._data_bindings_from_directory(source_data_dir)
        self._project_bound_data_files(
            source_data_dir=source_data_dir,
            container=container,
            data_dir=data_dir,
            existing=existing,
            source_bindings=source_bindings,
        )

    def _project_bound_data_files(
        self,
        *,
        source_data_dir: Path,
        container: Path,
        data_dir: Path,
        existing: dict[str, AnalysisDataBinding],
        source_bindings: tuple[AnalysisDataBinding, ...],
    ) -> tuple[AnalysisDataBinding, ...]:
        pending: list[tuple[Path, AnalysisDataBinding]] = []
        source_paths = {
            item.source_id: item.relative_path for item in existing.values()
        }
        for binding in source_bindings:
            previous_path = source_paths.get(binding.source_id)
            if previous_path is not None and previous_path != binding.relative_path:
                raise AnalysisWorkspaceError(
                    "analysis data source already has a different workspace path"
                )
            previous = existing.get(binding.relative_path)
            if previous is not None:
                if previous != binding:
                    raise AnalysisWorkspaceError(
                        "analysis data path already contains another immutable source"
                    )
                continue
            source = self._contained(source_data_dir, binding.relative_path)
            try:
                source.lstat()
            except FileNotFoundError as exc:
                raise AnalysisWorkspaceError(
                    f"analysis session data is missing: {binding.relative_path}"
                ) from exc
            if not source.is_file() or source.is_symlink():
                raise AnalysisWorkspaceError(
                    "analysis session data is not a regular file: "
                    f"{binding.relative_path}"
                )
            sha256, byte_length = _file_identity(source)
            if sha256 != binding.sha256 or byte_length != binding.byte_length:
                raise AnalysisWorkspaceError(
                    f"analysis session data identity changed: {binding.relative_path}"
                )
            pending.append((source, binding))
            existing[binding.relative_path] = binding
            source_paths[binding.source_id] = binding.relative_path

        if (
            _directory_size(container)
            + sum(binding.byte_length for _source, binding in pending)
            > self.policy.max_workspace_bytes
        ):
            raise AnalysisWorkspaceResourceLimitError(
                "analysis workspace exceeds the configured size limit"
            )
        for source, binding in pending:
            target = self._contained(data_dir, binding.relative_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            os.link(source, target)
        return tuple(
            sorted(
                existing.values(),
                key=lambda item: (item.relative_path, item.source_id),
            )
        )

    def _project_data_files(
        self,
        *,
        container: Path,
        data_dir: Path,
        existing: dict[str, AnalysisDataBinding],
        data_files: tuple[AnalysisDataFile, ...],
    ) -> tuple[AnalysisDataBinding, ...]:
        source_paths = {
            item.source_id: item.relative_path for item in existing.values()
        }
        pending_files: list[tuple[AnalysisDataFile, AnalysisDataBinding]] = []
        for data_file in data_files:
            previous_path = source_paths.get(data_file.source_id)
            if previous_path is not None and previous_path != data_file.relative_path:
                raise AnalysisWorkspaceError(
                    "analysis data source already has a different workspace path"
                )
            previous = existing.get(data_file.relative_path)
            binding = AnalysisDataBinding.from_data_file(data_file)
            if previous is not None:
                if previous != binding:
                    raise AnalysisWorkspaceError(
                        "analysis data path already contains another immutable source"
                    )
                continue
            if data_file.byte_length > self.policy.max_file_bytes:
                raise AnalysisWorkspaceResourceLimitError(
                    "analysis data file exceeds the configured file limit"
                )
            pending_files.append((data_file, binding))
            existing[binding.relative_path] = binding
            source_paths[binding.source_id] = binding.relative_path

        projected_bytes = sum(item.byte_length for item, _binding in pending_files)
        current_size = _directory_size(
            container,
            stop_after=self.policy.max_workspace_bytes,
        )
        if current_size + projected_bytes > self.policy.max_workspace_bytes:
            raise AnalysisWorkspaceResourceLimitError(
                "analysis workspace exceeds the configured size limit"
            )

        for data_file, _binding in pending_files:
            target = self._contained(data_dir, data_file.relative_path)
            _atomic_write(target, data_file.content())
            os.chmod(target, 0o400)

        bindings = tuple(
            sorted(
                existing.values(), key=lambda item: (item.relative_path, item.source_id)
            )
        )
        self._write_data_manifest(data_dir, bindings)
        if _directory_size(container, stop_after=self.policy.max_workspace_bytes) > (
            self.policy.max_workspace_bytes
        ):
            raise AnalysisWorkspaceResourceLimitError(
                "analysis workspace exceeds the configured size limit"
            )
        return bindings

    @staticmethod
    def _data_manifest_bytes(bindings: tuple[AnalysisDataBinding, ...]) -> bytes:
        manifest = {
            "schema_version": 1,
            "data_manifest_sha256": analysis_data_manifest_sha256(bindings),
            "files": [item.model_dump(mode="json") for item in bindings],
        }
        return canonical_json_bytes(manifest)

    def _write_data_manifest(
        self,
        data_dir: Path,
        bindings: tuple[AnalysisDataBinding, ...],
    ) -> None:
        manifest_path = data_dir / "_manifest.json"
        _atomic_write(manifest_path, self._data_manifest_bytes(bindings))
        os.chmod(manifest_path, 0o400)

    def data_bindings(
        self,
        scope: AnalysisWorkspaceScope,
    ) -> tuple[AnalysisDataBinding, ...]:
        workspace = self._workspace_path(scope.workspace_id)
        return self._data_bindings_from_directory(workspace / "data")

    def _data_bindings_from_directory(
        self,
        data_dir: Path,
    ) -> tuple[AnalysisDataBinding, ...]:
        manifest_path = data_dir / "_manifest.json"
        if not manifest_path.exists():
            return ()
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        bindings = tuple(
            AnalysisDataBinding.model_validate(item, strict=True)
            for item in payload.get("files", [])
        )
        expected = analysis_data_manifest_sha256(bindings)
        if payload.get("data_manifest_sha256") != expected:
            raise AnalysisWorkspaceError("analysis data manifest hash is invalid")
        return bindings

    def open_generated_file(self, root: Path, relative_path: str) -> BinaryIO:
        parts = Path(relative_path).parts
        if not parts or Path(relative_path).is_absolute() or ".." in parts:
            raise AnalysisWorkspaceError("generated file path escapes its directory")
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory = os.open(root, directory_flags)
        try:
            for part in parts[:-1]:
                child = os.open(part, directory_flags, dir_fd=directory)
                os.close(directory)
                directory = child
            descriptor = os.open(
                parts[-1],
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=directory,
            )
        finally:
            os.close(directory)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                raise AnalysisWorkspaceError("generated output must be a regular file")
            if info.st_size > self.policy.max_file_bytes:
                raise AnalysisWorkspaceResourceLimitError(
                    "generated file exceeds its size limit"
                )
            return os.fdopen(descriptor, "rb")
        except BaseException:
            os.close(descriptor)
            raise

    def read_structured_output(
        self,
        layout: WorkspaceLayout,
        *,
        data_files: tuple[AnalysisDataBinding, ...] = (),
        input_paths: dict[str, str] | None = None,
    ) -> tuple[AnalysisStructuredOutput, tuple[str, ...]]:
        try:
            handle = self.open_generated_file(layout.outputs_dir, "results.json")
        except FileNotFoundError:
            return AnalysisStructuredOutput(), ()
        with handle:
            # JSON numeric parameters must not pass through binary floats.
            # Normalize only new result values; receipts keep decimal strings.
            payload = json.loads(handle.read(), parse_float=Decimal)
            value_errors: tuple[str, ...] = ()
            # This former model-authored enum never validated comparability.
            # Discard it only at program ingestion, preserving historical receipt
            # deserialization and all remaining strict output validation.
            if isinstance(payload, dict) and isinstance(payload.get("values"), list):
                for value in payload["values"]:
                    if isinstance(value, dict):
                        # Commands and direct results use one flat recipe.
                        # Lower it once to the receipt's source-bound derivation;
                        # stored receipts are decoded separately and unchanged.
                        if "derivation" in value:
                            raise ValueError(
                                "Put expression and inputs directly on the result value"
                            )
                        if "expression" in value:
                            value["derivation"] = {
                                key: value.pop(key)
                                for key in (
                                    "expression",
                                    "inputs",
                                    "precision",
                                    "rounding_mode",
                                )
                                if key in value
                            }
                        value.pop("scope_relation", None)
                        number = value.get("value")
                        if type(number) in (int, Decimal):
                            number = Decimal(number)
                            if number.is_finite() and (
                                abs(number.as_tuple().exponent)
                                + len(number.as_tuple().digits)
                                + 2
                                > self.policy.max_file_bytes
                            ):
                                raise AnalysisWorkspaceResourceLimitError(
                                    "numeric output exceeds the file size limit"
                                )
                            value["value"] = format(number, "f")
                payload["values"], _, value_errors = materialize_analysis_values(
                    payload["values"],
                    data_files=data_files,
                    input_paths=input_paths or {},
                )
            structured = AnalysisStructuredOutput.model_validate_json(
                json.dumps(payload, ensure_ascii=False, allow_nan=False), strict=True
            )
            return structured, value_errors

    def materialize_artifacts(
        self,
        layout: WorkspaceLayout,
        registrations: tuple[AnalysisArtifactRegistration, ...],
    ) -> tuple[AnalysisArtifact, ...]:
        artifacts: list[AnalysisArtifact] = []
        for registration in registrations:
            with self.open_generated_file(
                layout.outputs_dir, registration.relative_path
            ) as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
                byte_length = os.fstat(handle.fileno()).st_size
            artifacts.append(
                AnalysisArtifact(
                    **registration.model_dump(mode="python"),
                    sha256=digest,
                    byte_length=byte_length,
                )
            )
        self.enforce_workspace_limit(layout.root.name)
        return tuple(artifacts)

    def workspace_files(self, work_dir: Path) -> tuple[AnalysisWorkspaceFile, ...]:
        """Hash the persistent working tree at one execution boundary."""

        files: list[AnalysisWorkspaceFile] = []
        for current, directories, filenames in os.walk(work_dir, followlinks=False):
            root = Path(current)
            for directory in tuple(directories):
                path = root / directory
                if not path.is_symlink():
                    continue
                directories.remove(directory)
                files.append(self._workspace_symlink(work_dir, path))
            for filename in filenames:
                path = root / filename
                if path.is_symlink():
                    files.append(self._workspace_symlink(work_dir, path))
                    continue
                stat = path.stat()
                if not path.is_file():
                    raise AnalysisWorkspaceError(
                        "analysis workspace contains a non-regular file"
                    )
                if stat.st_size > self.policy.max_file_bytes:
                    raise AnalysisWorkspaceResourceLimitError(
                        "analysis workspace file exceeds the configured file limit"
                    )
                signature = (
                    stat.st_dev,
                    stat.st_ino,
                    stat.st_size,
                    stat.st_mtime_ns,
                    stat.st_ctime_ns,
                )
                cached = self._file_hashes.get(path)
                if cached is None or cached[0] != signature:
                    digest, byte_length = _file_identity(path)
                    self._file_hashes[path] = (signature, digest, byte_length)
                else:
                    _, digest, byte_length = cached
                files.append(
                    AnalysisWorkspaceFile(
                        relative_path=path.relative_to(work_dir).as_posix(),
                        file_type="file",
                        sha256=digest,
                        byte_length=byte_length,
                    )
                )
        live_paths = {work_dir / item.relative_path for item in files}
        for path in tuple(self._file_hashes):
            if path.is_relative_to(work_dir) and path not in live_paths:
                del self._file_hashes[path]
        return tuple(sorted(files, key=lambda item: item.relative_path))

    @staticmethod
    def _workspace_symlink(work_dir: Path, path: Path) -> AnalysisWorkspaceFile:
        link_target = os.readlink(path)
        try:
            resolved_target = path.resolve(strict=True)
        except OSError as exc:
            raise AnalysisWorkspaceError(
                "analysis workspace symlink target does not exist"
            ) from exc
        if not resolved_target.is_relative_to(work_dir.resolve()):
            raise AnalysisWorkspaceError(
                "analysis workspace symlink target escapes its workspace"
            )
        encoded = os.fsencode(link_target)
        return AnalysisWorkspaceFile(
            relative_path=path.relative_to(work_dir).as_posix(),
            file_type="symlink",
            sha256=sha256_hex(encoded),
            byte_length=len(encoded),
            link_target=link_target,
        )

    def persist_terminal(self, result: AnalysisExecutionResult) -> None:
        self._publish_artifacts(result)
        path = (
            self._workspace_path(result.workspace_id)
            / "receipts"
            / f"{result.execution_id}.json"
        )
        _atomic_write(path, canonical_json_bytes(result.model_dump(mode="json")))
        os.utime(self._workspace_path(result.workspace_id), None)

    def terminal_result(
        self,
        workspace_id: str,
        execution_id: str,
    ) -> AnalysisExecutionResult | None:
        path = self._workspace_path(workspace_id) / "receipts" / f"{execution_id}.json"
        if not path.exists():
            return None
        return AnalysisExecutionResult.model_validate_json(
            path.read_bytes(), strict=True
        )

    def _published_execution(
        self, session_scope_id: str, workspace_id: str, execution_id: str
    ) -> Path:
        root = self._workspace_path(session_scope_id)
        return self._contained(root, f"artifacts/{workspace_id}/{execution_id}")

    def _publish_artifacts(self, result: AnalysisExecutionResult) -> None:
        if not result.artifacts or result.receipt is None:
            return
        scope = result.workspace_scope.session_scope_id
        with self._locked_sessions(scope):
            destination = self._published_execution(
                scope, result.workspace_id, result.execution_id
            )
            if destination.exists():
                return
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = Path(
                tempfile.mkdtemp(prefix=".publish-", dir=destination.parent)
            )
            outputs = (
                self._workspace_path(result.workspace_id)
                / "executions"
                / result.execution_id
                / "outputs"
            )
            try:
                for artifact in result.artifacts:
                    target = self._contained(
                        temporary / "files", artifact.relative_path
                    )
                    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    with (
                        self.open_generated_file(
                            outputs, artifact.relative_path
                        ) as source,
                        target.open("wb") as sink,
                    ):
                        digest = hashlib.sha256()
                        size = 0
                        while chunk := source.read(64 * 1024):
                            sink.write(chunk)
                            digest.update(chunk)
                            size += len(chunk)
                        sink.flush()
                        os.fsync(sink.fileno())
                    if (
                        digest.hexdigest() != artifact.sha256
                        or size != artifact.byte_length
                    ):
                        raise AnalysisWorkspaceError(
                            "published artifact content changed"
                        )
                _atomic_write(
                    temporary / "_receipt.json",
                    canonical_json_bytes(result.model_dump(mode="json")),
                )
                os.replace(temporary, destination)
            finally:
                if temporary.exists():
                    shutil.rmtree(temporary)

    def migrate_published_artifacts(self) -> None:
        """One-time promotion of existing results before scratch garbage collection."""
        marker = self.root / ".published-artifacts-v1"
        if marker.exists():
            return
        for receipt in self.root.glob("*/receipts/*.json"):
            result = AnalysisExecutionResult.model_validate_json(
                receipt.read_bytes(), strict=True
            )
            self._publish_artifacts(result)
        _atomic_write(marker, b"1\n")

    def published_artifacts(
        self, session_scope_id: str
    ) -> tuple[AnalysisStoredArtifact, ...]:
        artifacts: list[AnalysisStoredArtifact] = []
        root = self._workspace_path(session_scope_id) / "artifacts"
        with self._locked_sessions(session_scope_id):
            for path in sorted(root.glob("*/*/_receipt.json")):
                if path.parent.name.startswith(".publish-"):
                    continue
                result = AnalysisExecutionResult.model_validate_json(
                    path.read_bytes(), strict=True
                )
                artifacts.extend(
                    AnalysisStoredArtifact(
                        workspace_id=result.workspace_id,
                        execution_id=result.execution_id,
                        artifact=artifact,
                    )
                    for artifact in result.artifacts
                )
        return tuple(artifacts)

    def resolve_artifact(
        self,
        workspace_id: str,
        execution_id: str,
        artifact_id: str,
        *,
        expected_session_scope_id: str,
    ) -> tuple[AnalysisArtifact, BinaryIO]:
        directory = self._published_execution(
            expected_session_scope_id, workspace_id, execution_id
        )
        result = AnalysisExecutionResult.model_validate_json(
            (directory / "_receipt.json").read_bytes(), strict=True
        )
        if result.workspace_scope.session_scope_id != expected_session_scope_id:
            raise PermissionError("analysis artifact belongs to another session")
        artifact = next(
            (item for item in result.artifacts if item.artifact_id == artifact_id), None
        )
        if artifact is None:
            raise FileNotFoundError("analysis artifact does not exist")
        return artifact, self.open_generated_file(
            directory / "files", artifact.relative_path
        )

    def enforce_workspace_limit(self, workspace_id: str) -> None:
        workspace = self._workspace_path(workspace_id)
        size = _directory_size(workspace, stop_after=self.policy.max_workspace_bytes)
        if size > self.policy.max_workspace_bytes:
            raise AnalysisWorkspaceResourceLimitError(
                "analysis workspace exceeds the configured size limit"
            )

    def workspace_size_exceeded(self, workspace_id: str) -> bool:
        workspace = self._workspace_path(workspace_id)
        return (
            _directory_size(workspace, stop_after=self.policy.max_workspace_bytes)
            > self.policy.max_workspace_bytes
        )

    def workspaces_for_session(self, session_scope_id: str) -> tuple[str, ...]:
        matches: list[str] = []
        for candidate in self.root.iterdir():
            scope_path = candidate / "scope.json"
            if not candidate.is_dir() or not scope_path.exists():
                continue
            try:
                scope = AnalysisWorkspaceScope.model_validate_json(
                    scope_path.read_bytes(),
                    strict=True,
                )
            except (OSError, ValueError):
                continue
            if scope.session_scope_id == session_scope_id:
                matches.append(scope.workspace_id)
        if self._workspace_path(session_scope_id).exists():
            matches.append(session_scope_id)
        return tuple(sorted(matches))

    def delete_workspaces(self, workspace_ids: tuple[str, ...]) -> tuple[str, ...]:
        deleted: list[str] = []
        for workspace_id in workspace_ids:
            workspace = self._workspace_path(workspace_id)
            if workspace.exists():
                shutil.rmtree(workspace)
            deleted.append(workspace_id)
        for path in tuple(self._file_hashes):
            if any(
                path.is_relative_to(self._workspace_path(identifier))
                for identifier in workspace_ids
            ):
                del self._file_hashes[path]
        with self._session_locks_guard:
            for workspace_id in workspace_ids:
                self._session_locks.pop(workspace_id, None)
        return tuple(deleted)

    def _workspace_path(self, workspace_id: str) -> Path:
        candidate = (self.root / workspace_id).resolve()
        if candidate.parent != self.root:
            raise AnalysisWorkspaceError("analysis workspace identity escapes its root")
        return candidate

    @staticmethod
    def _contained(root: Path, relative_path: str) -> Path:
        candidate = root.joinpath(*Path(relative_path).parts).resolve()
        resolved_root = root.resolve()
        if not candidate.is_relative_to(resolved_root):
            raise AnalysisWorkspaceError("analysis path escapes its workspace")
        return candidate


__all__ = [
    "AnalysisWorkspaceBusyError",
    "AnalysisWorkspaceError",
    "AnalysisWorkspaceResourceLimitError",
    "AnalysisWorkspaceStore",
    "WorkspaceLayout",
]
