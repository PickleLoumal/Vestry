"""Cross-process transport for durable CSV review resolution results."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Literal, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, field_validator
from redis.asyncio import Redis
from redis.asyncio.client import PubSub

from vestry.config import settings
from vestry.imports.contracts import (
    CsvReviewResolutionItem,
    CsvReviewResolutionUpdate,
)
from vestry.imports.review_actions import CSV_REVIEW_ACTION_CONTRACT_VERSION

_CHANNEL_PREFIX = "vestry:csv-review-resolution"
_REDIS_TRANSPORT_TIMEOUT_SECONDS = 1.0
CSV_REVIEW_RESOLUTION_TRANSPORT_CONTRACT_VERSION = "csv-review-transport-v1"
RESOLUTION_LEASE_SIGNAL_EVENT = "resolution_lease_signal"
_T = TypeVar("_T")


class CsvReviewResolutionTransportError(RuntimeError):
    """Redis could not deliver a durable CSV review result in time."""


class CsvReviewResolutionLeaseSignal(BaseModel):
    """Internal worker-to-WebSocket liveness signal; never sent to browsers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    event: Literal["resolution_lease_signal"] = RESOLUTION_LEASE_SIGNAL_EVENT
    contract_version: Literal["csv-review-transport-v1"] = (
        CSV_REVIEW_RESOLUTION_TRANSPORT_CONTRACT_VERSION
    )
    run_id: UUID
    session_id: UUID
    lease_expires_at: datetime
    published_at: datetime

    @field_validator("lease_expires_at", "published_at")
    @classmethod
    def _timestamp_must_be_timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("CSV review transport timestamps must be timezone-aware")
        return value


def _channel(run_id: UUID | str) -> str:
    return f"{_CHANNEL_PREFIX}:{run_id}"


def _item_payload(
    item: CsvReviewResolutionItem,
    *,
    provider: str | None,
    model: str | None,
) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "run_id": str(item.run_id),
        "row_id": str(item.row_id) if item.row_id is not None else None,
        "capability_id": item.capability_id,
        "scope": item.scope.model_dump(mode="json"),
        "action": (
            item.action.model_dump(mode="json") if item.action is not None else None
        ),
        "required_input": (
            item.required_input.model_dump(mode="json")
            if item.required_input is not None
            else None
        ),
        "basis": item.basis.model_dump(mode="json"),
        "contract_version": item.contract_version,
        "idempotency_key": item.idempotency_key,
        "atomic_group_id": item.atomic_group_id,
        "source": item.source,
        "provider": provider,
        "model": model,
        "confidence": item.confidence,
        "evidence": item.evidence,
        "status": item.status.value,
    }


def project_resolution_result(
    update: CsvReviewResolutionUpdate,
    *,
    published_at: datetime | None = None,
) -> dict[str, Any]:
    """Project the one wire contract used by WebSocket and mutation responses."""

    return {
        "event": "resolution_result",
        "contract_version": CSV_REVIEW_ACTION_CONTRACT_VERSION,
        "run_id": str(update.run_id),
        "session_id": str(update.session_id),
        "affected_row_ids": [str(row_id) for row_id in update.affected_row_ids],
        "row_statuses": dict(update.row_statuses),
        "items": [
            _item_payload(
                item,
                provider=update.provider,
                model=update.model,
            )
            for item in update.items
        ],
        "resolution_status_counts": dict(update.resolution_status_counts),
        "persisted_at": update.persisted_at.isoformat(),
        "published_at": published_at.isoformat() if published_at is not None else None,
    }


