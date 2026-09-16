"""Stop must win over a persisted Questions continuation, including restart."""

from __future__ import annotations

import asyncio
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import asyncpg
import pytest

from tests.test_session_actor_rollout_items import (
    _admit_control_turn,
    _FakeContinuationCoordinator,
    _FakeContinuationIntentStore,
    _FakeStore,
    _PendingPermissionCoordinator,
    _run_admitted_turn,
)
from vestry.runtime.contracts import RunInterruptedEvent, RunStartedEvent
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableIntentState,
)
from vestry.runtime.session_actor import SessionActor, ToolPermissionOp, TurnStartOp


@pytest.fixture(autouse=True)
def _profile_timezone(monkeypatch):
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )


class _InterruptedIntentStore(_FakeContinuationIntentStore):
    def __init__(self, *, expired: bool = True) -> None:
        super().__init__()
        self.expired = expired
        self.cancelled = False

    async def request_cancellation(self, **_kwargs):
        self.cancelled = True
        return "claimed"

    async def list_states(self, **_kwargs):
        return (
            DurableIntentState(
                run_id="run-stop-recovery",
                status="claimed",
                recoverable=self.expired,
                retry_after_seconds=None if self.expired else 12.0,
            ),
        )

    async def abandon_unclaimed_cancellation(self, *, run_id, **_kwargs):
        if self.cancelled and self.expired:
            self.abandoned.append((run_id, None))
            return True
        return False


async def _actor(intent_store):
    store = _FakeStore()
    coordinator = _FakeContinuationCoordinator(run_id="run-stop-recovery")
    actor = SessionActor(
        "session-stop-recovery",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=intent_store,
    )
    actor._schedule_continuation_recovery = Mock()
    await _admit_control_turn(actor, run_id="run-stop-recovery", query="Ask me.")
    await store.append_batch(
        run_id="run-stop-recovery",
        session_id=actor.session_id,
        user_id=actor.owner_user_id,
        events=[
            RunStartedEvent(
                run_id="run-stop-recovery",
                sequence=0,
                input="Ask me.",
                thread_id=actor.session_id,
            )
        ],
    )
    return actor, store, coordinator


