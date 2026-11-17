"""Real actor entry points must retire rejected writes and preserve unknown outcomes."""

from unittest.mock import AsyncMock, Mock

import asyncpg
import pytest

from tests.test_session_actor_rollout_items import (
    _admit_control_turn,
    _FakeContinuationCoordinator,
    _FakeContinuationIntentStore,
    _FakeCoordinator,
    _FakeStore,
    _run_admitted_turn,
)
from tests.test_session_actor_rollout_items import (
    _isolate_profile_timezone_lookup as _isolate_profile_timezone_lookup,
)
from vestry.runtime.contracts import RunFailedEvent
from vestry.runtime.session_actor import SessionActor, ToolPermissionOp, TurnStartOp


@pytest.mark.asyncio
@pytest.mark.parametrize("permission", [False, True])
@pytest.mark.parametrize(
    "failure",
    [
        asyncpg.ProgramLimitExceededError("synthetic rejected event"),
        asyncpg.InvalidTextRepresentationError("synthetic invalid value"),
        TimeoutError("unknown commit"),
        ConnectionResetError("lost acknowledgement"),
    ],
)
async def test_failed_append_has_one_owner_for_cleanup(permission, failure):
    class Store(_FakeStore):
        attempts = 0

        async def append_batch(self, **kwargs):
            if not any(isinstance(e, RunFailedEvent) for e in kwargs["events"]):
                self.attempts += 1
            if self.attempts == 1 and not any(
                isinstance(e, RunFailedEvent) for e in kwargs["events"]
            ):
                raise failure
            return await super().append_batch(**kwargs)

    store = Store()
    coordinator = _FakeContinuationCoordinator() if permission else _FakeCoordinator()
    intent = _FakeContinuationIntentStore()
    actor = SessionActor(
        "failure-session",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=intent,
    )
    actor._schedule_continuation_recovery = Mock()
    actor._emit_failed = AsyncMock(wraps=actor._emit_failed)
    try:
        if permission:
            await _admit_control_turn(
                actor, run_id=coordinator.run_id, query="synthetic"
            )
            await actor._run_tool_permission_continuation(
                ToolPermissionOp(
                    kind="tool_permission",
                    call_id="call-continue",
                    approved=True,
                    actor="dev-token",
                    user_id="dev-token",
                )
            )
        else:
            await _run_admitted_turn(
                actor,
                TurnStartOp(
                    kind="turn/start",
                    query="synthetic",
                    actor="dev-token",
                    user_id="dev-token",
                    provider="glm",
                    provider_model="synthetic",
                    run_id="run-failure",
                    runtime_metadata={"intent_lease_id": "test-lease"},
                ),
            )
        permanent = isinstance(failure, asyncpg.PostgresError)
        assert store.attempts == 1, "cleanup must not resend the failed event"
        assert len(actor._pending) == (0 if permanent else 1)
        assert actor._emit_failed.await_count == (1 if permanent else 0)
        assert len(intent.abandoned) == (1 if permanent else 0)
        assert len(intent.released) == (0 if permanent else 1)
        if permanent:
            assert any(
                isinstance(e, RunFailedEvent)
                for _, _, batch in store.batches
                for e in batch
            )
        else:
            original = actor._pending[0]
            await actor._flush(original.run_id)
            assert store.attempts == 2
            assert not actor._pending
        assert actor._intent_lease_heartbeat_task is None
    finally:
        await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("permission", [False, True])
async def test_cancelled_unknown_write_can_be_rejected_without_losing_cleanup(
    permission,
):
    import asyncio

    class Store(_FakeStore):
        attempts = 0

        async def append_batch(self, **kwargs):
            if not any(isinstance(e, RunFailedEvent) for e in kwargs["events"]):
                self.attempts += 1
                if self.attempts == 1:
                    raise asyncio.CancelledError
                raise asyncpg.ProgramLimitExceededError(
                    "definite rejection during drain"
                )
            return await super().append_batch(**kwargs)

    store = Store()
    coordinator = _FakeContinuationCoordinator() if permission else _FakeCoordinator()
    intent = _FakeContinuationIntentStore()
    actor = SessionActor(
        "cancel-rejected",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=intent,
    )
    with pytest.raises(asyncio.CancelledError):
        if permission:
            await _admit_control_turn(
                actor, run_id=coordinator.run_id, query="synthetic"
            )
            await actor._run_tool_permission_continuation(
                ToolPermissionOp(
                    kind="tool_permission",
                    call_id="call-continue",
                    approved=True,
                    actor="dev-token",
                    user_id="dev-token",
                )
            )
        else:
            await _run_admitted_turn(
                actor,
                TurnStartOp(
                    kind="turn/start",
                    query="synthetic",
                    actor="dev-token",
                    user_id="dev-token",
                    provider="glm",
                    provider_model="synthetic",
                    run_id="run-cancel-rejected",
                    runtime_metadata={"intent_lease_id": "test-lease"},
                ),
            )
    assert store.attempts == 2
    assert not actor._pending
    assert len(intent.abandoned) == 1
    assert any(
        isinstance(e, RunFailedEvent) for _, _, batch in store.batches for e in batch
    )
    if permission:
        assert not coordinator.claim_leases
    await actor.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("permission", [False, True])
async def test_recovery_drains_unknown_append_before_allocating_source_sequences(
    permission,
):
    from dataclasses import replace

    class Store(_FakeStore):
        failed = False

        async def append_batch(self, **kwargs):
            if not self.failed:
                self.failed = True
                raise TimeoutError("unknown write outcome")
            return await super().append_batch(**kwargs)

    store = Store()
    coordinator = _FakeContinuationCoordinator() if permission else _FakeCoordinator()
    intent = _FakeContinuationIntentStore()
    actor = SessionActor(
        "resume-write",
        owner_user_id="dev-token",
        coordinator=coordinator,
        event_store=store,
        intent_checkpoint_store=intent,
    )
    actor._schedule_continuation_recovery = Mock()
    try:
        if permission:
            await _admit_control_turn(
                actor, run_id=coordinator.run_id, query="synthetic"
            )
            op = ToolPermissionOp(
                kind="tool_permission",
                call_id="call-continue",
                approved=True,
                actor="dev-token",
                user_id="dev-token",
            )

            async def resume():
                await actor._run_tool_permission_continuation(op)

            calls = coordinator.continuation_calls
        else:
            op = TurnStartOp(
                kind="turn/start",
                query="synthetic",
                actor="dev-token",
                user_id="dev-token",
                run_id="resume-run",
                provider="glm",
                provider_model="synthetic",
                runtime_metadata={"intent_lease_id": "test-lease"},
            )
            await _admit_control_turn(actor, run_id=op.run_id, query=op.query)
            op = replace(
                op,
                runtime_metadata=await actor._admission_runtime_metadata(
                    op, dict(op.runtime_metadata)
                ),
            )

            async def resume():
                await actor._run_turn(op)

            calls = coordinator.calls
        await resume()
        original = actor._pending[0]
        await resume()
        assert len(calls) == 2
        assert calls[1]["_sequence_start"] == original.sequence + 1
        assert not actor._pending
        assert sum(e is original for _, _, events in store.batches for e in events) == 1
    finally:
        await actor.close()