class CsvReviewResolutionEventBus:
    """Publish durable result projections and restore them after reconnect."""

    def __init__(
        self,
        *,
        redis_factory: Callable[..., Redis] = Redis.from_url,
        transport_timeout_seconds: float = _REDIS_TRANSPORT_TIMEOUT_SECONDS,
    ) -> None:
        if transport_timeout_seconds <= 0:
            raise ValueError("transport_timeout_seconds must be positive")
        self._redis_factory = redis_factory
        self._transport_timeout_seconds = transport_timeout_seconds
        self._client: Redis | None = None
        self._client_lock = asyncio.Lock()

    async def _transport(
        self,
        operation: str,
        awaitable: Awaitable[_T],
        *,
        timeout_seconds: float | None = None,
    ) -> _T:
        deadline = (
            self._transport_timeout_seconds
            if timeout_seconds is None
            else timeout_seconds
        )
        try:
            return await asyncio.wait_for(
                awaitable,
                timeout=deadline,
            )
        except TimeoutError as exc:
            raise CsvReviewResolutionTransportError(
                f"Redis {operation} timed out after {deadline:g}s"
            ) from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise CsvReviewResolutionTransportError(
                f"Redis {operation} failed: {type(exc).__name__}"
            ) from exc

    async def _redis(self) -> Redis:
        if self._client is not None:
            return self._client
        async with self._client_lock:
            if self._client is None:
                candidate = self._redis_factory(
                    settings.celery_broker_url,
                    decode_responses=True,
                    health_check_interval=30,
                    socket_connect_timeout=_REDIS_TRANSPORT_TIMEOUT_SECONDS,
                    socket_timeout=_REDIS_TRANSPORT_TIMEOUT_SECONDS,
                )
                try:
                    await self._transport("connect", candidate.ping())
                except Exception:
                    with suppress(CsvReviewResolutionTransportError):
                        await self._transport("close", candidate.aclose())
                    raise
                self._client = candidate
        return self._client

    async def _discard_client(self, client: Redis) -> None:
        async with self._client_lock:
            if self._client is client:
                self._client = None
        try:
            await self._transport("close", client.aclose())
        except CsvReviewResolutionTransportError:
            return

    async def _publish_payload(
        self,
        *,
        run_id: UUID,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Publish once; an ambiguous failure invalidates the whole Redis client."""

        client = await self._redis()
        try:
            await self._transport(
                "publish",
                client.publish(
                    _channel(run_id),
                    json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                ),
            )
        except Exception:
            # A timeout cannot tell whether Redis accepted the command. Dropping
            # the client guarantees the caller's one terminal retry uses a fresh
            # connection while the state projection remains idempotent.
            await self._discard_client(client)
            raise
        return payload

    async def publish_resolution_result(
        self,
        update: CsvReviewResolutionUpdate,
    ) -> dict[str, Any]:
        """Publish one already-persisted row/group/session result projection."""

        payload = project_resolution_result(
            update,
            published_at=datetime.now(UTC),
        )
        return await self._publish_payload(run_id=update.run_id, payload=payload)

    async def publish_lease_signal(
        self,
        *,
        run_id: UUID,
        session_id: UUID,
        lease_expires_at: datetime,
    ) -> CsvReviewResolutionLeaseSignal:
        """Publish the durable lease deadline used to fail-close one WS stream."""

        signal = CsvReviewResolutionLeaseSignal(
            run_id=run_id,
            session_id=session_id,
            lease_expires_at=lease_expires_at,
            published_at=datetime.now(UTC),
        )
        await self._publish_payload(
            run_id=run_id,
            payload=signal.model_dump(mode="json"),
        )
        return signal

    @asynccontextmanager
    async def subscribe(self, run_id: UUID) -> AsyncIterator[PubSub]:
        client = await self._redis()
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        try:
            await self._transport("subscribe", pubsub.subscribe(_channel(run_id)))
        except Exception:
            with suppress(CsvReviewResolutionTransportError):
                await self._transport("subscription close", pubsub.aclose())
            raise
        try:
            yield pubsub
        finally:
            try:
                await self._transport(
                    "unsubscribe",
                    pubsub.unsubscribe(_channel(run_id)),
                )
            finally:
                await self._transport("subscription close", pubsub.aclose())

    async def receive(
        self,
        pubsub: PubSub,
        *,
        timeout: float = _REDIS_TRANSPORT_TIMEOUT_SECONDS,
    ) -> dict[str, Any] | None:
        message = await self._transport(
            "receive",
            pubsub.get_message(
                ignore_subscribe_messages=True,
                timeout=timeout,
            ),
            timeout_seconds=timeout + self._transport_timeout_seconds,
        )
        if message is None:
            return None
        if not isinstance(message, dict) or message.get("type") != "message":
            raise CsvReviewResolutionTransportError(
                "Redis receive returned an invalid message envelope"
            )
        raw = message.get("data")
        if not isinstance(raw, str):
            raise CsvReviewResolutionTransportError(
                "Redis receive returned a non-text event payload"
            )
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CsvReviewResolutionTransportError(
                "Redis receive returned malformed JSON"
            ) from exc
        if not isinstance(payload, dict):
            raise CsvReviewResolutionTransportError(
                "Redis receive returned a non-object event payload"
            )
        return payload

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await self._transport("close", client.aclose())


@lru_cache(maxsize=1)
def get_csv_review_resolution_event_bus() -> CsvReviewResolutionEventBus:
    return CsvReviewResolutionEventBus()


__all__ = [
    "CSV_REVIEW_RESOLUTION_TRANSPORT_CONTRACT_VERSION",
    "RESOLUTION_LEASE_SIGNAL_EVENT",
    "CsvReviewResolutionEventBus",
    "CsvReviewResolutionLeaseSignal",
    "CsvReviewResolutionTransportError",
    "get_csv_review_resolution_event_bus",
]
