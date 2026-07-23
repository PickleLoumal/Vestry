"""Lifecycle and ordering contracts for the native Vestry run event stream."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from vestry.runtime.contracts import (
    RunError,
    RunFailedEvent,
    RunStartedEvent,
    WorkActivityEvent,
)
from vestry.runtime.loop.event_stream import (
    RunEventEmitter,
    RunEventEmitterClosedError,
    RunEventEmitterInvariantError,
)


def test_emit_owns_run_envelope_and_allocates_gap_free_sequences() -> None:
    emitter = RunEventEmitter(run_id=" run-42 ", start_sequence=7)

    started = emitter.emit(RunStartedEvent, input="Analyze cash flow")
    activity = emitter.emit(
        WorkActivityEvent,
        item_id="run-42:preparing",
        activity_key="preparing",
        status="started",
    )

    assert emitter.run_id == "run-42"
    assert (started.run_id, started.sequence) == ("run-42", 7)
    assert (activity.run_id, activity.sequence) == ("run-42", 8)
    assert emitter.next_sequence == 9
    assert emitter.events == (started, activity)


def test_invalid_event_does_not_consume_a_sequence() -> None:
    emitter = RunEventEmitter(run_id="run-validation", start_sequence=3)

    with pytest.raises(ValidationError):
        emitter.emit(
            WorkActivityEvent,
            item_id="run-validation:preparing",
            activity_key="preparing",
            status="not-a-status",
        )

    event = emitter.emit(
        WorkActivityEvent,
        item_id="run-validation:preparing",
        activity_key="preparing",
        status="started",
    )
    assert event.sequence == 3
    assert emitter.next_sequence == 4


@pytest.mark.parametrize("field", ["event", "run_id", "sequence"])
def test_producer_cannot_override_owned_envelope_fields(field: str) -> None:
    emitter = RunEventEmitter(run_id="run-owned")

    with pytest.raises(TypeError, match="owns envelope field"):
        emitter.emit(
            WorkActivityEvent,
            item_id="run-owned:preparing",
            activity_key="preparing",
            status="started",
            **{field: "wrong"},
        )

    assert emitter.next_sequence == 0
    assert emitter.events == ()


def test_run_started_can_be_emitted_at_most_once() -> None:
    emitter = RunEventEmitter(run_id="run-start")
    emitter.emit(RunStartedEvent, input="First prompt")

    with pytest.raises(RunEventEmitterInvariantError, match="already emitted"):
        emitter.emit(RunStartedEvent, input="Duplicate prompt")

    assert [event.sequence for event in emitter.events] == [0]
    assert emitter.next_sequence == 1


def test_run_started_rejects_removed_execution_identity() -> None:
    emitter = RunEventEmitter(run_id="run-no-graph")

    with pytest.raises(ValidationError):
        emitter.emit(
            RunStartedEvent,
            input="Analyze cash flow",
            graph="removed-runtime-identity",
        )

    assert emitter.events == ()
    assert emitter.next_sequence == 0


@pytest.mark.asyncio
async def test_terminal_is_last_and_closes_fifo_stream() -> None:
    emitter = RunEventEmitter(run_id="run-terminal", start_sequence=11)
    activity = emitter.emit(
        WorkActivityEvent,
        item_id="run-terminal:starting-analysis",
        activity_key="starting_analysis",
        status="completed",
    )
    terminal = emitter.emit(
        RunFailedEvent,
        error=RunError(message="Provider disconnected", retryable=True),
    )

    streamed = [event async for event in emitter.stream()]

    assert streamed == [activity, terminal]
    assert emitter.events == (activity, terminal)
    assert emitter.terminal_event is terminal
    assert emitter.closed is True
    assert [event.sequence for event in streamed] == [11, 12]

    with pytest.raises(RunEventEmitterClosedError, match="is closed"):
        emitter.emit(
            WorkActivityEvent,
            item_id="run-terminal:preparing-verification",
            activity_key="preparing_verification",
            status="started",
        )


@pytest.mark.asyncio
async def test_explicit_close_is_idempotent_and_wakes_consumer() -> None:
    emitter = RunEventEmitter(run_id="run-close")
    event = emitter.emit(
        WorkActivityEvent,
        item_id="run-close:preparing",
        activity_key="preparing",
        status="started",
    )

    await emitter.close()
    await emitter.close()

    assert [item async for item in emitter.stream()] == [event]
    assert emitter.terminal_event is None
    with pytest.raises(RunEventEmitterClosedError):
        emitter.emit(
            WorkActivityEvent,
            item_id="run-close:preparing",
            activity_key="preparing",
            status="completed",
        )


def test_constructor_rejects_invalid_run_identity_and_sequence() -> None:
    with pytest.raises(ValueError, match="run_id must not be blank"):
        RunEventEmitter(run_id="   ")
    with pytest.raises(ValueError, match="start_sequence must be non-negative"):
        RunEventEmitter(run_id="run", start_sequence=-1)
    with pytest.raises(TypeError, match="start_sequence must be an integer"):
        RunEventEmitter(run_id="run", start_sequence=True)
