"""Bounded, actor-owned MCP transports, separate from cached tool catalogs.

Each live protocol session has one owner task. That task both enters and exits
the SDK's AnyIO transport contexts; callers only lease its ClientSession. This
also prevents one chat from borrowing another chat's stateful MCP session.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Literal

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import (
    CallToolResult,
    ServerNotification,
    Tool,
    ToolListChangedNotification,
)

from .models import PluginPlatformError
from .wire import BoundedHttpTransport, IngressLimits, bounded_stdio


@dataclass(frozen=True, slots=True)
class ConnectionIdentity:
    actor_id: str
    connection_id: str
    auth_revision: int
    config_revision: int
    session_scope: str

    def __post_init__(self):
        if not self.actor_id or not self.connection_id or not self.session_scope:
            raise ValueError(
                "MCP connection identity requires actor, connection and session"
            )


@dataclass(frozen=True, slots=True)
class TransportConfig:
    transport: Literal["stdio", "http"]
    command: str | None = None
    args: tuple[str, ...] = ()
    url: str | None = None
    env: Mapping[str, str] = field(default_factory=dict, repr=False, compare=False)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False, compare=False)
    cwd: str | None = None
    startup_timeout_seconds: float = 10
    discovery_timeout_seconds: float = 20
    call_timeout_seconds: float = 60

    def __post_init__(self):
        if self.transport not in {"stdio", "http"}:
            raise ValueError("unknown MCP transport")
        if self.transport == "stdio" and not self.command:
            raise ValueError("stdio transport requires command")
        if self.transport == "http" and not self.url:
            raise ValueError("HTTP transport requires URL")
        if (
            min(
                self.startup_timeout_seconds,
                self.discovery_timeout_seconds,
                self.call_timeout_seconds,
            )
            <= 0
        ):
            raise ValueError("MCP deadlines must be positive")
        # Take copies so mutation of a caller's credentials cannot silently change
        # a live lease. These values are never returned in catalog metadata.
        object.__setattr__(self, "env", dict(self.env))
        object.__setattr__(self, "headers", dict(self.headers))

    def fingerprint(self) -> str:
        return hashlib.sha256(
            json.dumps(
                {
                    "transport": self.transport,
                    "command": self.command,
                    "args": self.args,
                    "url": self.url,
                    "env": dict(self.env),
                    "headers": dict(self.headers),
                    "cwd": self.cwd,
                    "startup": float(self.startup_timeout_seconds),
                    "discovery": float(self.discovery_timeout_seconds),
                    "call": float(self.call_timeout_seconds),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()


@dataclass(frozen=True, slots=True)
class ServerMetadata:
    protocol_version: str = ""
    server_name: str = ""
    instructions: str = ""
    capabilities_json: str = "{}"

    @property
    def supports_tasks(self) -> bool:
        tasks = json.loads(self.capabilities_json).get("tasks") or {}
        requests = tasks.get("requests") or {}
        return (requests.get("tools") or {}).get("call") is not None

    def to_payload(self) -> dict[str, Any]:
        return {
            "protocol_version": self.protocol_version,
            "server_name": self.server_name,
            "instructions": self.instructions,
            "capabilities": json.loads(self.capabilities_json),
        }


@dataclass(frozen=True, slots=True)
class ToolCatalog:
    tools: tuple[Tool, ...]
    revision: str
    metadata: ServerMetadata = field(default_factory=ServerMetadata)

    def to_payload(self) -> dict[str, Any]:
        return {
            "revision": self.revision,
            "tools": [
                tool.model_dump(mode="json", by_alias=True, exclude_none=True)
                for tool in self.tools
            ],
            "metadata": self.metadata.to_payload(),
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> ToolCatalog:
        return cls(
            tuple(Tool.model_validate(tool) for tool in payload["tools"]),
            payload["revision"],
            ServerMetadata(
                protocol_version=payload["metadata"]["protocol_version"],
                server_name=payload["metadata"]["server_name"],
                instructions=payload["metadata"]["instructions"],
                capabilities_json=json.dumps(
                    payload["metadata"]["capabilities"],
                    sort_keys=True,
                    separators=(",", ":"),
                ),
            ),
        )


@dataclass(slots=True)
class _Entry:
    identity: ConnectionIdentity
    config: TransportConfig
    fingerprint: str
    ready: asyncio.Future
    stop: asyncio.Event
    semaphore: asyncio.Semaphore
    task: asyncio.Task | None = None
    users: int = 0
    last_used: float = field(default_factory=time.monotonic)
    change_epoch: int = 0
    published_epoch: int = -1
    catalog_revision: str | None = None
    metadata: ServerMetadata = field(default_factory=ServerMetadata)
    error: PluginPlatformError | None = None


@asynccontextmanager
async def sdk_session(
    config: TransportConfig,
    changed: Callable[[], None],
    *,
    limits: IngressLimits,
    on_error: Callable[[PluginPlatformError], None],
) -> AsyncIterator[ClientSession]:
    async def message_handler(message):
        if isinstance(message, PluginPlatformError):
            raise message
        if isinstance(message, ServerNotification) and isinstance(
            message.root, ToolListChangedNotification
        ):
            changed()

    async with AsyncExitStack() as stack:
        if config.transport == "stdio":
            streams = await stack.enter_async_context(
                bounded_stdio(config, limits, on_error)
            )
        else:
            client = await stack.enter_async_context(
                httpx.AsyncClient(
                    headers={
                        **config.headers,
                        "Accept-Encoding": "gzip, deflate, identity",
                    },
                    timeout=httpx.Timeout(
                        config.startup_timeout_seconds, read=config.call_timeout_seconds
                    ),
                    follow_redirects=False,
                    transport=BoundedHttpTransport(limits, on_error),
                )
            )
            streams = await stack.enter_async_context(
                streamable_http_client(
                    config.url or "", http_client=client, terminate_on_close=True
                )
            )
        session = await stack.enter_async_context(
            ClientSession(
                streams[0],
                streams[1],
                read_timeout_seconds=timedelta(seconds=config.call_timeout_seconds),
                message_handler=message_handler,
            )
        )
        yield session


class McpConnectionManager:
    """A bounded set of private protocol sessions and an independent LRU catalog.

    Backoff applies to failed initialization only. Tool writes are never retried.
    A full busy pool returns an explicit overload error instead of spawning an
    unbounded process queue. Call concurrency is shared across a connection's
    private chat sessions, so opening another chat cannot bypass account limits.
    """

    def __init__(
        self,
        *,
        max_connections: int = 16,
        max_catalogs: int = 1024,
        idle_ttl_seconds: float = 300,
        catalog_ttl_seconds: float = 1800,
        per_connection_concurrency: int = 4,
        max_tools: int = 4096,
        max_connections_per_actor: int | None = None,
        max_pending_per_connection: int = 32,
        max_catalog_bytes: int = 16 * 1024 * 1024,
        max_result_bytes: int = 8 * 1024 * 1024,
        max_cached_catalog_bytes: int = 64 * 1024 * 1024,
        max_catalog_fingerprints: int = 16384,
        session_factory=sdk_session,
    ):
        if (
            min(
                max_connections,
                max_catalogs,
                per_connection_concurrency,
                max_tools,
                max_catalog_fingerprints,
            )
            < 1
        ):
            raise ValueError("MCP resource budgets must be positive")
        self._max_connections = max_connections
        self._max_catalogs = max_catalogs
        self._max_catalog_fingerprints = max_catalog_fingerprints
        self._idle_ttl = idle_ttl_seconds
        self._catalog_ttl = catalog_ttl_seconds
        self._concurrency = per_connection_concurrency
        self._per_actor_limit = (
            max_connections
            if max_connections_per_actor is None
            else max_connections_per_actor
        )
        self._pending_limit = max_pending_per_connection
        if min(self._per_actor_limit, self._pending_limit) < 1:
            raise ValueError("MCP actor and queue budgets must be positive")
        self._max_tools = max_tools
        self._max_catalog_bytes = max_catalog_bytes
        if min(max_catalog_bytes, max_result_bytes, max_cached_catalog_bytes) < 1:
            raise ValueError("MCP byte budgets must be positive")
        self._max_cached_catalog_bytes = max_cached_catalog_bytes
        self._limits = IngressLimits(min(max_catalog_bytes, max_result_bytes))
        self._factory = session_factory
        self._entries: dict[ConnectionIdentity, _Entry] = {}
        self._catalogs: OrderedDict[tuple, tuple[ToolCatalog, float]] = OrderedDict()
        self._catalog_keys: dict[tuple, tuple] = {}
        self._catalog_sizes: dict[tuple, int] = {}
        self._catalog_bytes = 0
        # Small content digests survive eviction of the much larger catalogs.
        # At ledger pressure, forget an actor atomically and advance the absent
        # actor watermark so cached empty views cannot match an old revision.
        self._catalog_fingerprints: OrderedDict[tuple, str] = OrderedDict()
        self._actor_revisions: OrderedDict[str, int] = OrderedDict()
        self._revision_floor = 0
        self._publication_sequence = 0
        self._catalog_tasks: dict[ConnectionIdentity, asyncio.Task] = {}
        self._backoff: dict[tuple, tuple[int, float]] = {}
        self._lock = asyncio.Lock()
        self._slots = asyncio.Semaphore(max_connections)
        self._closed = False
        self._reaper: asyncio.Task | None = None
        self._owners: set[asyncio.Task] = set()
        self._gates: dict[tuple, asyncio.Semaphore] = {}
        self._pending: dict[tuple, int] = {}

    @property
    def live_connections(self) -> int:
        return len(self._entries)

    @staticmethod
    def _quota_key(identity: ConnectionIdentity) -> tuple:
        return (
            identity.actor_id,
            identity.connection_id,
            identity.auth_revision,
            identity.config_revision,
        )

    def _catalog_key(
        self, identity: ConnectionIdentity, config: TransportConfig
    ) -> tuple:
        return (*self._quota_key(identity), config.fingerprint())

    def _prune_gate(self, identity: ConnectionIdentity) -> None:
        key = self._quota_key(identity)
        if not self._pending.get(key) and not any(
            self._quota_key(other) == key for other in self._entries
        ):
            self._gates.pop(key, None)
            self._pending.pop(key, None)

    def actor_catalog_revision(self, actor_id: str) -> int:
        return self._actor_revisions.get(actor_id, self._revision_floor)

    def _published(self, actor_id: str) -> None:
        self._publication_sequence += 1
        self._actor_revisions[actor_id] = self._publication_sequence
        self._actor_revisions.move_to_end(actor_id)
        while len(self._actor_revisions) > self._max_catalog_fingerprints:
            self._forget_catalog_actor(next(iter(self._actor_revisions)))

    def _forget_catalog_actor(self, actor_id: str) -> None:
        for key in tuple(self._catalog_fingerprints):
            if key[0] == actor_id:
                self._catalog_fingerprints.pop(key)
        self._actor_revisions.pop(actor_id, None)
        self._publication_sequence += 1
        self._revision_floor = self._publication_sequence

    def _record_catalog(self, key: tuple, revision: str) -> None:
        if self._catalog_fingerprints.get(key) != revision:
            self._published(key[0])
        self._catalog_fingerprints[key] = revision
        self._catalog_fingerprints.move_to_end(key)
        while len(self._catalog_fingerprints) > self._max_catalog_fingerprints:
            self._forget_catalog_actor(next(iter(self._catalog_fingerprints))[0])

    def _evict_catalog(self, key: tuple) -> None:
        self._catalogs.pop(key)
        self._catalog_bytes -= self._catalog_sizes.pop(key)
        index = (key[0], key[1], key[3])
        if self._catalog_keys.get(index) == key:
            self._catalog_keys.pop(index)

    def known_catalog_revision(
        self, identity: ConnectionIdentity, config: TransportConfig
    ) -> str | None:
        """Return retained content history independently of payload residency."""
        return self._catalog_fingerprints.get(self._catalog_key(identity, config))

    def seed_catalog(
        self,
        identity: ConnectionIdentity,
        config: TransportConfig,
        catalog: ToolCatalog,
    ) -> ToolCatalog | None:
        """Restore persisted metadata only if it agrees with known live content."""
        known_revision = self.known_catalog_revision(identity, config)
        if known_revision is not None and known_revision != catalog.revision:
            return None
        return self.cache_catalog(identity, config, catalog)

    def cache_catalog(
        self,
        identity: ConnectionIdentity,
        config: TransportConfig,
        catalog: ToolCatalog,
    ) -> ToolCatalog:
        """Publish immutable metadata; private session confirmations are separate."""
        key = self._catalog_key(identity, config)
        previous = self._catalogs.get(key)
        if previous is not None and previous[0].revision == catalog.revision:
            self._catalogs[key] = (previous[0], time.monotonic())
            self._catalogs.move_to_end(key)
            self._record_catalog(key, catalog.revision)
            return previous[0]
        size = len(json.dumps(catalog.to_payload(), separators=(",", ":")).encode())
        if size > self._max_catalog_bytes or size > self._max_cached_catalog_bytes:
            raise PluginPlatformError("plugin_catalog_limit")
        index = (identity.actor_id, identity.connection_id, identity.config_revision)
        old_key = self._catalog_keys.get(index)
        if old_key is not None:
            self._evict_catalog(old_key)
        self._catalogs[key] = (catalog, time.monotonic())
        self._catalog_keys[index] = key
        self._catalog_sizes[key] = size
        self._catalog_bytes += size
        self._record_catalog(key, catalog.revision)
        while (
            len(self._catalogs) > self._max_catalogs
            or self._catalog_bytes > self._max_cached_catalog_bytes
        ):
            self._evict_catalog(next(iter(self._catalogs)))
        return catalog

    def cached_catalog(self, identity: ConnectionIdentity) -> ToolCatalog | None:
        entry = self._entries.get(identity)
        if entry is not None and entry.published_epoch != entry.change_epoch:
            return None
        key = self._catalog_keys.get(
            (identity.actor_id, identity.connection_id, identity.config_revision)
        )
        if key is None or key[:4] != self._quota_key(identity):
            return None
        value = self._catalogs.get(key)
        if value is None or time.monotonic() - value[1] >= self._catalog_ttl:
            return None
        self._catalogs.move_to_end(key)
        return value[0]

    def _changed(self, identity: ConnectionIdentity) -> None:
        entry = self._entries.get(identity)
        if entry is None or self._closed:
            return
        entry.change_epoch += 1
        task = self._catalog_tasks.get(identity)
        if task is None or task.done():
            task = asyncio.create_task(self._discover(identity, entry.config))
            self._catalog_tasks[identity] = task
            task.add_done_callback(lambda value: self._discovery_done(identity, value))

    def _discovery_done(self, identity: ConnectionIdentity, task: asyncio.Task) -> None:
        if self._catalog_tasks.get(identity) is task:
            self._catalog_tasks.pop(identity, None)
        if not task.cancelled():
            task.exception()

    def latest_catalog(
        self, actor_id: str, connection_id: str, config_revision: int
    ) -> ToolCatalog | None:
        key = self._catalog_keys.get((actor_id, connection_id, config_revision))
        value = self._catalogs.get(key)
        if value is None or time.monotonic() - value[1] >= self._catalog_ttl:
            return None
        self._catalogs.move_to_end(key)
        return value[0]

    @staticmethod
    def _transport_failed(entry: _Entry, error: PluginPlatformError) -> None:
        entry.error = error
        entry.stop.set()

    @staticmethod
    async def _request(entry: _Entry, operation):
        """Wake requests when their owner closes, independently of SDK cleanup."""
        request = asyncio.create_task(operation)
        stopped = asyncio.create_task(entry.stop.wait())
        try:
            done, _ = await asyncio.wait(
                (request, stopped), return_when=asyncio.FIRST_COMPLETED
            )
            if request in done:
                return await request
            raise entry.error or PluginPlatformError("plugin_connection_closed")
        finally:
            request.cancel()
            stopped.cancel()
            await asyncio.gather(request, stopped, return_exceptions=True)

    async def _owner(self, entry: _Entry) -> None:
        try:
            async with self._slots, AsyncExitStack() as stack:
                async with asyncio.timeout(entry.config.startup_timeout_seconds):
                    session = await stack.enter_async_context(
                        self._factory(
                            entry.config,
                            lambda: self._changed(entry.identity),
                            limits=self._limits,
                            on_error=lambda error: self._transport_failed(entry, error),
                        )
                    )
                    initialized = await self._request(entry, session.initialize())
                    if initialized is not None:
                        capabilities = json.dumps(
                            initialized.capabilities.model_dump(
                                mode="json", by_alias=True, exclude_none=True
                            ),
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        if len(capabilities.encode()) > 8192:
                            raise PluginPlatformError("plugin_server_metadata_limit")
                        entry.metadata = ServerMetadata(
                            protocol_version=initialized.protocolVersion,
                            server_name=initialized.serverInfo.name[:256],
                            instructions=(initialized.instructions or "")
                            .encode("utf-8")[:4096]
                            .decode("utf-8", errors="ignore"),
                            capabilities_json=capabilities,
                        )
                self._backoff.pop(self._quota_key(entry.identity), None)
                if not entry.ready.done():
                    entry.ready.set_result(session)
                await entry.stop.wait()
        except asyncio.CancelledError:
            if not entry.ready.done():
                entry.ready.set_exception(
                    PluginPlatformError("plugin_connection_closed")
                )
            raise
        except Exception as exc:
            if not entry.ready.done():
                failure_key = self._quota_key(entry.identity)
                attempts = self._backoff.get(failure_key, (0, 0))[0] + 1
                self._backoff[failure_key] = (
                    attempts,
                    time.monotonic() + min(60, 2 ** min(attempts, 6)),
                )
                while len(self._backoff) > self._max_catalogs:
                    self._backoff.pop(next(iter(self._backoff)))
                entry.ready.set_exception(
                    entry.error
                    or (
                        exc
                        if isinstance(exc, PluginPlatformError)
                        else PluginPlatformError("plugin_connection_failed")
                    )
                )
        finally:
            async with self._lock:
                if self._entries.get(entry.identity) is entry:
                    self._entries.pop(entry.identity, None)
                self._prune_gate(entry.identity)

    async def _reap(self) -> None:
        try:
            while not self._closed:
                await asyncio.sleep(max(0.05, min(30, self._idle_ttl / 2)))
                async with self._lock:
                    now = time.monotonic()
                    for identity, entry in tuple(self._entries.items()):
                        if entry.users == 0 and now - entry.last_used >= self._idle_ttl:
                            self._entries.pop(identity)
                            entry.stop.set()
                            if not entry.ready.done() and entry.task:
                                entry.task.cancel()
        except asyncio.CancelledError:
            pass

    @asynccontextmanager
    async def _lease(self, identity: ConnectionIdentity, config: TransportConfig):
        async with self._lock:
            if self._closed:
                raise PluginPlatformError("plugin_runtime_closed")
            if self._reaper is None:
                self._reaper = asyncio.create_task(self._reap())
            quota_key = self._quota_key(identity)
            if self._pending.get(quota_key, 0) >= self._pending_limit:
                raise PluginPlatformError("plugin_connection_queue_full")
            entry = self._entries.get(identity)
            fingerprint = config.fingerprint()
            if entry is not None and entry.fingerprint != fingerprint:
                raise PluginPlatformError("plugin_connection_revision_required")
            if entry is None:
                retry = self._backoff.get(quota_key)
                if retry is not None and retry[1] > time.monotonic():
                    raise PluginPlatformError("plugin_connection_backoff")
                actor_entries = [
                    value
                    for value in self._entries.values()
                    if value.identity.actor_id == identity.actor_id
                ]
                actor_full = len(actor_entries) >= self._per_actor_limit
                if len(self._entries) >= self._max_connections or actor_full:
                    candidates = (
                        actor_entries if actor_full else list(self._entries.values())
                    )
                    idle = [
                        value
                        for value in candidates
                        if value.users == 0 and value.ready.done()
                    ]
                    if not idle:
                        raise PluginPlatformError("plugin_connection_capacity")
                    oldest = min(idle, key=lambda value: value.last_used)
                    self._entries.pop(oldest.identity)
                    oldest.stop.set()
                ready = asyncio.get_running_loop().create_future()
                # Consume failures if all callers cancel before startup completes.
                ready.add_done_callback(
                    lambda value: value.exception() if not value.cancelled() else None
                )
                entry = _Entry(
                    identity,
                    config,
                    fingerprint,
                    ready,
                    asyncio.Event(),
                    self._gates.setdefault(
                        quota_key, asyncio.Semaphore(self._concurrency)
                    ),
                )
                self._entries[identity] = entry
                entry.task = asyncio.create_task(self._owner(entry))
                self._owners.add(entry.task)
                entry.task.add_done_callback(self._owners.discard)
            entry.users += 1
            self._pending[quota_key] = self._pending.get(quota_key, 0) + 1
        try:
            async with asyncio.timeout(config.startup_timeout_seconds + 10):
                session = await asyncio.shield(entry.ready)
            async with entry.semaphore:
                if entry.stop.is_set() or entry.task is None or entry.task.done():
                    raise PluginPlatformError("plugin_connection_closed")
                try:
                    yield session
                except Exception:
                    if entry.error is not None:
                        raise entry.error from None
                    raise
        finally:
            async with self._lock:
                entry.users -= 1
                entry.last_used = time.monotonic()
                self._pending[quota_key] = self._pending.get(quota_key, 1) - 1
                self._prune_gate(identity)

    async def discover(
        self,
        identity: ConnectionIdentity,
        config: TransportConfig,
        *,
        refresh: bool = False,
    ) -> ToolCatalog:
        cached = self.cached_catalog(identity)
        entry = self._entries.get(identity)
        if (
            cached is not None
            and not refresh
            and entry is not None
            and entry.fingerprint == config.fingerprint()
            and entry.catalog_revision == cached.revision
        ):
            return cached
        task = self._catalog_tasks.get(identity)
        if task is None or task.done():
            task = asyncio.create_task(self._discover(identity, config))
            self._catalog_tasks[identity] = task
            task.add_done_callback(lambda value: self._discovery_done(identity, value))
        try:
            return await asyncio.shield(task)
        finally:
            if task.done() and self._catalog_tasks.get(identity) is task:
                self._catalog_tasks.pop(identity, None)

    async def _discover(
        self, identity: ConnectionIdentity, config: TransportConfig
    ) -> ToolCatalog:
        try:
            async with asyncio.timeout(config.discovery_timeout_seconds):
                while True:
                    tools: list[Tool] = []
                    names: set[str] = set()
                    cursors: set[str] = set()
                    cursor = None
                    total_bytes = 0
                    async with self._lease(identity, config) as session:
                        entry = self._entries[identity]
                        epoch = entry.change_epoch
                        catalog_key = self._catalog_key(identity, config)
                        observed_revision = self._catalog_fingerprints.get(catalog_key)
                        while True:
                            result = await self._request(
                                entry, session.list_tools(cursor=cursor)
                            )
                            for tool in result.tools:
                                if tool.name in names:
                                    raise PluginPlatformError(
                                        "plugin_duplicate_remote_tool"
                                    )
                                names.add(tool.name)
                                total_bytes += len(tool.model_dump_json().encode())
                                if (
                                    len(tools) >= self._max_tools
                                    or total_bytes > self._max_catalog_bytes
                                ):
                                    raise PluginPlatformError("plugin_catalog_limit")
                                tools.append(tool)
                            cursor = result.nextCursor
                            if not cursor:
                                break
                            if cursor in cursors or len(cursors) >= 128:
                                raise PluginPlatformError(
                                    "plugin_catalog_pagination_invalid"
                                )
                            cursors.add(cursor)
                        # Any notification during pagination invalidates this
                        # complete read. Publish only a generation we observed.
                        if epoch != entry.change_epoch:
                            continue
                        ordered = tuple(sorted(tools, key=lambda tool: tool.name))
                        metadata = entry.metadata
                        encoded = json.dumps(
                            {
                                "tools": [
                                    tool.model_dump(
                                        mode="json", by_alias=True, exclude_none=True
                                    )
                                    for tool in ordered
                                ],
                                "metadata": metadata.to_payload(),
                            },
                            sort_keys=True,
                            separators=(",", ":"),
                        ).encode()
                        revision = hashlib.sha256(encoded).hexdigest()
                        current_revision = self._catalog_fingerprints.get(catalog_key)
                        if (
                            observed_revision != current_revision
                            and revision != current_revision
                        ):
                            continue
                        catalog = self.cache_catalog(
                            identity, config, ToolCatalog(ordered, revision, metadata)
                        )
                        entry.catalog_revision = catalog.revision
                        entry.published_epoch = epoch
                        return catalog
        except PluginPlatformError:
            raise
        except TimeoutError:
            raise PluginPlatformError("plugin_discovery_timeout") from None
        except Exception:
            raise PluginPlatformError("plugin_discovery_failed") from None

    async def call_tool(
        self,
        identity: ConnectionIdentity,
        config: TransportConfig,
        name: str,
        arguments: dict[str, Any],
        *,
        expected_revision: str,
        before_call: Callable[[], None] | None = None,
    ) -> CallToolResult:
        if before_call is not None:
            before_call()
        # Metadata may outlive a process. A fresh protocol session must confirm
        # its live toolset before executing against an old cached contract.
        entry = self._entries.get(identity)
        needs_live_catalog = entry is None or entry.task is None or entry.task.done()
        catalog = await self.discover(identity, config, refresh=needs_live_catalog)
        if catalog.revision != expected_revision or name not in {
            tool.name for tool in catalog.tools
        }:
            raise PluginPlatformError("plugin_toolset_changed")
        dispatched = False
        try:
            async with asyncio.timeout(config.call_timeout_seconds):
                async with self._lease(identity, config) as session:
                    current = self._entries[identity]

                    async def dispatch():
                        nonlocal dispatched
                        if current.stop.is_set():
                            raise current.error or PluginPlatformError(
                                "plugin_connection_closed"
                            )
                        if (
                            current.published_epoch != current.change_epoch
                            or current.catalog_revision != expected_revision
                        ):
                            raise PluginPlatformError("plugin_toolset_changed")
                        # All startup, queue and owner-monitor waits precede this
                        # authorization and catalog check at physical dispatch.
                        if before_call is not None:
                            before_call()
                        dispatched = True
                        return await session.call_tool(name, arguments)

                    result = await self._request(current, dispatch())
                    # Preserve the MCP discriminated content blocks. Never flatten
                    # images/resources to text or silently discard structured data.
                    return result
        except PluginPlatformError:
            if dispatched:
                raise PluginPlatformError("plugin_call_outcome_unknown") from None
            raise
        except TimeoutError:
            raise PluginPlatformError(
                "plugin_call_outcome_unknown"
                if dispatched
                else "plugin_dispatch_timeout"
            ) from None
        except asyncio.CancelledError:
            raise
        except Exception:
            raise PluginPlatformError(
                "plugin_call_outcome_unknown"
                if dispatched
                else "plugin_dispatch_failed"
            ) from None

    async def invalidate_connection(self, actor_id: str, connection_id: str) -> None:
        tasks = []
        async with self._lock:
            identities = set(self._entries) | set(self._catalog_tasks)
            for key in tuple(self._catalogs):
                if key[:2] == (actor_id, connection_id):
                    self._evict_catalog(key)
            fingerprints = [
                key
                for key in self._catalog_fingerprints
                if key[:2] == (actor_id, connection_id)
            ]
            for key in fingerprints:
                self._catalog_fingerprints.pop(key)
            if fingerprints:
                self._published(actor_id)
            for key in tuple(self._backoff):
                if key[:2] == (actor_id, connection_id):
                    self._backoff.pop(key)
            for identity in identities:
                if (
                    identity.actor_id != actor_id
                    or identity.connection_id != connection_id
                ):
                    continue
                discovery = self._catalog_tasks.pop(identity, None)
                if discovery:
                    discovery.cancel()
                    tasks.append(discovery)
                entry = self._entries.pop(identity, None)
                if entry and entry.task:
                    entry.stop.set()
                    entry.task.cancel()
                    tasks.append(entry.task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def close(self) -> None:
        async with self._lock:
            if self._closed:
                return
            self._closed = True
            tasks = list(self._owners)
            tasks += list(self._catalog_tasks.values())
            for entry in self._entries.values():
                entry.stop.set()
            if self._reaper:
                self._reaper.cancel()
                tasks.append(self._reaper)
            self._entries.clear()
            self._catalogs.clear()
            self._catalog_keys.clear()
            self._catalog_sizes.clear()
            self._catalog_bytes = 0
            self._actor_revisions.clear()
            self._catalog_fingerprints.clear()
            self._catalog_tasks.clear()
            self._backoff.clear()
        if tasks:
            try:
                async with asyncio.timeout(10):
                    await asyncio.gather(*tasks, return_exceptions=True)
            except TimeoutError:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
