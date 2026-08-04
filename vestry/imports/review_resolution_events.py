"""Cross-process event transport for live CSV review resolution updates."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Any, Literal
from uuid import UUID

from redis.asyncio import Redis
from redis.asyncio.client import PubSub

from vestry.config import settings
from vestry.imports.contracts import CsvReviewResolutionItem

_CHANNEL_PREFIX = "vestry:csv-review-resolution"


def _channel(run_id: UUID | str) -> str:
    return f"{_CHANNEL_PREFIX}:{run_id}"


def _item_payload(item: CsvReviewResolutionItem) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "run_id": str(item.run_id),
        "row_id": str(item.row_id),
        "checklist_id": item.checklist_id,
        "field": item.field,
        "proposed_value": dict(item.proposed_value),
        "source": item.source,
        "confidence": item.confidence,
        "evidence": item.evidence,
        "status": item.status.value,
    }


class CsvReviewResolutionEventBus:
    """Redis pub/sub layered over the durable resolution row projection.

    Redis is delivery only. The database remains authoritative, so a new or
    reconnected subscriber always starts from a complete run snapshot before
    consuming live row events.
    """

    def __init__(self) -> None:
        self._client: Redis | None = None
        self._client_lock = asyncio.Lock()

    async def _redis(self) -> Redis:
        if self._client is not None:
            return self._client
        async with self._client_lock:
            if self._client is None:
                self._client = Redis.from_url(
                    settings.celery_broker_url,
                    decode_responses=True,
                    health_check_interval=30,
                )
        return self._client

    async def publish_row(
        self,
        *,
        run_id: UUID,
        session_id: UUID,
        row_id: UUID,
        status: str,
        items: tuple[CsvReviewResolutionItem, ...],
    ) -> None:
        payload = {
            "event": "row_resolved",
            "run_id": str(run_id),
            "session_id": str(session_id),
            "row_id": str(row_id),
            "row_status": status,
            "items": [_item_payload(item) for item in items],
        }
        client = await self._redis()
        await client.publish(
            _channel(run_id),
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
        )

    async def publish_terminal(
        self,
        *,
        run_id: UUID,
        session_id: UUID,
        status: Literal["ready", "failed"],
    ) -> None:
        client = await self._redis()
        await client.publish(
            _channel(run_id),
            json.dumps(
                {
                    "event": "run_terminal",
                    "run_id": str(run_id),
                    "session_id": str(session_id),
                    "status": status,
                },
                separators=(",", ":"),
            ),
        )

    @asynccontextmanager
    async def subscribe(self, run_id: UUID) -> AsyncIterator[PubSub]:
        client = await self._redis()
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        await pubsub.subscribe(_channel(run_id))
        try:
            yield pubsub
        finally:
            await pubsub.unsubscribe(_channel(run_id))
            await pubsub.aclose()

    @staticmethod
    async def receive(
        pubsub: PubSub, *, timeout: float = 20.0
    ) -> dict[str, Any] | None:
        message = await pubsub.get_message(
            ignore_subscribe_messages=True,
            timeout=timeout,
        )
        if not isinstance(message, dict) or message.get("type") != "message":
            return None
        raw = message.get("data")
        if not isinstance(raw, str):
            return None
        payload = json.loads(raw)
        return payload if isinstance(payload, dict) else None

    async def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            await client.aclose()


@lru_cache(maxsize=1)
def get_csv_review_resolution_event_bus() -> CsvReviewResolutionEventBus:
    return CsvReviewResolutionEventBus()


__all__ = [
    "CsvReviewResolutionEventBus",
    "get_csv_review_resolution_event_bus",
]
