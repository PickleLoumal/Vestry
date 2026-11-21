"""Actor-scoped, metadata-only plugin views and lazy MCP execution.

The manager owns live catalogs; the store owns durable catalogs. Derived views
retain one current version per actor/scope and reuse validated component contracts.
CPU and filesystem work runs outside the event loop. No discovery occurs here.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import asdict, dataclass, replace
from functools import lru_cache
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit

from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_pool import (
    ToolExecutionSnapshot,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_search import CapabilitySearchHandler

from .adapter import McpBinding, build_mcp_tools, unsupported_mcp_tools
from .cache import WeightedCache
from .models import Connection, PluginPlatformError
from .store import PluginStore
from .transport import (
    ConnectionIdentity,
    McpConnectionManager,
    ToolCatalog,
    TransportConfig,
)


@dataclass(frozen=True, slots=True)
class _View:
    base: object
    version: tuple[int, ...]
    value: object


@dataclass(frozen=True, slots=True)
class _Component:
    binding: McpBinding
    config: TransportConfig
    catalog: ToolCatalog | None
    connection: Connection


@dataclass(frozen=True, slots=True)
class _CompiledComponent:
    version: tuple[McpBinding, str, str]
    definitions: tuple[ToolDef, ...]
    size: int


class PluginPlatform:
    def __init__(
        self,
        store: PluginStore,
        manager: McpConnectionManager | None = None,
        *,
        local_execution_allowed: bool = False,
        allowed_http_hosts: tuple[str, ...] = (),
        allowed_env_refs: tuple[str, ...] = (),
    ):
        self.store = store
        self.manager = manager or McpConnectionManager()
        self.local_execution_allowed = local_execution_allowed
        self.allowed_http_hosts = frozenset(host.lower() for host in allowed_http_hosts)
        self.allowed_env_refs = frozenset(allowed_env_refs)
        # Budgets account for retained serialized contracts with a 4x allocation
        # allowance, not Python RSS. Shared native definitions are excluded.
        self._registries = WeightedCache(max_entries=32, max_bytes=256 * 1024 * 1024)
        self._components = WeightedCache(max_entries=4096, max_bytes=128 * 1024 * 1024)
        self._skills = WeightedCache(max_entries=32, max_bytes=16 * 1024 * 1024)
        self._skill_build_lock = RLock()
        self._build_slots = asyncio.Semaphore(2)
        self._builds: dict[tuple, asyncio.Task] = {}
        self._startup: asyncio.Task | None = None

    async def start(self) -> None:
        if self._startup is None:
            self._startup = asyncio.create_task(
                asyncio.to_thread(self.store.collect_garbage)
            )
        await asyncio.shield(self._startup)

    def validate_connection(self, connection: Connection) -> None:
        if (
            connection.transport == "stdio" or connection.env_refs
        ) and not self.local_execution_allowed:
            raise PluginPlatformError("plugin_local_execution_unavailable")
        if connection.transport == "http" and not self.local_execution_allowed:
            parsed = urlsplit(connection.url or "")
            # Hosted service operators explicitly own outbound destinations. User
            # installation cannot turn the backend into a private-network proxy.
            if (
                parsed.scheme != "https"
                or (parsed.hostname or "").lower() not in self.allowed_http_hosts
            ):
                raise PluginPlatformError("plugin_http_destination_not_allowed")

    def _config(self, actor: str, connection: Connection) -> TransportConfig:
        self.validate_connection(connection)
        if connection.owner_id != actor or not connection.enabled:
            raise PluginPlatformError("plugin_connection_unavailable")
        env = dict(connection.env)
        for name, reference in connection.env_refs.items():
            if reference not in self.allowed_env_refs:
                raise PluginPlatformError("plugin_environment_reference_not_allowed")
            if reference not in os.environ:
                raise PluginPlatformError("plugin_environment_reference_unavailable")
            env[name] = os.environ[reference]
        credentials = (
            self.store.resolve_secret(actor, connection.secret_ref)
            if connection.secret_ref
            else {}
        )
        headers = {}
        if credentials.get("bearer_token"):
            headers["Authorization"] = "Bearer " + credentials["bearer_token"]
        # Explicit credential keys for stdio never appear in package metadata.
        env.update(
            {
                key.removeprefix("env:"): value
                for key, value in credentials.items()
                if key.startswith("env:")
            }
        )
        return TransportConfig(
            transport=connection.transport,
            command=connection.command,
            args=connection.args,
            url=connection.url,
            env=env,
            headers=headers,
            startup_timeout_seconds=connection.startup_timeout_seconds,
            call_timeout_seconds=connection.call_timeout_seconds,
        )

    async def refresh_connection(self, actor: str, connection_id: str) -> dict:
        connection = await asyncio.to_thread(
            self.store.get_connection, actor, connection_id
        )
        identity = ConnectionIdentity(
            actor,
            connection.id,
            connection.revision,
            connection.revision,
            "catalog-discovery",
        )
        try:
            config = await asyncio.to_thread(self._config, actor, connection)
            catalog = await self.manager.discover(identity, config, refresh=True)
            binding = McpBinding(
                actor_id=actor,
                package_id="catalog-validation",
                installation_id=connection.id,
                installation_revision="0" * 64,
                connector_id=connection.connector_id,
                connection_id=connection.id,
                connection_revision=connection.revision,
            )

            def validate_and_save():
                registry = ToolRegistry(
                    tool_defs=build_mcp_tools(
                        self.manager,
                        binding,
                        config,
                        catalog,
                        authorize=lambda _binding, _name: PermissionDecision.deny(),
                    )
                )
                registry.validate_contracts()
                self.store.save_catalog(
                    actor,
                    connection,
                    json.dumps(
                        catalog.to_payload(), ensure_ascii=False, separators=(",", ":")
                    ).encode(),
                )

            await asyncio.to_thread(validate_and_save)
            unsupported = unsupported_mcp_tools(catalog)
            status = (
                "unsupported"
                if catalog.tools and len(unsupported) == len(catalog.tools)
                else "ready"
            )
            await asyncio.to_thread(
                self.store.set_connection_status,
                actor,
                connection.id,
                status,
                error_code="plugin_task_protocol_unsupported"
                if status == "unsupported"
                else None,
                expected_revision=connection.revision,
            )
            return {
                "status": status,
                "tools": len(catalog.tools) - len(unsupported),
                "revision": catalog.revision,
                "unsupported_tools": unsupported,
            }
        except Exception as exc:
            code = (
                exc.code
                if isinstance(exc, PluginPlatformError)
                else "plugin_discovery_failed"
            )
            # Status writes are observations with revision CAS, so an old request
            # cannot mark a newly configured endpoint as failed or ready.
            await asyncio.to_thread(
                self.store.set_connection_status,
                actor,
                connection.id,
                "error",
                error_code=code,
                expected_revision=connection.revision,
            )
            raise PluginPlatformError(code) from None

    async def refresh(self, actor: str, installation_id: str) -> dict:
        installation = await asyncio.to_thread(
            self.store.get_installation, actor, installation_id
        )
        if not installation.enabled or installation.status != "installed":
            raise PluginPlatformError("plugin_installation_unavailable")
        results = [
            await self.refresh_connection(actor, binding.connection_id)
            for binding in installation.bindings
        ]
        revision = await asyncio.to_thread(
            self.store.get_revision, installation.revision_id
        )
        manifest = revision.manifest
        missing = len(installation.bindings) < len(manifest.connectors)
        status = (
            "needs_connection"
            if missing
            else (
                "unsupported"
                if any(result["status"] == "unsupported" for result in results)
                else "ready"
            )
        )
        return {"status": status, "tools": sum(result["tools"] for result in results)}

    def _authorize(self, binding: McpBinding, remote_name: str) -> PermissionDecision:
        try:
            installation = self.store.get_installation(
                binding.actor_id, binding.installation_id
            )
            connection = self.store.get_connection(
                binding.actor_id, binding.connection_id
            )
            self.validate_connection(connection)
            if (
                not installation.enabled
                or installation.status != "installed"
                or installation.revision_id != binding.installation_revision
                or installation.generation != binding.installation_generation
                or not connection.enabled
                or connection.revision != binding.connection_revision
                or not any(
                    item.connector_id == binding.connector_id
                    and item.connection_id == binding.connection_id
                    for item in installation.bindings
                )
                or not connection.tool_policy.allows(remote_name)
            ):
                return PermissionDecision.deny(
                    reason="Plugin binding or capability permission changed."
                )
            mode = connection.tool_policy.approval_for(
                remote_name, connection.approval_mode
            )
            if mode == "approve":
                return PermissionDecision.allow()
            return PermissionDecision.ask(
                reason="This external plugin action requires approval."
            )
        except PluginPlatformError:
            return PermissionDecision.deny(
                reason="Plugin connection is no longer available."
            )

    def _version(self, actor: str) -> tuple[int, int]:
        return self.store.capability_generation(
            actor
        ), self.manager.actor_catalog_revision(actor)

    def _prepare_components(
        self, actor, scope_id, installations, connections, catalogs
    ):
        prepared = []
        live_keys = set()
        for installation in installations:
            if not installation.enabled or installation.status != "installed":
                continue
            # Retain components used by another scope's current view.
            live_keys.update(
                (actor, installation.id, part.connector_id)
                for part in installation.bindings
                if (bound := connections.get(part.connection_id)) is not None
                and bound.enabled
            )
            if installation.scope_id not in {"personal", scope_id}:
                continue
            try:
                revision = self.store.get_revision(installation.revision_id)
            except PluginPlatformError:
                continue
            for part in installation.bindings:
                connection = connections.get(part.connection_id)
                if connection is None or not connection.enabled:
                    continue
                try:
                    config = self._config(actor, connection)
                except PluginPlatformError:
                    continue
                binding = McpBinding(
                    actor_id=actor,
                    package_id=installation.package_id,
                    package_name=revision.manifest.name,
                    installation_id=installation.id,
                    installation_revision=installation.revision_id,
                    installation_generation=installation.generation,
                    connector_id=part.connector_id,
                    connection_id=connection.id,
                    connection_revision=connection.revision,
                    account_label=connection.account_label,
                )
                known_revision = self.manager.known_catalog_revision(
                    binding.identity("catalog-cache"), config
                )
                cached = self._components.get(
                    (actor, installation.id, part.connector_id)
                )
                if cached is not None and cached.version == (
                    binding,
                    known_revision,
                    config.fingerprint(),
                ):
                    # Payload eviction does not invalidate compiled contracts.
                    # The surrounding publication CAS protects this ledger read.
                    prepared.append(cached)
                    continue
                catalog = catalogs.get(connection.id)
                if catalog is None:
                    try:
                        payload = self.store.read_catalog(actor, connection)
                        if payload is not None:
                            catalog = ToolCatalog.from_payload(json.loads(payload))
                    except (
                        OSError,
                        PluginPlatformError,
                        ValueError,
                        KeyError,
                        TypeError,
                    ):
                        # Invalid durable metadata has the same availability as
                        # a missing cache; live discovery remains authoritative.
                        catalog = None
                prepared.append(
                    _Component(
                        binding=binding,
                        config=config,
                        catalog=catalog,
                        connection=connection,
                    )
                )
        self._components.discard_where(
            lambda key: key[0] == actor and key not in live_keys
        )
        return prepared

    def _compile_registry(self, base: ToolRegistry, components):
        extra = []
        total_size = 0
        for part in components:
            if isinstance(part, _CompiledComponent):
                compiled = part
            else:
                binding = part.binding
                filtered = replace(
                    part.catalog,
                    tools=tuple(
                        tool
                        for tool in part.catalog.tools
                        if part.connection.tool_policy.allows(tool.name)
                    ),
                )
                try:
                    candidate = ToolRegistry(
                        tool_defs=build_mcp_tools(
                            self.manager,
                            binding,
                            part.config,
                            filtered,
                            authorize=self._authorize,
                        )
                    )
                    candidate.validate_contracts()
                except (PluginPlatformError, ValueError, TypeError):
                    continue
                size = 1024 + 4 * len(
                    json.dumps(
                        {
                            "catalog": filtered.to_payload(),
                            "binding": asdict(binding),
                            "config": asdict(part.config),
                        },
                        ensure_ascii=False,
                    ).encode()
                )
                compiled = _CompiledComponent(
                    version=(binding, part.catalog.revision, part.config.fingerprint()),
                    definitions=candidate.tool_defs,
                    size=size,
                )
                self._components.put(
                    (binding.actor_id, binding.installation_id, binding.connector_id),
                    compiled,
                    size,
                )
            extra.extend(compiled.definitions)
            total_size += compiled.size
        if not extra:
            return base, 256
        handler = CapabilitySearchHandler()
        search = base.get("tool_search")
        tools = tuple(tool for tool in base.tool_defs if tool.name != "tool_search")
        if search is not None:
            search = replace(search, handler=handler)
        result = ToolRegistry(
            tool_defs=(*tools, *extra, *((search,) if search else ()))
        )
        handler.bind_registry(result)
        result.validate_contracts()
        return result, total_size + 1024

    async def _build_registry(self, base, actor, scope_id):
        async with self._build_slots:
            await self.start()
            # Publication is conditional on the same control-plane and catalog
            # versions that produced the view. Sustained churn is backpressure.
            for _ in range(3):
                generation, installations, connections = await asyncio.to_thread(
                    self.store.actor_snapshot, actor
                )
                catalog_version = self.manager.actor_catalog_revision(actor)
                catalogs = {
                    connection.id: self.manager.latest_catalog(
                        actor, connection.id, connection.revision
                    )
                    for connection in connections.values()
                }
                parts = await asyncio.to_thread(
                    self._prepare_components,
                    actor,
                    scope_id,
                    installations,
                    connections,
                    catalogs,
                )
                if self._version(actor) != (generation, catalog_version):
                    continue
                current_parts = []
                complete = True
                for part in parts:
                    if isinstance(part, _CompiledComponent):
                        current_parts.append(part)
                        continue
                    if part.catalog is None:
                        if (
                            self.manager.known_catalog_revision(
                                part.binding.identity("catalog-cache"), part.config
                            )
                            is not None
                        ):
                            complete = False
                        continue
                    if catalogs.get(part.connection.id) is None:
                        restored = self.manager.seed_catalog(
                            part.binding.identity("catalog-cache"),
                            part.config,
                            part.catalog,
                        )
                        if restored is None:
                            complete = False
                            continue
                    current_parts.append(part)
                version = (generation, self.manager.actor_catalog_revision(actor))
                registry, size = await asyncio.to_thread(
                    self._compile_registry, base, current_parts
                )
                if self._version(actor) == version:
                    # A rejected disk seed is known to omit a newer capability
                    # set. Do not cache that omission: restoring the same live
                    # revision deliberately does not publish another revision.
                    if complete:
                        self._registries.put(
                            (actor, scope_id), _View(base, version, registry), size
                        )
                    return registry
            raise PluginPlatformError("plugin_catalog_changing")

    async def extend_registry(
        self, base: ToolRegistry, actor: str, *, scope_id: str = "personal"
    ) -> ToolRegistry:
        if not actor or actor == "anonymous":
            return base
        cached = self._registries.get((actor, scope_id))
        if (
            cached is not None
            and cached.base is base
            and cached.version == self._version(actor)
        ):
            return cached.value
        key = (actor, scope_id, id(base))
        task = self._builds.get(key)
        if task is None:
            if len(self._builds) >= 32:
                raise PluginPlatformError("plugin_catalog_busy")
            task = asyncio.create_task(self._build_registry(base, actor, scope_id))
            self._builds[key] = task

            def finished(completed):
                self._builds.pop(key, None)
                if not completed.cancelled():
                    completed.exception()

            task.add_done_callback(finished)
        return await asyncio.shield(task)

    async def extend_snapshot(
        self, snapshot: ToolExecutionSnapshot, actor: str, *, scope_id: str = "personal"
    ) -> ToolExecutionSnapshot:
        registry = await self.extend_registry(
            snapshot.registry, actor, scope_id=scope_id
        )
        if registry is snapshot.registry:
            return snapshot
        return compile_tool_execution_snapshot(registry, snapshot.request)

    async def prepare_skills(self, actor: str, base, *, scope_id: str = "personal"):
        return await asyncio.to_thread(
            self.skill_registry, actor, base, scope_id=scope_id
        )

    def skill_registry(self, actor: str, base, *, scope_id: str = "personal"):
        if not actor or actor == "anonymous":
            return base
        cached = self._skills.get((actor, scope_id))
        if (
            cached is not None
            and cached.base is base
            and cached.version == (self.store.capability_generation(actor),)
        ):
            return cached.value
        with self._skill_build_lock:
            for _ in range(3):
                registry = self._build_skill_registry(actor, base, scope_id=scope_id)
                if registry is not None:
                    return registry
        raise PluginPlatformError("plugin_catalog_changing")

    def _build_skill_registry(self, actor, base, *, scope_id):
        from vestry.runtime.skills.registry import PluginSkillSource

        key = (actor, scope_id)
        generation = self.store.capability_generation(actor)
        cached = self._skills.get(key)
        if (
            cached is not None
            and cached.base is base
            and cached.version == (generation,)
        ):
            return cached.value
        generation, installations, _ = self.store.actor_snapshot(actor)
        sources = []
        for installation in installations:
            if (
                not installation.enabled
                or installation.status != "installed"
                or installation.scope_id not in {"personal", scope_id}
            ):
                continue
            try:
                revision = self.store.get_revision(installation.revision_id)
                root = self.store.package_path(installation.revision_id)
                for skill in revision.manifest.skills:
                    parent = Path(skill.path).parent
                    prefix = "" if str(parent) == "." else parent.as_posix() + "/"

                    def available(
                        _id=installation.id,
                        _revision=installation.revision_id,
                        _generation=installation.generation,
                    ):
                        try:
                            current = self.store.get_installation(actor, _id)
                            return (
                                current.enabled
                                and current.status == "installed"
                                and current.revision_id == _revision
                                and current.generation == _generation
                            )
                        except PluginPlatformError:
                            return False

                    sources.append(
                        PluginSkillSource(
                            owner_id=actor,
                            installation_id=installation.id,
                            package_id=installation.package_id,
                            package_name=revision.manifest.name,
                            component_name=skill.name,
                            revision=installation.revision_id,
                            skill_name=skill.id,
                            root=(root / skill.path).parent,
                            file_digests={
                                path.removeprefix(prefix): digest
                                for path, digest in revision.file_digests.items()
                                if path.startswith(prefix)
                            },
                            is_available=available,
                        )
                    )
            except PluginPlatformError:
                continue
        result = (
            base.with_plugin_skills(actor=actor, sources=sources) if sources else base
        )
        size = 1024 + 4 * sum(
            len(source.canonical_id.encode())
            + len(source.package_name.encode())
            + sum(
                len(path.encode()) + len(digest)
                for path, digest in source.file_digests.items()
            )
            for source in sources
        )
        size += 4 * sum(
            len(json.dumps(asdict(manifest), ensure_ascii=False).encode())
            for manifest in result.manifests_in_listing_order()
            if manifest.id.startswith("plugin:")
        )
        if self.store.capability_generation(actor) != generation:
            return None
        self._skills.put(key, _View(base, (generation,), result), size)
        return result

    async def disconnect(
        self, actor: str, connection_id: str, *, expected_revision: int
    ) -> None:
        await asyncio.to_thread(
            self.store.disconnect,
            actor,
            connection_id,
            expected_revision=expected_revision,
        )
        await self.manager.invalidate_connection(actor, connection_id)

    async def close(self) -> None:
        tasks = tuple(self._builds.values())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._startup is not None:
            await asyncio.gather(self._startup, return_exceptions=True)
        await self.manager.close()


@lru_cache(maxsize=1)
def get_plugin_platform() -> PluginPlatform:
    from vestry.config import get_settings

    home = Path(os.environ.get("VESTRY_DATA_HOME") or Path.home() / ".vestry")
    key = get_settings().credential_encryption_key or ""
    desktop = bool(
        os.environ.get("VESTRY_DESKTOP_BUILD_ID")
        or os.environ.get("VESTRY_DESKTOP_DEV")
    )
    return PluginPlatform(
        PluginStore(home / "plugins/platform", encryption_key=key),
        local_execution_allowed=desktop,
        allowed_http_hosts=tuple(
            filter(
                None,
                (
                    host.strip()
                    for host in os.environ.get("VESTRY_PLUGIN_HTTP_HOSTS", "").split(
                        ","
                    )
                ),
            )
        ),
        allowed_env_refs=tuple(
            filter(
                None,
                (
                    name.strip()
                    for name in os.environ.get("VESTRY_PLUGIN_ENV_ALLOWLIST", "").split(
                        ","
                    )
                ),
            )
        ),
    )


async def close_plugin_platform() -> None:
    if get_plugin_platform.cache_info().currsize:
        await get_plugin_platform().close()
        get_plugin_platform.cache_clear()
