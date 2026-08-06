from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from vestry.imports.contracts import (
    CsvReviewResolutionItem,
    CsvReviewResolutionItemStatus,
    CsvReviewResolutionUpdate,
)
from vestry.imports.review_actions import (
    CSV_REVIEW_ACTION_CONTRACT_VERSION,
    ReviewBasis,
    ReviewScope,
    SetSettlementAction,
)
from vestry.imports.review_resolution_events import (
    CSV_REVIEW_RESOLUTION_TRANSPORT_CONTRACT_VERSION,
    RESOLUTION_LEASE_SIGNAL_EVENT,
    CsvReviewResolutionEventBus,
    CsvReviewResolutionTransportError,
)

RUN_ID = UUID("00000000-0000-0000-0000-000000000124")
SESSION_ID = UUID("00000000-0000-0000-0000-000000000123")
ROW_ID = UUID("00000000-0000-0000-0000-000000000125")


def _resolution_item() -> CsvReviewResolutionItem:
    recorded_at = datetime(2026, 8, 4, 9, 0, tzinfo=UTC)
    return CsvReviewResolutionItem(
        id=UUID("00000000-0000-0000-0000-000000000126"),
        run_id=RUN_ID,
        session_id=SESSION_ID,
        row_id=ROW_ID,
        capability_id="fx_settlement",
        scope=ReviewScope(kind="row", row_ids=(ROW_ID,), target_id=None),
        action=SetSettlementAction(
            kind="set_settlement",
            settled_amount=Decimal("123.4500"),
            settled_currency="CNY",
            confirmed=True,
        ),
        required_input=None,
        source="resolution_agent",
        confidence=0.98,
        evidence="Exact source settlement amount",
        basis=ReviewBasis(fingerprint="basis-1", snapshot={"amount": "17.25"}),
        contract_version=CSV_REVIEW_ACTION_CONTRACT_VERSION,
        idempotency_key="resolution-1",
        atomic_group_id=None,
        status=CsvReviewResolutionItemStatus.RESOLVED,
        created_at=recorded_at,
        updated_at=recorded_at,
    )


class _RecordingRedis:
    def __init__(self) -> None:
        self.ping_calls = 0
        self.publications: list[tuple[str, str]] = []
        self.closed = False

    async def ping(self) -> bool:
        self.ping_calls += 1
        return True

    async def publish(self, channel: str, payload: str) -> int:
        self.publications.append((channel, payload))
        return 1

    async def aclose(self) -> None:
        self.closed = True


async def test_resolution_result_event_matches_the_durable_update() -> None:
    redis = _RecordingRedis()
    factory_calls: list[dict[str, object]] = []

    def redis_factory(_url: str, **kwargs):
        factory_calls.append(kwargs)
        return redis

    persisted_at = datetime(2026, 8, 4, 9, 0, 1, tzinfo=UTC)
    update = CsvReviewResolutionUpdate(
        run_id=RUN_ID,
        session_id=SESSION_ID,
        provider="deepseek",
        model="deepseek-v4",
        affected_row_ids=(ROW_ID,),
        items=(_resolution_item(),),
        row_statuses={str(ROW_ID): "ready"},
        resolution_status_counts={"ready": 1, "needs_user": 0, "failed": 0},
        persisted_at=persisted_at,
    )
    bus = CsvReviewResolutionEventBus(redis_factory=redis_factory)

    published = await bus.publish_resolution_result(update)

    assert factory_calls == [
        {
            "decode_responses": True,
            "health_check_interval": 30,
            "socket_connect_timeout": 1.0,
            "socket_timeout": 1.0,
        }
    ]
    assert redis.ping_calls == 1
    assert len(redis.publications) == 1
    channel, raw_payload = redis.publications[0]
    assert channel == f"vestry:csv-review-resolution:{RUN_ID}"
    payload = json.loads(raw_payload)
    assert payload == published
    assert payload["event"] == "resolution_result"
    assert payload["contract_version"] == CSV_REVIEW_ACTION_CONTRACT_VERSION
    assert payload["affected_row_ids"] == [str(ROW_ID)]
    assert payload["row_statuses"] == {str(ROW_ID): "ready"}
    assert payload["resolution_status_counts"] == {
        "ready": 1,
        "needs_user": 0,
        "failed": 0,
    }
    assert payload["persisted_at"] == persisted_at.isoformat()
    assert datetime.fromisoformat(payload["published_at"]) >= persisted_at
    assert payload["items"][0]["provider"] == "deepseek"
    assert payload["items"][0]["model"] == "deepseek-v4"
    assert payload["items"][0]["action"] == {
        "kind": "set_settlement",
        "settled_amount": "123.4500",
        "settled_currency": "CNY",
        "confirmed": True,
    }
    assert "field" not in payload["items"][0]
    assert "proposed_value" not in payload["items"][0]


async def test_publish_timeout_is_an_explicit_transport_failure() -> None:
    publish_cancelled = asyncio.Event()

    class BlockingRedis(_RecordingRedis):
        async def publish(self, _channel: str, _payload: str) -> int:
            try:
                await asyncio.Event().wait()
            finally:
                publish_cancelled.set()
            return 0

    blocked_redis = BlockingRedis()
    fresh_redis = _RecordingRedis()
    clients = [blocked_redis, fresh_redis]
    update = CsvReviewResolutionUpdate(
        run_id=RUN_ID,
        session_id=SESSION_ID,
        provider="qwen",
        model="qwen3.6-plus",
        affected_row_ids=(ROW_ID,),
        items=(_resolution_item(),),
        row_statuses={str(ROW_ID): "ready"},
        resolution_status_counts={"ready": 1},
        persisted_at=datetime.now(UTC),
    )
    bus = CsvReviewResolutionEventBus(
        redis_factory=lambda *_args, **_kwargs: clients.pop(0),
        transport_timeout_seconds=0.01,
    )

    with pytest.raises(
        CsvReviewResolutionTransportError,
        match="publish timed out",
    ):
        await bus.publish_resolution_result(update)

    assert publish_cancelled.is_set()
    assert blocked_redis.closed is True

    published = await bus.publish_resolution_result(update)

    assert fresh_redis.ping_calls == 1
    assert len(fresh_redis.publications) == 1
    assert json.loads(fresh_redis.publications[0][1]) == published


async def test_lease_signal_is_typed_and_uses_the_run_channel() -> None:
    redis = _RecordingRedis()
    bus = CsvReviewResolutionEventBus(
        redis_factory=lambda *_args, **_kwargs: redis,
    )
    lease_expires_at = datetime.now(UTC) + timedelta(minutes=2)

    signal = await bus.publish_lease_signal(
        run_id=RUN_ID,
        session_id=SESSION_ID,
        lease_expires_at=lease_expires_at,
    )

    assert signal.event == RESOLUTION_LEASE_SIGNAL_EVENT
    assert (
        signal.contract_version
        == CSV_REVIEW_RESOLUTION_TRANSPORT_CONTRACT_VERSION
    )
    assert signal.run_id == RUN_ID
    assert signal.session_id == SESSION_ID
    assert signal.lease_expires_at == lease_expires_at
    assert len(redis.publications) == 1
    channel, raw_payload = redis.publications[0]
    assert channel == f"vestry:csv-review-resolution:{RUN_ID}"
    assert json.loads(raw_payload) == signal.model_dump(mode="json")