@pytest.mark.asyncio
async def test_stop_retires_a_claim_left_by_a_dead_executor():
    intent = _InterruptedIntentStore()
    actor, store, coordinator = await _actor(intent)
    await actor._request_interrupt("run-stop-recovery")
    assert isinstance(store.batches[-1][2][-1], RunInterruptedEvent)
    assert coordinator.continuation_calls == []
    assert (
        await actor._turn_control.active_turn(
            user_id=actor.owner_user_id, thread_id=actor.session_id
        )
        is None
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("expired", [False, True])
async def test_recovery_honors_stop_before_resuming_questions(expired):
    intent = _InterruptedIntentStore(expired=expired)
    actor, store, _coordinator = await _actor(intent)
    # Simulate a crash after the turn accepted Stop, before the intent latch.
    await actor._turn_control.request_interrupt(
        user_id=actor.owner_user_id,
        thread_id=actor.session_id,
        turn_id="run-stop-recovery",
    )
    actor._start_tool_permission_continuation = Mock()
    await actor._reconcile_running_turns()
    actor._start_tool_permission_continuation.assert_not_called()
    assert intent.cancelled
    if expired:
        assert isinstance(store.batches[-1][2][-1], RunInterruptedEvent)
    else:
        assert intent.abandoned == []
        actor._schedule_continuation_recovery.assert_called_once_with(12.0)


@pytest.mark.asyncio
async def test_stop_winning_permission_takeover_does_not_retry_handler():
    intent = _InterruptedIntentStore()
    actor, store, coordinator = await _actor(intent)

    async def lose_to_stop(**_kwargs):
        await actor._turn_control.request_interrupt(
            user_id=actor.owner_user_id,
            thread_id=actor.session_id,
            turn_id="run-stop-recovery",
        )
        intent.cancelled = True
        return None

    intent.claim_for_tool_continuation = lose_to_stop
    await actor._run_tool_permission_continuation(
        ToolPermissionOp(
            kind="tool_permission",
            call_id="call-stop",
            approved=True,
            actor="dev-token",
            user_id="dev-token",
        )
    )
    assert isinstance(store.batches[-1][2][-1], RunInterruptedEvent)
    assert coordinator.continuation_calls == []
    assert coordinator.claim_leases == {}
    actor._schedule_continuation_recovery.assert_not_called()


@pytest.mark.asyncio
async def test_shutdown_releases_executor_while_preserving_question():
    intent = _FakeContinuationIntentStore()
    coordinator = _PendingPermissionCoordinator()
    store = _FakeStore()
    actor = SessionActor(
        "session-stop-shutdown",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=intent,
    )
    task = asyncio.create_task(
        _run_admitted_turn(
            actor,
            TurnStartOp(
                kind="turn/start",
                query="Ask me.",
                actor="dev-token",
                user_id="dev-token",
                provider="glm",
                provider_model="glm-5.2",
                run_id="run-stop-shutdown",
                runtime_metadata={
                    "intent_lease_id": "00000000-0000-4000-8000-000000000001",
                },
            ),
        )
    )
    actor._active_turn = task
    await asyncio.wait_for(coordinator.permission_persisted.wait(), timeout=1)
    await actor.close()
    assert task.cancelled()
    assert len(intent.released) == 1
    assert intent.released[0][0] == "run-stop-shutdown"
    assert [event.event for _, _, batch in store.batches for event in batch] == [
        "run_started",
        "tool_permission_request",
    ]


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,expired,cancelled,expected",
    [
        ("active", True, True, True),
        ("claimed", True, True, True),
        ("claimed", False, True, False),
        ("claimed", True, False, False),
        ("completed", True, True, False),
    ],
)
async def test_postgres_cancel_requires_exact_target_and_no_live_lease(
    status,
    expired,
    cancelled,
    expected,
):
    dsn = os.environ.get("VESTRY_TEST_RAG_POSTGRES_DSN")
    if not dsn:
        pytest.skip("Set VESTRY_TEST_RAG_POSTGRES_DSN for cancellation SQL proof")
    conn = await asyncpg.connect(dsn, timeout=5)
    try:
        # Connection-local tables shadow production names and disappear on
        # close. No application data is copied, updated, or deleted.
        await conn.execute("""
            CREATE TEMP TABLE rag_intent_checkpoints (
                user_id text, session_id text, run_id text, status text,
                checkpoint jsonb DEFAULT '{"keep":"frontier"}',
                lease_id uuid, lease_expires_at timestamptz,
                cancel_requested_at timestamptz, version int DEFAULT 1,
                updated_at timestamptz DEFAULT NOW()
            )
        """)
        await conn.execute(
            """
            INSERT INTO rag_intent_checkpoints (
                user_id, session_id, run_id, status, lease_id,
                lease_expires_at, cancel_requested_at
            ) VALUES ('user', 'session', 'run', $1,
                CASE WHEN $1 = 'active' THEN NULL
                     ELSE '00000000-0000-4000-8000-000000000001'::uuid END,
                NOW() + make_interval(secs => $2),
                CASE WHEN $3 THEN NOW() ELSE NULL END)
        """,
            status,
            -10 if expired else 60,
            cancelled,
        )
        await conn.execute("""
            INSERT INTO rag_intent_checkpoints
            SELECT 'other-user', session_id, run_id, status, checkpoint,
                   lease_id, lease_expires_at, cancel_requested_at, version, updated_at
            FROM rag_intent_checkpoints
        """)

        @asynccontextmanager
        async def connection():
            yield conn

        store = DurableIntentCheckpointStore(
            memory=SimpleNamespace(_connection=connection)
        )
        assert (
            await store.abandon_unclaimed_cancellation(
                user_id="user",
                session_id="session",
                run_id="run",
            )
            is expected
        )
        rows = await conn.fetch(
            "SELECT user_id,status,version FROM rag_intent_checkpoints ORDER BY user_id"
        )
        assert dict(rows[0]) == {
            "user_id": "other-user",
            "status": status,
            "version": 1,
        }
        assert rows[1]["status"] == ("abandoned" if expected else status)
    finally:
        await conn.close()
