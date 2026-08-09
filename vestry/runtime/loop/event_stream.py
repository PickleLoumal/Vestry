"""Single-owner event emission for one Vestry runtime run.

``RunEventEmitter`` is the sole authority for a run's public event envelope.
Producers supply an event class and its payload; the emitter owns ``run_id``,
``sequence``, canonical validation, FIFO delivery, and terminal lifecycle.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any, TypeVar, cast

from pydantic import TypeAdapter

from vestry.runtime.contracts import (
    RunCompletedEvent,
    RunFailedEvent,
    RunInterruptedEvent,
    RunStartedEvent,
    RuntimeEventBase,
    RuntimeStreamEvent,
)

_EventT = TypeVar("_EventT", bound=RuntimeEventBase)
_RUNTIME_EVENT_ADAPTER = TypeAdapter(RuntimeStreamEvent)
_TERMINAL_EVENT_TYPES = (RunCompletedEvent, RunInterruptedEvent, RunFailedEvent)
_OWNED_ENVELOPE_FIELDS = frozenset({"event", "run_id", "sequence"})

# ``None`` is the queue's private end-of-stream marker. RuntimeStreamEvent can
# never be None, so consumers can distinguish closure without another public
# event contract.
RunEventQueueItem = RuntimeStreamEvent | None


class RunEventEmitterClosedError(RuntimeError):
    """Raised when a producer emits after terminal publication or close."""


class RunEventEmitterInvariantError(RuntimeError):
    """Raised when a producer would violate a run lifecycle invariant."""


class RunEventEmitter:
    """Own canonical event ordering and lifecycle for exactly one run.

    ``emit`` deliberately has no await point. Within a VestryLoop event loop,
    event validation, sequence allocation, canonical accumulation, and queue
    insertion therefore form one indivisible FIFO operation. The queue is
    unbounded because backpressure after assigning a public sequence could
    otherwise create gaps or make publication state ambiguous.

    A terminal event closes the producer side automatically after enqueuing the
    terminal itself. ``close`` is an idempotent escape hatch for shutdown paths
    that end without a public terminal.
    """

    def __init__(self, *, run_id: str, start_sequence: int = 0) -> None:
        if not isinstance(run_id, str):
            raise TypeError("RunEventEmitter.run_id must be a string")
        normalized_run_id = run_id.strip()
        if not normalized_run_id:
            raise ValueError("RunEventEmitter.run_id must not be blank")
        if isinstance(start_sequence, bool) or not isinstance(start_sequence, int):
            raise TypeError("RunEventEmitter.start_sequence must be an integer")
        if start_sequence < 0:
            raise ValueError("RunEventEmitter.start_sequence must be non-negative")

        self._run_id = normalized_run_id
        self._next_sequence = start_sequence
        self._events: list[RuntimeStreamEvent] = []
        self._queue: asyncio.Queue[RunEventQueueItem] = asyncio.Queue(maxsize=0)
        self._run_started_emitted = False
        self._terminal_event: (
            RunCompletedEvent | RunInterruptedEvent | RunFailedEvent | None
        ) = None
        self._closed = False

    @property
    def run_id(self) -> str:
        """The immutable run id stamped onto every emitted event."""

        return self._run_id

    @property
    def next_sequence(self) -> int:
        """The sequence that the next valid event will receive."""

        return self._next_sequence

    @property
    def events(self) -> tuple[RuntimeStreamEvent, ...]:
        """Immutable snapshot of canonical events emitted by this instance."""

        return tuple(self._events)

    @property
    def queue(self) -> asyncio.Queue[RunEventQueueItem]:
        """FIFO queue for the single VestryLoop streaming consumer."""

        return self._queue

    @property
    def terminal_event(
        self,
    ) -> RunCompletedEvent | RunInterruptedEvent | RunFailedEvent | None:
        """The published terminal event, if the run reached one."""

        return self._terminal_event

    @property
    def closed(self) -> bool:
        """Whether the producer side has been sealed."""

        return self._closed

    def emit(
        self,
        event_class: type[_EventT],
        /,
        **payload: Any,
    ) -> _EventT:
        """Validate, sequence, retain, and enqueue one canonical runtime event.

        ``event``, ``run_id``, and ``sequence`` belong to this module's
        interface and cannot be supplied by producers. Failed validation does
        not consume a sequence.
        """

        if self._closed:
            raise RunEventEmitterClosedError(
                f"run event stream {self._run_id!r} is closed"
            )
        if not isinstance(event_class, type) or not issubclass(
            event_class, RuntimeEventBase
        ):
            raise TypeError("event_class must be a RuntimeEventBase subclass")

        owned_fields = _OWNED_ENVELOPE_FIELDS.intersection(payload)
        if owned_fields:
            fields = ", ".join(sorted(owned_fields))
            raise TypeError(f"RunEventEmitter owns envelope field(s): {fields}")
        if event_class is RunStartedEvent and self._run_started_emitted:
            raise RunEventEmitterInvariantError(
                f"run {self._run_id!r} already emitted RunStartedEvent"
            )

        candidate = event_class(
            run_id=self._run_id,
            sequence=self._next_sequence,
            **payload,
        )
        canonical = _RUNTIME_EVENT_ADAPTER.validate_python(candidate, strict=True)
        if type(canonical) is not event_class:
            raise TypeError("event_class must be a member of RuntimeStreamEvent")

        is_terminal = isinstance(canonical, _TERMINAL_EVENT_TYPES)
        if is_terminal and self._terminal_event is not None:
            raise RunEventEmitterInvariantError(
                f"run {self._run_id!r} already emitted a terminal event"
            )

        self._events.append(canonical)
        self._queue.put_nowait(canonical)
        self._next_sequence += 1

        if isinstance(canonical, RunStartedEvent):
            self._run_started_emitted = True
        if is_terminal:
            terminal = cast(
                RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
                canonical,
            )
            self._terminal_event = terminal
            self._seal()

        return cast(_EventT, canonical)

    async def close(self) -> None:
        """Idempotently seal the stream and wake its async consumer."""

        self._seal()

    async def stream(self) -> AsyncIterator[RuntimeStreamEvent]:
        """Yield queued events in emission order until terminal or close."""

        while True:
            event = await self._queue.get()
            if event is None:
                return
            yield event

    def _seal(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put_nowait(None)


__all__ = [
    "RunEventEmitter",
    "RunEventEmitterClosedError",
    "RunEventEmitterInvariantError",
    "RunEventQueueItem",
]
