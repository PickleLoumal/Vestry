"""The actor consumes a known write receipt rather than rediscovering success."""

from unittest.mock import AsyncMock

import pytest

from tests.test_session_actor_rollout_items import (
    _FakeContinuationIntentStore,
    _FakeCoordinator,
    _FakeStore,
    _run_admitted_turn,
)
from vestry.runtime.contracts import RunCompletedEvent
from vestry.runtime.durable_intent import DurableIntentState
from vestry.runtime.session_actor import SessionActor, TurnStartOp


@pytest.mark.asyncio
@pytest.mark.parametrize("persisted", [True, False])
async def test_actor_only_confirms_history_when_completion_write_is_unknown(
    persisted, monkeypatch
):
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="UTC"),
    )

    class Coordinator(_FakeCoordinator):
        async def stream(self, **kwargs):
            async for event in super().stream(**kwargs):
                if isinstance(event, RunCompletedEvent):
                    kwargs["_persistence_receipt"].persisted = persisted
                yield event

    store = _FakeStore()
    actor = SessionActor(
        "history-receipt",
        owner_user_id="dev-token",
        coordinator=Coordinator(),
        event_store=store,
    )
    actor._ensure_completed_interaction_persisted = AsyncMock(return_value=True)
    try:
        await _run_admitted_turn(
            actor,
            TurnStartOp(
                kind="turn/start",
                query="Check the budget",
                actor="dev-token",
                user_id="dev-token",
                provider="openai",
                provider_model="test-model",
                run_id="receipt-turn",
            ),
        )
        assert any(
            isinstance(event, RunCompletedEvent)
            for _, _, batch in store.batches
            for event in batch
        )
        if persisted:
            actor._ensure_completed_interaction_persisted.assert_not_awaited()
        else:
            actor._ensure_completed_interaction_persisted.assert_awaited_once_with(
                "receipt-turn"
            )
    finally:
        await actor.close()


@pytest.mark.asyncio
async def test_pending_history_repair_keeps_checkpoint_and_delays_next_replay(
    monkeypatch,
):
    intents = _FakeContinuationIntentStore()
    intents.list_states = AsyncMock(
        return_value=(
            DurableIntentState(
                run_id="run",
                status="active",
                recoverable=True,
                retry_after_seconds=None,
            ),
        )
    )
    actor = SessionActor(
        "session",
        owner_user_id="dev-token",
        coordinator=_FakeCoordinator(),
        event_store=_FakeStore(),
        intent_checkpoint_store=intents,
    )
    delays = []
    monkeypatch.setattr(
        actor, "_terminal_event_name", AsyncMock(return_value="run_completed")
    )
    monkeypatch.setattr(
        actor,
        "_ensure_completed_interaction_persisted",
        AsyncMock(side_effect=[False, True]),
    )
    monkeypatch.setattr(actor, "_schedule_continuation_recovery", delays.append)
    try:
        await actor._reconcile_running_turns()
        assert delays == [30.0]
        assert not intents.completed
        await actor._reconcile_running_turns()
        assert intents.completed == [("run", None)]
        assert delays == [30.0]
    finally:
        await actor.close()
