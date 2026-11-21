"""Cross-process application projection invalidation."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import (
    AbstractAsyncContextManager,
    AsyncExitStack,
    asynccontextmanager,
    suppress,
)
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from asyncpg import Connection
from pydantic import BaseModel, ConfigDict, Field, field_validator

from vestry.logging import get_logger

_CHANNEL = "vestry_app_updates"
_LEDGER_CHANNEL = "vestry_ledger_updates"
_SUBSCRIBER_QUEUE_SIZE = 128

logger = get_logger(__name__)


class _ListenerDisconnected:
    pass


_DISCONNECTED = _ListenerDisconnected()


class AppUpdateTransportError(RuntimeError):
    """PostgreSQL could not transport an application update."""


class AutomationProjectionChanged(BaseModel):
    """Typed hint that one Automation's canonical projection changed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    event: Literal["automation_projection_changed"] = "automation_projection_changed"
    automation_id: UUID
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def updated_at_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Automation update timestamp must be timezone-aware")
        return value


class NotificationProjectionChanged(BaseModel):
    """Invalidation only: the actor-owned inbox remains the durable authority."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    event: Literal["notification_projection_changed"] = (
        "notification_projection_changed"
    )


class LedgerProjectionChanged(BaseModel):
    """Commit hint only; ledger REST projections remain authoritative."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    event: Literal["ledger_projection_changed"] = "ledger_projection_changed"
    ledger_id: UUID
    recurring_changed: bool


AppProjectionChanged = (
    AutomationProjectionChanged
    | NotificationProjectionChanged
    | LedgerProjectionChanged
)


class AppUpdatesSubscribe(BaseModel):
    """Authenticated browser subscription request."""

    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    type: Literal["app_updates_subscribe"] = "app_updates_subscribe"
    access_token: str | None = None
    online: bool = False


class BackgroundWorkActivity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    type: Literal["background_work_activity"] = "background_work_activity"
    online: bool


class AppUpdatesReady(BaseModel):
    """Reconnect boundary requiring a canonical REST cache refresh."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal[1] = 1
    event: Literal["app_updates_ready"] = "app_updates_ready"


class AppUpdatesHeartbeat(BaseModel):
    """Typed keepalive used to detect disconnected browser subscribers."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    schema_version: Literal[1] = 1
    event: Literal["app_updates_heartbeat"] = "app_updates_heartbeat"


class _AppUpdateEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str = Field(min_length=1)
    update: AppProjectionChanged


