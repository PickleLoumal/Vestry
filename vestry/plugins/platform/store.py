"""Transactional actor state and bounded reachability-owned plugin storage."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
from collections import OrderedDict
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock, local
from typing import Any
from uuid import uuid4

from vestry.infrastructure.credentials import CredentialError, CredentialStore

from .models import (
    MAX_PREVIOUS_REVISIONS,
    ApprovalMode,
    CapabilityPolicy,
    Connection,
    ConnectionStatus,
    ConnectorBinding,
    ConnectorSpec,
    Installation,
    PackageRevision,
    PluginManifest,
    PluginPlatformError,
)
from .packages import PackageRepository
from .persistence import sync_directory

MAX_ACTOR_RECORD_BYTES = 32 * 1024 * 1024
MAX_RECORD_CACHE_BYTES = 32 * 1024 * 1024
MAX_CATALOG_BYTES = 16 * 1024 * 1024
MAX_ACTOR_CATALOG_BYTES = 64 * 1024 * 1024
MAX_ACTOR_PACKAGE_BYTES = 256 * 1024 * 1024
MAX_ACTOR_SECRET_BYTES = 8 * 1024 * 1024
MAX_ACTOR_CONNECTIONS = 2000
MAX_ACTOR_INSTALLATIONS = 2000


class PluginStore:
    def __init__(self, root: Path, encryption_key: str = ""):
        self.root = Path(root)
        self.packages = PackageRepository(self.root / "packages")
        self._secrets = CredentialStore(self.root / "secrets", encryption_key)
        self._mutation_lock = RLock()
        self._cache_lock = RLock()
        self._guard_state = local()
        self._cache: OrderedDict[str, tuple[tuple[int, int, int], dict]] = OrderedDict()
        self._cache_bytes = 0

    @staticmethod
    def _actor_key(actor: str) -> str:
        if not actor or not actor.strip():
            raise PluginPlatformError("plugin_authentication_required")
        return hashlib.sha256(actor.encode()).hexdigest()

    def _path(self, actor: str) -> Path:
        return self.root / "actors" / (self._actor_key(actor) + ".json")

    @contextmanager
    def _mutation(self) -> Iterator[None]:
        """One cross-process commit/GC lock; reads do not take this lock."""
        import fcntl

        with self._mutation_lock:
            depth = getattr(self._guard_state, "depth", 0)
            self._guard_state.depth = depth + 1
            try:
                if depth:
                    yield
                    return
                locks = self.root / "locks"
                locks.mkdir(parents=True, exist_ok=True, mode=0o700)
                with (locks / "platform.lock").open("a+b") as handle:
                    os.chmod(handle.name, 0o600)
                    fcntl.flock(handle, fcntl.LOCK_EX)
                    try:
                        yield
                    finally:
                        fcntl.flock(handle, fcntl.LOCK_UN)
            finally:
                self._guard_state.depth = depth

    def _discard_cached(self, actor: str) -> None:
        with self._cache_lock:
            old = self._cache.pop(actor, None)
            if old is not None:
                self._cache_bytes -= old[0][2]

    def _read(self, actor: str) -> dict[str, Any]:
        path = self._path(actor)
        try:
            stat = path.stat()
            fingerprint = (stat.st_ino, stat.st_mtime_ns, stat.st_size)
            with self._cache_lock:
                cached = self._cache.get(actor)
                if cached is not None and cached[0] == fingerprint:
                    self._cache.move_to_end(actor)
                    return cached[1]
            if stat.st_size > MAX_ACTOR_RECORD_BYTES:
                raise PluginPlatformError("plugin_state_too_large")
            record = json.loads(path.read_bytes())
            if not isinstance(record, dict) or record.get("owner_id") != actor:
                raise ValueError
            if not all(
                isinstance(record.get(key), int)
                for key in ("generation", "capability_generation")
            ):
                raise ValueError
            for value in record["installations"].values():
                if Installation.model_validate(value).owner_id != actor:
                    raise ValueError
            for value in record["connections"].values():
                if Connection.model_validate(value).owner_id != actor:
                    raise ValueError
            with self._cache_lock:
                self._discard_cached(actor)
                self._cache[actor] = (fingerprint, record)
                self._cache_bytes += stat.st_size
                while (
                    len(self._cache) > 256 or self._cache_bytes > MAX_RECORD_CACHE_BYTES
                ):
                    _, removed = self._cache.popitem(last=False)
                    self._cache_bytes -= removed[0][2]
            return record
        except FileNotFoundError:
            return {
                "owner_id": actor,
                "generation": 0,
                "capability_generation": 0,
                "installations": {},
                "connections": {},
            }
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            raise PluginPlatformError("plugin_state_unreadable") from None

    @staticmethod
    def _atomic_write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor, temporary = tempfile.mkstemp(prefix=".stage-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
            sync_directory(path.parent)
        finally:
            Path(temporary).unlink(missing_ok=True)

    def _write(
        self, actor: str, record: dict, *, capabilities_changed: bool = True
    ) -> None:
        if len(record["installations"]) > MAX_ACTOR_INSTALLATIONS:
            raise PluginPlatformError("plugin_installation_quota_exceeded")
        if len(record["connections"]) > MAX_ACTOR_CONNECTIONS:
            raise PluginPlatformError("plugin_connection_quota_exceeded")
        record["generation"] += 1
        if capabilities_changed:
            record["capability_generation"] += 1
        encoded = json.dumps(
            record, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
        if len(encoded) > MAX_ACTOR_RECORD_BYTES:
            raise PluginPlatformError("plugin_state_too_large")
        self._atomic_write(self._path(actor), encoded)
        self._discard_cached(actor)

    @contextmanager
    def _transaction(self, actor: str):
        self._actor_key(actor)
        with self._mutation():
            yield copy.deepcopy(self._read(actor))

    def generation(self, actor: str) -> int:
        return self._read(actor)["generation"]

    def capability_generation(self, actor: str) -> int:
        return self._read(actor)["capability_generation"]

    def actor_snapshot(
        self, actor: str
    ) -> tuple[int, tuple[Installation, ...], dict[str, Connection]]:
        record = self._read(actor)
        return (
            record["capability_generation"],
            tuple(
                Installation.model_validate(value)
                for value in record["installations"].values()
            ),
            {
                key: Connection.model_validate(value)
                for key, value in record["connections"].items()
            },
        )

    def get_revision(self, revision_id: str) -> PackageRevision:
        return self.packages.get(revision_id)

    def package_path(self, revision_id: str) -> Path:
        return self.packages.directory(revision_id)

    def list_installations(self, actor: str) -> tuple[Installation, ...]:
        return tuple(
            Installation.model_validate(value)
            for _, value in sorted(self._read(actor)["installations"].items())
        )

    def get_installation(self, actor: str, installation_id: str) -> Installation:
        return self._installation(self._read(actor), installation_id)

    @contextmanager
    def _package_lifecycle(self) -> Iterator[None]:
        with self._mutation():
            try:
                yield
            finally:
                self.collect_garbage()

    def install_manifest(
        self,
        actor: str,
        manifest: PluginManifest,
        *,
        source: str = "local",
        scope_id: str = "personal",
    ) -> Installation:
        with self._package_lifecycle():
            revision = self.packages.prepare(manifest, source=source)
            return self._install_revision(actor, revision.revision_id, scope_id)

    def install_bundle(
        self,
        actor: str,
        archive: bytes,
        *,
        source: str = "local:zip",
        scope_id: str = "personal",
        validate_manifest: Callable[[PluginManifest], None] | None = None,
    ) -> Installation:
        with self._package_lifecycle():
            revision = self.packages.import_zip(archive, source=source)
            if validate_manifest is not None:
                validate_manifest(revision.manifest)
            return self._install_revision(actor, revision.revision_id, scope_id)

    @staticmethod
    def _revision_refs(record: dict) -> set[str]:
        return {
            revision
            for item in record["installations"].values()
            for revision in (item["revision_id"], *item["previous_revisions"])
        }

    def _check_package_quota(self, record: dict) -> None:
        total = sum(
            self.get_revision(key).size_bytes for key in self._revision_refs(record)
        )
        if total > MAX_ACTOR_PACKAGE_BYTES:
            raise PluginPlatformError("plugin_package_quota_exceeded")

    def install_revision(
        self, actor: str, revision_id: str, *, scope_id: str = "personal"
    ) -> Installation:
        with self._package_lifecycle():
            return self._install_revision(actor, revision_id, scope_id)

    def _install_revision(
        self, actor: str, revision_id: str, scope_id: str
    ) -> Installation:
        with self._transaction(actor) as record:
            revision = self.get_revision(revision_id)
            previous = next(
                (
                    Installation.model_validate(item)
                    for item in record["installations"].values()
                    if item["package_id"] == revision.manifest.package_id
                    and item["scope_id"] == scope_id
                ),
                None,
            )
            installed = (
                self._activated(previous, revision)
                if previous
                else Installation(
                    id=uuid4().hex,
                    owner_id=actor,
                    scope_id=scope_id,
                    package_id=revision.manifest.package_id,
                    revision_id=revision_id,
                )
            )
            record["installations"][installed.id] = installed.model_dump(mode="json")
            self._check_package_quota(record)
            self._write(actor, record)
            return installed

    def _activated(
        self, previous: Installation, revision: PackageRevision
    ) -> Installation:
        if previous.package_id != revision.manifest.package_id:
            raise PluginPlatformError("plugin_package_mismatch")
        old = self.get_revision(previous.revision_id).manifest
        old_connectors = {item.id: item for item in old.connectors}
        compatible = {
            item.id
            for item in revision.manifest.connectors
            if item.id in old_connectors
            and item.transport == old_connectors[item.id].transport
        }
        history = previous.previous_revisions
        if previous.revision_id != revision.revision_id:
            history = (*history, previous.revision_id)[-MAX_PREVIOUS_REVISIONS:]
        return previous.model_copy(
            update={
                "revision_id": revision.revision_id,
                "previous_revisions": history,
                "status": "installed",
                "error_code": None,
                "bindings": tuple(
                    binding
                    for binding in previous.bindings
                    if binding.connector_id in compatible
                ),
                "generation": previous.generation + 1,
            }
        )

    def activate_revision(
        self,
        actor: str,
        installation_id: str,
        revision_id: str,
        *,
        expected_generation: int,
    ) -> Installation:
        with self._transaction(actor) as record:
            revision = self.get_revision(revision_id)
            previous = self._installation(record, installation_id)
            self._check_revision(
                previous.generation, expected_generation, "installation"
            )
            installed = self._activated(previous, revision)
            record["installations"][installation_id] = installed.model_dump(mode="json")
            self._check_package_quota(record)
            self._write(actor, record)
            self.collect_garbage()
            return installed

    @staticmethod
    def _installation(record: dict, installation_id: str) -> Installation:
        value = record["installations"].get(installation_id)
        if value is None:
            raise PluginPlatformError("plugin_installation_not_found")
        return Installation.model_validate(value)

    def rollback(
        self,
        actor: str,
        installation_id: str,
        *,
        expected_generation: int,
    ) -> Installation:
        with self._transaction(actor) as record:
            previous = self._installation(record, installation_id)
            self._check_revision(
                previous.generation, expected_generation, "installation"
            )
            if not previous.previous_revisions:
                raise PluginPlatformError("plugin_rollback_unavailable")
            revision = self.get_revision(previous.previous_revisions[-1])
            installed = self._activated(previous, revision).model_copy(
                update={
                    "previous_revisions": previous.previous_revisions[:-1],
                }
            )
            record["installations"][installation_id] = installed.model_dump(mode="json")
            self._write(actor, record)
            self.collect_garbage()
            return installed

    def set_enabled(
        self,
        actor: str,
        installation_id: str,
        enabled: bool,
        *,
        expected_generation: int,
    ) -> Installation:
        with self._transaction(actor) as record:
            previous = self._installation(record, installation_id)
            self._check_revision(
                previous.generation, expected_generation, "installation"
            )
            if enabled and previous.status == "quarantined":
                raise PluginPlatformError("plugin_quarantined")
            installed = previous.model_copy(
                update={
                    "enabled": enabled,
                    "generation": previous.generation + 1,
                }
            )
            record["installations"][installation_id] = installed.model_dump(mode="json")
            self._write(actor, record)
            return installed

    def quarantine(
        self, actor: str, installation_id: str, error_code: str = "plugin_invalid"
    ) -> Installation:
        if not error_code.isidentifier() or len(error_code) > 128:
            raise PluginPlatformError("invalid_plugin_error_code")
        with self._transaction(actor) as record:
            previous = self._installation(record, installation_id)
            installed = previous.model_copy(
                update={
                    "status": "quarantined",
                    "error_code": error_code,
                    "generation": previous.generation + 1,
                }
            )
            record["installations"][installation_id] = installed.model_dump(mode="json")
            self._write(actor, record)
            return installed

    def uninstall(
        self,
        actor: str,
        installation_id: str,
        *,
        expected_generation: int,
    ) -> None:
        with self._transaction(actor) as record:
            previous = self._installation(record, installation_id)
            self._check_revision(
                previous.generation, expected_generation, "installation"
            )
            del record["installations"][installation_id]
            self._write(actor, record)
            self.collect_garbage()

    def list_connections(self, actor: str) -> tuple[Connection, ...]:
        return tuple(
            Connection.model_validate(value)
            for _, value in sorted(self._read(actor)["connections"].items())
        )

    @staticmethod
    def _connection(record: dict, connection_id: str) -> Connection:
        value = record["connections"].get(connection_id)
        if value is None:
            raise PluginPlatformError("plugin_connection_not_found")
        return Connection.model_validate(value)

    def get_connection(self, actor: str, connection_id: str) -> Connection:
        return self._connection(self._read(actor), connection_id)

    @staticmethod
    def _check_revision(actual: int, expected: int | None, entity: str) -> None:
        if expected is None:
            raise PluginPlatformError(f"plugin_{entity}_revision_required")
        if actual != expected:
            raise PluginPlatformError(f"plugin_{entity}_changed")

    def _bind(
        self,
        record: dict,
        installation_id: str,
        connection: Connection,
        expected_generation: int,
    ) -> Installation:
        installed = self._installation(record, installation_id)
        self._check_revision(installed.generation, expected_generation, "installation")
        manifest = self.get_revision(installed.revision_id).manifest
        spec = next(
            (
                item
                for item in manifest.connectors
                if item.id == connection.connector_id
            ),
            None,
        )
        if spec is None or spec.transport != connection.transport:
            raise PluginPlatformError("plugin_connector_mismatch")
        bindings = tuple(
            item
            for item in installed.bindings
            if item.connector_id != connection.connector_id
        )
        installed = installed.model_copy(
            update={
                "bindings": (
                    *bindings,
                    ConnectorBinding(
                        connector_id=connection.connector_id,
                        connection_id=connection.id,
                    ),
                ),
                "generation": installed.generation + 1,
            }
        )
        record["installations"][installation_id] = installed.model_dump(mode="json")
        return installed

    def configure_connection(
        self,
        actor: str,
        connector: ConnectorSpec,
        *,
        connection_id: str | None = None,
        expected_revision: int | None = None,
        installation_id: str | None = None,
        expected_installation_generation: int | None = None,
        account_label: str = "",
        credentials: dict[str, str] | None = None,
        approval_mode: ApprovalMode = "prompt",
        tool_policy: CapabilityPolicy | None = None,
    ) -> Connection:
        with self._transaction(actor) as record:
            previous = (
                self._connection(record, connection_id) if connection_id else None
            )
            if previous is not None:
                self._check_revision(previous.revision, expected_revision, "connection")
                if (previous.connector_id, previous.transport) != (
                    connector.id,
                    connector.transport,
                ):
                    raise PluginPlatformError("plugin_connector_mismatch")
            secret_ref = previous.secret_ref if previous else None
            if credentials is not None:
                self._validate_credentials(credentials)
                secret_ref = uuid4().hex
            connection = Connection(
                **{**connector.model_dump(), "id": connection_id or uuid4().hex},
                owner_id=actor,
                connector_id=connector.id,
                account_label=account_label,
                secret_ref=secret_ref,
                approval_mode=approval_mode,
                tool_policy=tool_policy
                if tool_policy is not None
                else (previous.tool_policy if previous else CapabilityPolicy()),
                revision=previous.revision + 1 if previous else 1,
            )
            record["connections"][connection.id] = connection.model_dump(mode="json")
            if installation_id is not None:
                if expected_installation_generation is None:
                    raise PluginPlatformError("plugin_installation_revision_required")
                self._bind(
                    record,
                    installation_id,
                    connection,
                    expected_installation_generation,
                )
            staged_secret = credentials is not None
            try:
                if staged_secret:
                    self._secrets.write(actor + "\x00" + secret_ref, credentials)
                    # CredentialStore's encrypted file is immutable after staging.
                    with self._secrets._path(actor + "\x00" + secret_ref).open(
                        "rb"
                    ) as saved:
                        os.fsync(saved.fileno())
                    sync_directory(self._secrets.root)
                    self._check_secret_quota(actor, record)
                self._write(actor, record)
            except CredentialError:
                raise PluginPlatformError("plugin_secure_storage_unavailable") from None
            finally:
                # Inspect the committed actor state, never the uncommitted copy.
                committed = self._read(actor)
                self._prune_secrets(
                    actor,
                    committed,
                    {secret_ref, previous.secret_ref if previous else None},
                )
                self._prune_catalogs(actor, committed)
            return connection

    def bind_connection(
        self,
        actor: str,
        installation_id: str,
        connector_id: str,
        connection_id: str,
        *,
        expected_installation_generation: int,
        expected_connection_revision: int,
    ) -> Installation:
        with self._transaction(actor) as record:
            connection = self._connection(record, connection_id)
            if connection.connector_id != connector_id:
                raise PluginPlatformError("plugin_connector_mismatch")
            self._check_revision(
                connection.revision, expected_connection_revision, "connection"
            )
            installed = self._bind(
                record, installation_id, connection, expected_installation_generation
            )
            self._write(actor, record)
            return installed

    def disconnect(
        self, actor: str, connection_id: str, *, expected_revision: int
    ) -> Connection:
        with self._transaction(actor) as record:
            previous = self._connection(record, connection_id)
            self._check_revision(previous.revision, expected_revision, "connection")
            connection = previous.model_copy(
                update={
                    "enabled": False,
                    "status": "disconnected",
                    "revision": previous.revision + 1,
                    "secret_ref": None,
                }
            )
            record["connections"][connection_id] = connection.model_dump(mode="json")
            self._write(actor, record)
            self._prune_secrets(actor, record, {previous.secret_ref})
            self._prune_catalogs(actor, record)
            return connection

    def set_connection_status(
        self,
        actor: str,
        connection_id: str,
        status: ConnectionStatus,
        error_code: str | None = None,
        *,
        expected_revision: int,
    ) -> Connection:
        if error_code is not None and (
            not error_code.isidentifier() or len(error_code) > 128
        ):
            raise PluginPlatformError("invalid_plugin_error_code")
        with self._transaction(actor) as record:
            previous = self._connection(record, connection_id)
            self._check_revision(previous.revision, expected_revision, "connection")
            connection = Connection.model_validate(
                {
                    **previous.model_dump(),
                    "status": status,
                    "error_code": error_code,
                }
            )
            record["connections"][connection_id] = connection.model_dump(mode="json")
            self._write(actor, record, capabilities_changed=False)
            return connection

    @staticmethod
    def _validate_credentials(value: dict[str, str]) -> None:
        if not isinstance(value, dict) or any(
            not isinstance(key, str) or not isinstance(item, str)
            for key, item in value.items()
        ):
            raise PluginPlatformError("invalid_plugin_credentials")
        if len(json.dumps(value).encode()) > 64 * 1024:
            raise PluginPlatformError("plugin_credentials_too_large")

    def resolve_secret(self, actor: str, secret_ref: str) -> dict[str, str]:
        self._actor_key(actor)
        try:
            result = self._secrets.read(actor + "\x00" + secret_ref)
        except CredentialError:
            raise PluginPlatformError("plugin_credentials_unavailable") from None
        if result is None:
            raise PluginPlatformError("plugin_credentials_unavailable")
        return result

    def catalog_path(self, actor: str, connection: Connection) -> Path:
        key = hashlib.sha256(
            f"{connection.id}:{connection.revision}".encode()
        ).hexdigest()
        return self.root / "catalogs" / self._actor_key(actor) / (key + ".json")

    def read_catalog(self, actor: str, connection: Connection) -> bytes | None:
        path = self.catalog_path(actor, connection)
        try:
            with path.open("rb") as source:
                data = source.read(MAX_CATALOG_BYTES + 1)
        except FileNotFoundError:
            return None
        if len(data) > MAX_CATALOG_BYTES:
            raise PluginPlatformError("plugin_catalog_too_large")
        return data

    def save_catalog(self, actor: str, connection: Connection, data: bytes) -> None:
        if len(data) > MAX_CATALOG_BYTES:
            raise PluginPlatformError("plugin_catalog_too_large")
        with self._mutation():
            current = self.get_connection(actor, connection.id)
            self._check_revision(current.revision, connection.revision, "connection")
            if not current.enabled:
                raise PluginPlatformError("plugin_connection_unavailable")
            path = self.catalog_path(actor, connection)
            self._atomic_write(path, data)
            candidates = sorted(
                path.parent.glob("*.json"), key=lambda item: item.stat().st_mtime_ns
            )
            total = sum(item.stat().st_size for item in candidates)
            for item in candidates:
                if total <= MAX_ACTOR_CATALOG_BYTES:
                    break
                total -= item.stat().st_size
                item.unlink()

    def _prune_secrets(
        self, actor: str, record: dict, candidates: set[str | None]
    ) -> None:
        live = {item.get("secret_ref") for item in record["connections"].values()}
        for reference in candidates - live - {None}:
            self._secrets.delete(actor + "\x00" + reference)

    def _check_secret_quota(self, actor: str, record: dict) -> None:
        references = {
            item["secret_ref"]
            for item in record["connections"].values()
            if item["secret_ref"]
        }
        total = sum(
            self._secrets._path(actor + "\x00" + reference).stat().st_size
            for reference in references
        )
        if total > MAX_ACTOR_SECRET_BYTES:
            raise PluginPlatformError("plugin_credentials_quota_exceeded")

    def _prune_catalogs(self, actor: str, record: dict) -> None:
        live = {
            self.catalog_path(actor, Connection.model_validate(item))
            for item in record["connections"].values()
            if item["enabled"]
        }
        folder = self.root / "catalogs" / self._actor_key(actor)
        for path in folder.iterdir() if folder.exists() else ():
            if path not in live:
                path.unlink()

    def collect_garbage(self) -> None:
        """Reclaim unreachable content while activation commits are excluded."""
        with self._mutation():
            revisions: set[str] = set()
            live_secrets: set[Path] = set()
            for path in (self.root / "actors").glob("*.json"):
                raw = json.loads(path.read_bytes())
                record = self._read(raw["owner_id"])
                revisions.update(self._revision_refs(record))
                live_secrets.update(
                    self._secrets._path(
                        record["owner_id"] + "\x00" + item["secret_ref"]
                    )
                    for item in record["connections"].values()
                    if item["secret_ref"]
                )
                self._prune_catalogs(record["owner_id"], record)
            for path in (
                self.packages.root.iterdir() if self.packages.root.exists() else ()
            ):
                if path.is_dir() and (
                    path.name.startswith(".stage-") or path.name not in revisions
                ):
                    shutil.rmtree(path)
                    self.packages.evict(path.name)
            for path in (
                self._secrets.root.iterdir() if self._secrets.root.exists() else ()
            ):
                if path not in live_secrets:
                    path.unlink()
            for path in (self.root / "actors").glob(".stage-*"):
                path.unlink()