class AppUpdateBus:
    """One shared PostgreSQL listener fan-out for all browser subscribers."""

    def __init__(
        self,
        *,
        connection_factory: Callable[[], AbstractAsyncContextManager[Connection]],
        ledger_connection_factory: Callable[[], AbstractAsyncContextManager[Connection]]
        | None = None,
    ) -> None:
        self._listener_sources = [(connection_factory, (_CHANNEL,))]
        if ledger_connection_factory is connection_factory:
            self._listener_sources = [(connection_factory, (_CHANNEL, _LEDGER_CHANNEL))]
        elif ledger_connection_factory is not None:
            self._listener_sources.append(
                (ledger_connection_factory, (_LEDGER_CHANNEL,))
            )
        self._keep_listening = False
        self._wake_maintenance: Callable[[str | None], None] | None = None
        self._wake_relay: Callable[[], None] | None = None
        self._subscribers: dict[
            str,
            set[asyncio.Queue[AppProjectionChanged | _ListenerDisconnected]],
        ] = {}
        self._listener_lock = asyncio.Lock()
        self._listener_scope: AsyncExitStack | None = None
        self._listener_connections: list[Connection] = []
        self._online_subscriptions: set[asyncio.Queue] = set()
        self._presence_listener: Callable[[str, bool], Awaitable[None]] | None = None
        self._presence_lock = asyncio.Lock()

    def set_maintenance_listener(self, wake: Callable[[str | None], None]) -> None:
        self._wake_maintenance = wake

    def set_event_relay_listener(self, wake: Callable[[], None]) -> None:
        self._wake_relay = wake

    async def start(self) -> None:
        """Listen for ledger commits even when cloud clients are disconnected."""
        self._keep_listening = True
        await self._ensure_listener()

    def _wake(self, user_id: str | None = None) -> None:
        if self._wake_maintenance is not None:
            self._wake_maintenance(user_id)

    def authenticated_user_ids(self) -> tuple[str, ...]:
        """Owners of authenticated App connections, including offline clients."""
        return tuple(self._subscribers)

    def online_user_ids(self) -> tuple[str, ...]:
        """Reuse authenticated App connections as the background-work boundary."""
        from vestry.desktop.lifecycle import admission

        if admission.draining:
            return ()
        return tuple(
            owner
            for owner, queues in self._subscribers.items()
            if queues & self._online_subscriptions
        )

    def set_presence_listener(
        self, listener: Callable[[str, bool], Awaitable[None]]
    ) -> None:
        self._presence_listener = listener

    async def set_online(
        self, subscription: asyncio.Queue, *, user_id: str, online: bool
    ) -> None:
        async with self._presence_lock:
            before = user_id in self.online_user_ids()
            if online:
                self._online_subscriptions.add(subscription)
            else:
                self._online_subscriptions.discard(subscription)
            after = user_id in self.online_user_ids()
            if before != after:
                self._wake(user_id)
            if before != after and self._presence_listener is not None:
                await self._presence_listener(user_id, after)

    async def disconnect_user(self, user_id: str) -> None:
        """Retire this owner's App presence before account data is reset."""
        async with self._presence_lock:
            for queue in self._subscribers.get(user_id, ()):
                self._online_subscriptions.discard(queue)
                self._disconnect(queue)
            if self._presence_listener is not None:
                await self._presence_listener(user_id, False)

    @staticmethod
    def _disconnect(
        queue: asyncio.Queue[AppProjectionChanged | _ListenerDisconnected],
    ) -> None:
        while True:
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        queue.put_nowait(_DISCONNECTED)

    def _on_notification(
        self,
        _connection: Connection,
        _process_id: int,
        _channel: str,
        payload: str,
    ) -> None:
        try:
            envelope = _AppUpdateEnvelope.model_validate_json(payload)
        except ValueError as exc:
            logger.warning(
                "app_projection_update_invalid",
                error=str(exc),
            )
            self._on_listener_terminated(_connection)
            return
        if (
            isinstance(envelope.update, LedgerProjectionChanged)
            and envelope.update.recurring_changed
        ):
            self._wake(envelope.user_id)
            if self._wake_relay is not None:
                self._wake_relay()
        for queue in tuple(self._subscribers.get(envelope.user_id, ())):
            try:
                queue.put_nowait(envelope.update)
            except asyncio.QueueFull:
                self._disconnect(queue)

    def _on_listener_terminated(self, _connection: Connection) -> None:
        self._wake()
        for queues in tuple(self._subscribers.values()):
            for queue in tuple(queues):
                self._disconnect(queue)

    async def _ensure_listener(self) -> None:
        async with self._listener_lock:
            if self._listener_connections and all(
                not connection.is_closed() for connection in self._listener_connections
            ):
                return
            await self._stop_listener_locked()
            scope = AsyncExitStack()
            connections = []
            try:
                for factory, channels in self._listener_sources:
                    connection = await scope.enter_async_context(factory())
                    for channel in channels:
                        await connection.add_listener(channel, self._on_notification)
                    connection.add_termination_listener(self._on_listener_terminated)
                    connections.append(connection)
            except asyncio.CancelledError:
                with suppress(Exception):
                    await scope.aclose()
                raise
            except Exception as exc:
                with suppress(Exception):
                    await scope.aclose()
                raise AppUpdateTransportError(
                    f"PostgreSQL listen failed: {type(exc).__name__}"
                ) from exc
            self._listener_scope = scope
            self._listener_connections = connections
            self._wake()

    async def _stop_listener_locked(self) -> None:
        connections = self._listener_connections
        scope = self._listener_scope
        self._listener_connections = []
        self._listener_scope = None
        for connection in connections:
            if not connection.is_closed():
                for channel in (_CHANNEL, _LEDGER_CHANNEL):
                    with suppress(Exception):
                        await connection.remove_listener(channel, self._on_notification)
                connection.remove_termination_listener(self._on_listener_terminated)
        if scope is not None:
            with suppress(Exception):
                await scope.aclose()

    async def verify_transport(self, *, timeout: float = 2.0) -> None:
        """Prove the configured endpoint preserves PostgreSQL session state.

        Opening a connection is insufficient for LISTEN because transaction-mode
        poolers may accept the command without keeping the same server session for
        the following transaction.  A private LISTEN/NOTIFY round trip verifies
        the exact capability required by the application update transport.
        """
        for factory, _channels in self._listener_sources:
            await self._verify_source(factory, timeout=timeout)

    @staticmethod
    async def _verify_source(factory, *, timeout: float) -> None:
        channel = f"vestry_app_probe_{uuid4().hex}"
        token = uuid4().hex
        received = asyncio.Event()

        def on_probe(
            _connection: Connection,
            _process_id: int,
            _channel: str,
            payload: str,
        ) -> None:
            if payload == token:
                received.set()

        try:
            async with factory() as connection:
                await connection.add_listener(channel, on_probe)
                try:
                    await connection.execute("SELECT pg_notify($1, $2)", channel, token)
                    await asyncio.wait_for(received.wait(), timeout=timeout)
                finally:
                    with suppress(Exception):
                        await connection.remove_listener(channel, on_probe)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise AppUpdateTransportError(
                "PostgreSQL notification endpoint failed its LISTEN/NOTIFY "
                "session-capability probe"
            ) from exc

    @asynccontextmanager
    async def subscribe(
        self,
        *,
        user_id: str,
    ) -> AsyncIterator[asyncio.Queue[AppProjectionChanged | _ListenerDisconnected]]:
        queue: asyncio.Queue[AppProjectionChanged | _ListenerDisconnected] = (
            asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_SIZE)
        )
        subscribers = self._subscribers.setdefault(user_id, set())
        subscribers.add(queue)
        try:
            await self._ensure_listener()
            self._wake(user_id)
            yield queue
        finally:
            await self.set_online(queue, user_id=user_id, online=False)
            subscribers.discard(queue)
            if not subscribers:
                self._subscribers.pop(user_id, None)
            async with self._listener_lock:
                if not self._subscribers and not self._keep_listening:
                    await self._stop_listener_locked()

    async def receive(
        self,
        subscription: asyncio.Queue[AppProjectionChanged | _ListenerDisconnected],
        *,
        timeout: float,
    ) -> AppProjectionChanged | None:
        try:
            message = await asyncio.wait_for(subscription.get(), timeout=timeout)
        except TimeoutError:
            return None
        if message is _DISCONNECTED:
            raise AppUpdateTransportError(
                "PostgreSQL notification listener disconnected"
            )
        if not isinstance(
            message,
            (
                AutomationProjectionChanged,
                NotificationProjectionChanged,
                LedgerProjectionChanged,
            ),
        ):
            raise AppUpdateTransportError(
                "PostgreSQL notification listener returned an invalid update"
            )
        return message

    async def close(self) -> None:
        async with self._listener_lock:
            await self._stop_listener_locked()


__all__ = [
    "AppProjectionChanged",
    "AppUpdateBus",
    "AppUpdateTransportError",
    "AppUpdatesHeartbeat",
    "AppUpdatesReady",
    "AppUpdatesSubscribe",
    "AutomationProjectionChanged",
    "LedgerProjectionChanged",
    "NotificationProjectionChanged",
]
