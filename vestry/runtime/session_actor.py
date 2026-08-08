"""Long-lived chat session actor + manager (VES-168).

Codex-style "the agent process owns the session, the UI is just a
subscriber". Each :class:`SessionActor` owns a single submission loop that
consumes typed ops (``user_turn`` / ``interrupt`` / ``tool_permission`` /
``approve`` / ``reject``) and runs at-most-one active turn at a time. Runtime
structural events are persisted (``ChatRunEventStore.append_batch``) before
fan-out. High-frequency reasoning events take a live-first path and are
persisted on a short timer; their window/chunk identity makes the later durable
delivery idempotent while keeping database latency out of token rendering.

The :class:`SessionManager` keeps actors resident by ``session_id``, lazily
rebuilds them on cache miss, takes over durable permission continuations via
database leases, and evicts idle actors after a configurable grace window.
Warm waiters remain process-local; private checkpoints make their continuation
recoverable after a worker restart.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal
from uuid import uuid4

from vestry.ledger.business_date import actor_timezone_scope
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.runtime.chat_run_events import (
    ATTENTION_RUNTIME_EVENTS,
    ITEM_KIND_EMITTED_EVENT,
    ChatRunEventInvariantError,
    ChatRunEventRecord,
    ChatRunEventStore,
)
from vestry.runtime.contracts import (
    ProviderAttemptSummary,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunStartedEvent,
    RuntimeStreamEvent,
    ToolPermissionRequestEvent,
)
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableIntentCorruption,
    DurableIntentLeaseLost,
    IntentFrontierCheckpoint,
    NullDurableIntentCheckpointStore,
    is_retryable_intent_failure,
)
from vestry.runtime.json_types import thaw_json_object
from vestry.runtime.loop.context import (
    TURN_RESUME_SCHEMA_VERSION,
    TurnContextSnapshot,
)
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.run_latency import run_latency_registry
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.transcript_items import (
    ModelRolloutItem,
    model_visible_answer_text,
    response_item_from_message,
    validate_response_item,
)

if TYPE_CHECKING:
    from vestry.automation.scheduler import AutomationDispatchRequest
    from vestry.runtime.turn_coordinator import TurnCoordinator

logger = get_logger(__name__)

# Reasoning is broadcast immediately, then durably batched on a bounded time
# window. The count cap is only a memory/backpressure guard; it is no longer the
# condition that determines what the user sees.
_REALTIME_PERSISTED_EVENT_NAMES = frozenset(
    {
        "reasoning_window_started",
        "reasoning_delta",
        "reasoning_window_completed",
    }
)
_REALTIME_PERSIST_INTERVAL_SECONDS = 0.02
_REALTIME_PERSIST_BATCH_LIMIT = 128
_TRANSIENT_EVENT_NAMES = frozenset(
    {
        "answer_preview_delta",
        "answer_preview_retract",
        "answer_preview_reset",
    }
)
_DEFAULT_GRACE_SECONDS = 30 * 60
_CLOSE_TASK_DRAIN_TIMEOUT_SECONDS = 5.0
_CLOSE_FLUSH_TIMEOUT_SECONDS = 5.0
ChatRunEventListener = Callable[[ChatRunEventRecord], Awaitable[None]]
AutomationHeartbeat = Callable[..., Awaitable[bool]]


class _InteractionPersistencePending(RuntimeError):
    """Keep the durable intent frontier until canonical history is repaired."""

    retryable = True


class SessionEventSequenceInvariantError(RuntimeError):
    """The coordinator emitted an event outside its run-owned sequence."""


class SessionActorClosedError(RuntimeError):
    """The session actor no longer accepts submissions or subscribers."""


class SessionActorCloseError(RuntimeError):
    """The actor could not durably quiesce within its shutdown bound."""


class SessionManagerClosedError(RuntimeError):
    """The session manager has begun its terminal shutdown."""


class SessionManagerCloseError(RuntimeError):
    """The manager could not drain every owned task and actor."""


def _is_automation_lifecycle_record(record: ChatRunEventRecord) -> bool:
    event = record.event
    event_type = event.get("event")
    return event_type in ATTENTION_RUNTIME_EVENTS


def _record_persisted_latency_milestone(record: ChatRunEventRecord) -> None:
    event = record.event
    event_type = event.get("event")
    run_id = record.run_id
    if event_type == "run_started":
        metadata = event.get("metadata")
        attributes = dict(metadata) if isinstance(metadata, dict) else {}
        run_latency_registry.start(
            run_id,
            milestone="run_started",
            **attributes,
        )
        return
    if event_type == "tool_result":
        display = event.get("display")
        if not (isinstance(display, dict) and display.get("hidden") is True):
            run_latency_registry.mark(run_id, "first_visible_result")
        return
    commentary_text = (
        event.get("delta")
        if event_type == "assistant_message_delta"
        else event.get("text")
        if event_type == "assistant_message"
        else None
    )
    if (
        event_type in {"assistant_message_delta", "assistant_message"}
        and event.get("phase") == "commentary"
        and isinstance(commentary_text, str)
        and commentary_text
    ):
        run_latency_registry.mark_commentary_after_result(run_id)
        return
    if event_type == "answer_document":
        run_latency_registry.mark(run_id, "final_answer")
        return
    if event_type in {"run_completed", "run_failed"}:
        run_latency_registry.complete(run_id)


# ---------------------------------------------------------------------------
# Ops (EQ → SQ): the WS endpoint validates pydantic, then enqueues these.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UserTurnOp:
    kind: Literal["user_turn"]
    query: str
    actor: str
    user_id: str | None
    provider: str | None
    provider_model: str | None
    provider_options: dict[str, Any] | None = None
    current_route: str | None = None
    active_ledger_id: str | None = None
    enable_web_search: bool = False
    mentions: tuple[dict[str, Any], ...] = ()
    expected_active_tip_interaction_id: str | None = None
    # Branch variants reuse the same op with a mode + target interaction.
    mode: Literal["new", "edit", "regenerate"] = "new"
    interaction_id: str | None = None
    # Server-originated turns may provide a stable run id + metadata. These
    # fields are not exposed by the public WS op schema.
    run_id: str | None = None
    received_at_ns: int | None = None
    surface: str = "agents.ws.user_turn"
    runtime_metadata: dict[str, Any] | None = None
    intent_resume: dict[str, Any] | None = None
    queue_if_busy: bool = False


@dataclass(frozen=True, slots=True)
class InterruptOp:
    kind: Literal["interrupt"]
    actor: str
    run_id: str


@dataclass(frozen=True, slots=True)
class ToolPermissionOp:
    kind: Literal["tool_permission"]
    call_id: str
    approved: bool
    actor: str
    user_id: str | None = None
    answers: dict[str, str] | None = None
    # Internal cold-recovery ops may queue behind an unrelated live turn.
    # Client-originated ops keep False to preserve the live waiter race guard.
    recovery: bool = False
    # Cold recovery already resolved this durable identity while reconciling;
    # carrying it avoids a second state scan before opening the continuation.
    run_id: str | None = None


SessionOp = UserTurnOp | InterruptOp | ToolPermissionOp


# ---------------------------------------------------------------------------
# Subscribers
# ---------------------------------------------------------------------------


# eq=False keeps identity-based __hash__ so subscribers can live in a set
# (one entry per connection, deduped by object identity).
@dataclass(slots=True, eq=False)
class SessionSubscriber:
    """A connected client. Live server messages land on ``queue``."""

    queue: asyncio.Queue[dict[str, Any]] = field(
        default_factory=lambda: asyncio.Queue(maxsize=0)
    )

    def put(self, message: dict[str, Any]) -> None:
        # Unbounded queue: a slow consumer backpressures memory, not the
        # turn loop. WS send-coroutine drains it; on disconnect the actor
        # drops the subscriber.
        self.queue.put_nowait(message)


class SessionActor:
    """Owns one chat session: submission loop + active turn + subscribers."""

    def __init__(
        self,
        session_id: str,
        *,
        owner_user_id: str,
        coordinator: TurnCoordinator,
        event_store: ChatRunEventStore,
        proposal_service: Any | None = None,
        event_listener: ChatRunEventListener | None = None,
        intent_checkpoint_store: DurableIntentCheckpointStore | None = None,
        grace_seconds: float = _DEFAULT_GRACE_SECONDS,
    ) -> None:
        self.session_id = session_id
        self.owner_user_id = owner_user_id
        self._coordinator = coordinator
        self._store = event_store
        self._proposal_service = proposal_service
        self._event_listener = event_listener
        event_memory = getattr(event_store, "_memory", None)
        self._intent_store = intent_checkpoint_store or (
            DurableIntentCheckpointStore(memory=event_memory)
            if event_memory is not None
            else NullDurableIntentCheckpointStore()
        )
        self.grace_seconds = grace_seconds

        self._op_queue: asyncio.Queue[SessionOp] = asyncio.Queue()
        self._subscribers: set[SessionSubscriber] = set()
        self._loop_task: asyncio.Task[None] | None = None
        self._reconciliation_task: asyncio.Task[None] | None = None
        self._active_turn: asyncio.Task[None] | None = None
        self._active_run_id: str | None = None
        self._deferred_turns: deque[UserTurnOp] = deque()
        self._deferred_permission_continuations: deque[ToolPermissionOp] = deque()
        self._active_permission_call_id: str | None = None
        self._continuation_recovery_task: asyncio.Task[None] | None = None
        self._intent_lease_heartbeat_task: asyncio.Task[None] | None = None
        self._active_intent_lease_id: str | None = None
        self._intent_lease_lost_run_id: str | None = None
        self._intent_cancel_requested_run_id: str | None = None
        self._pending: list[RuntimeStreamEvent] = []
        self._realtime_flush_task: asyncio.Task[None] | None = None
        self._flush_lock = asyncio.Lock()
        self._last_seq = 0
        self._next_abort_seq = 0
        self.last_active_at = time.monotonic()
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None
        self._reconciled = False

    # -- lifecycle ------------------------------------------------------

    async def ensure_started(self) -> None:
        if self._closed:
            raise SessionActorClosedError(
                f"session actor {self.session_id!r} is closed"
            )
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(
                self._submission_loop(),
                name=f"session-actor-{self.session_id}",
            )
        reconciliation = self._reconciliation_task
        if not self._reconciled:
            self._reconciled = True
            reconciliation = asyncio.create_task(
                self._reconcile_running_turns(),
                name=f"session-reconcile-{self.session_id}",
            )
            self._reconciliation_task = reconciliation
        if reconciliation is not None:
            try:
                await asyncio.shield(reconciliation)
            except BaseException:
                if self._reconciliation_task is reconciliation:
                    self._reconciliation_task = None
                    self._reconciled = False
                raise

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def has_active_turn(self) -> bool:
        return self._active_turn is not None and not self._active_turn.done()

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)

    def is_evictable(self, *, now: float | None = None) -> bool:
        if self._closed:
            return True
        if (
            self._subscribers
            or self.has_active_turn
            or (
                self._continuation_recovery_task is not None
                and not self._continuation_recovery_task.done()
            )
            or (
                self._intent_lease_heartbeat_task is not None
                and not self._intent_lease_heartbeat_task.done()
            )
        ):
            return False
        reference = now if now is not None else time.monotonic()
        return (reference - self.last_active_at) >= self.grace_seconds

    async def close(self) -> None:
        # Close the acceptance gate synchronously before scheduling cleanup.
        # Every caller then waits on the same completion task, matching Codex's
        # shared session-loop termination future.
        close_task = self._begin_close()
        if close_task is asyncio.current_task():
            return
        await asyncio.shield(close_task)

    def _begin_close(self) -> asyncio.Task[None]:
        """Synchronously close admission and return the shared drain task."""

        self._closed = True
        close_task = self._close_task
        if close_task is None:
            close_task = asyncio.create_task(
                self._close_impl(),
                name=f"session-close-{self.session_id}",
            )
            self._close_task = close_task
        return close_task

    async def _close_impl(self) -> None:
        current = asyncio.current_task()
        tracked = {
            task
            for task in (
                self._realtime_flush_task,
                self._active_turn,
                self._loop_task,
                self._reconciliation_task,
                self._continuation_recovery_task,
                self._intent_lease_heartbeat_task,
            )
            if task is not None and task is not current and not task.done()
        }
        for task in tracked:
            task.cancel()

        pending_tasks: set[asyncio.Task[Any]] = set()
        if tracked:
            done, pending = await asyncio.wait(
                tracked,
                timeout=_CLOSE_TASK_DRAIN_TIMEOUT_SECONDS,
            )
            pending_tasks = set(pending)
            for task in done:
                try:
                    task.result()
                except asyncio.CancelledError:
                    pass
                except Exception as exc:
                    logger.warning(
                        "session_actor_close_task_failed",
                        session_id=self.session_id,
                        task=task.get_name(),
                        error=str(exc),
                    )
            for task in pending_tasks:
                task.cancel()

        # A cancellation handler can requeue an in-flight realtime batch. Flush
        # only after every cooperative producer has stopped, so terminal order
        # cannot be inverted during shutdown.
        flush_error: BaseException | None = None
        if self._pending:
            try:
                await asyncio.wait_for(
                    self._flush(self._pending[0].run_id),
                    timeout=_CLOSE_FLUSH_TIMEOUT_SECONDS,
                )
            except Exception as exc:
                flush_error = exc

        self._deferred_turns.clear()
        self._deferred_permission_continuations.clear()
        while True:
            try:
                self._op_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        self._subscribers.clear()
        for attribute in (
            "_realtime_flush_task",
            "_active_turn",
            "_loop_task",
            "_reconciliation_task",
            "_continuation_recovery_task",
            "_intent_lease_heartbeat_task",
        ):
            task = getattr(self, attribute)
            if task is not None and task.done():
                setattr(self, attribute, None)

        if pending_tasks:
            names = sorted(task.get_name() for task in pending_tasks)
            logger.error(
                "session_actor_close_timeout",
                session_id=self.session_id,
                tasks=names,
            )
            raise SessionActorCloseError(
                f"session actor {self.session_id!r} did not stop tasks: {names}"
            )
        if flush_error is not None:
            raise SessionActorCloseError(
                f"session actor {self.session_id!r} final flush failed"
            ) from flush_error

    # -- subscribers ----------------------------------------------------

    def attach(self, *, actor: str) -> SessionSubscriber:
        if self._closed:
            raise SessionActorClosedError(
                f"session actor {self.session_id!r} is closed"
            )
        self._assert_actor(actor)
        subscriber = SessionSubscriber()
        self._subscribers.add(subscriber)
        self.last_active_at = time.monotonic()
        return subscriber

    def detach(self, subscriber: SessionSubscriber) -> None:
        self._subscribers.discard(subscriber)
        self.last_active_at = time.monotonic()

    def _assert_actor(self, actor: str) -> None:
        if actor != self.owner_user_id:
            raise PermissionError("Session actor owner mismatch")

    async def fetch_replay(
        self, *, after_seq: int = 0, user_id: str | None = None
    ) -> list[Any]:
        """Return persisted events with ``global_seq > after_seq``, ordered.

        The WS endpoint sends these directly (ahead of the live-tail queue)
        and dedups subsequent live events by ``global_seq`` to keep ordering
        correct even if a turn fans out concurrently during replay.

        VES-168 active-chain filter: when the session has an
        ``active_tip_interaction_id`` we replay only the runs on the active
        branch (``run_id == interaction_id``) **plus** any run that has not
        reached a terminal event (``running_run_ids`` — the in-flight turn and
        not-yet-persisted "orphan" runs) plus the current ``_active_run_id``.
        Aborted/interrupted runs carry a synthetic ``run_failed`` terminal, so
        they are excluded — discarded edit/regenerate siblings never reappear.
        When there is no active tip we replay unfiltered (cold session / first
        turn), matching the ``retrieve_session_history`` fallback.
        """
        allowed = await self._allowed_replay_run_ids(user_id=user_id)
        return await self._store.read_session_transcript(
            self.session_id,
            after_seq=after_seq,
            run_ids=allowed,
            user_id=user_id or self.owner_user_id,
        )

    async def _allowed_replay_run_ids(self, *, user_id: str | None) -> set[str] | None:
        """Compute the active-chain plus in-flight run whitelist (or None)."""
        try:
            active_chain = await self._memory.get_active_chain_interaction_ids(
                self.session_id,
                user_id=user_id,
            )
        except Exception as exc:
            # Degrade safe: an unfiltered replay is correct-but-noisy; never
            # blank the transcript because the chain query failed.
            logger.warning(
                "session_actor_active_chain_failed",
                session_id=self.session_id,
                error=str(exc),
            )
            return None
        if active_chain is None:
            return None
        allowed = set(active_chain)
        try:
            allowed.update(
                await self._store.running_run_ids(
                    self.session_id,
                    user_id=user_id or self.owner_user_id,
                )
            )
        except Exception as exc:
            logger.warning(
                "session_actor_running_runs_failed",
                session_id=self.session_id,
                error=str(exc),
            )
        if self._active_run_id is not None:
            allowed.add(self._active_run_id)
        return allowed

    @property
    def _memory(self) -> Any:
        return self._store._memory

    # -- op submission --------------------------------------------------

    def submit(self, op: SessionOp) -> None:
        if self._closed:
            raise SessionActorClosedError(
                f"session actor {self.session_id!r} is closed"
            )
        actor = getattr(op, "actor", None)
        if isinstance(actor, str):
            self._assert_actor(actor)
        self.last_active_at = time.monotonic()
        self._op_queue.put_nowait(op)

    async def _submission_loop(self) -> None:
        while not self._closed:
            try:
                op = await self._op_queue.get()
            except asyncio.CancelledError:
                break
            try:
                await self._dispatch(op)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(
                    "session_actor_op_failed",
                    session_id=self.session_id,
                    op=getattr(op, "kind", "unknown"),
                    error=str(exc),
                )

    async def _dispatch(self, op: SessionOp) -> None:
        if self._closed:
            return
        if isinstance(op, UserTurnOp):
            await self._start_turn(op)
        elif isinstance(op, InterruptOp):
            self._assert_actor(op.actor)
            await self._interrupt(op.run_id)
        elif isinstance(op, ToolPermissionOp):
            await self._resolve_tool_permission(op)

    # -- turn execution -------------------------------------------------

    async def _start_turn(self, op: UserTurnOp) -> None:
        if self._closed:
            return
        if op.run_id is None:
            op = replace(op, run_id=str(uuid4()))
        if self.has_active_turn:
            if op.queue_if_busy and not any(
                pending.run_id == op.run_id for pending in self._deferred_turns
            ):
                self._deferred_turns.append(op)
                logger.info(
                    "session_actor_turn_deferred",
                    session_id=self.session_id,
                    run_id=op.run_id,
                )
                return
            logger.info(
                "session_actor_turn_rejected_active",
                session_id=self.session_id,
                run_id=op.run_id,
            )
            if op.run_id is not None:
                await self._emit_rejected(op.run_id, reason="active_turn")
            return
        runtime_metadata = dict(op.runtime_metadata or {})
        resume_lease = (
            op.intent_resume.get("lease_id")
            if isinstance(op.intent_resume, dict)
            else None
        )
        lease_id = (
            resume_lease
            if isinstance(resume_lease, str) and resume_lease
            else runtime_metadata.get("intent_lease_id")
        )
        if not isinstance(lease_id, str) or not lease_id:
            lease_id = str(uuid4())
        runtime_metadata.update(
            {
                "intent_lease_id": lease_id,
                "intent_mode": op.mode,
                "intent_interaction_id": op.interaction_id,
                "intent_expected_active_tip_interaction_id": (
                    op.expected_active_tip_interaction_id
                ),
            }
        )
        try:
            runtime_metadata = await self._admission_runtime_metadata(
                op,
                runtime_metadata,
            )
        except Exception as exc:
            logger.warning(
                "session_actor_turn_admission_context_failed",
                session_id=self.session_id,
                run_id=op.run_id,
                error=str(exc),
            )
            if op.run_id is not None:
                await self._emit_failed(op.run_id, message=str(exc))
            return
        op = replace(op, runtime_metadata=runtime_metadata)
        if op.run_id is not None and op.intent_resume is None:
            admitted = await self._intent_store.admit(
                IntentFrontierCheckpoint(
                    phase="admitted",
                    run_id=op.run_id,
                    session_id=self.session_id,
                    user_id=op.user_id or self.owner_user_id,
                    actor=op.actor,
                    query=op.query,
                    provider=op.provider or "auto",
                    provider_model=op.provider_model or "auto",
                    provider_options=op.provider_options,
                    runtime_metadata=runtime_metadata,
                    frontier_index=0,
                ),
                lease_id=lease_id,
            )
            if not admitted:
                logger.info(
                    "session_actor_turn_rejected_durable_admission",
                    session_id=self.session_id,
                    run_id=op.run_id,
                )
                await self._emit_rejected(op.run_id, reason="durable_intent_active")
                return
        self._active_turn = asyncio.create_task(
            self._run_turn(op),
            name=f"session-turn-{self.session_id}",
        )

    async def _admission_runtime_metadata(
        self,
        op: UserTurnOp,
        runtime_metadata: dict[str, Any],
    ) -> dict[str, Any]:
        if op.run_id is None:
            raise ValueError("Turn admission requires a stable run identity")
        if op.intent_resume is not None:
            TurnContextSnapshot.from_resume_snapshot(
                run_id=op.run_id,
                query=op.query,
                provider=op.provider or "glm",
                provider_model=op.provider_model,
                session_id=self.session_id,
                actor=op.actor,
                user_id=op.user_id,
                intent_resume=op.intent_resume,
                extra_metadata=runtime_metadata,
            )
            return runtime_metadata

        from vestry.application.services.profiles import ProfileService

        actor_timezone = await ProfileService().get_timezone(
            op.user_id or self.owner_user_id
        )
        return TurnContextSnapshot.from_chat_stream(
            run_id=op.run_id,
            query=op.query,
            provider=op.provider or "glm",
            provider_model=op.provider_model,
            provider_options=op.provider_options,
            session_id=self.session_id,
            actor=op.actor,
            user_id=op.user_id,
            timezone=actor_timezone,
            current_route=op.current_route,
            active_ledger_id=op.active_ledger_id,
            enable_web_search=op.enable_web_search,
            mentions=op.mentions,
            surface=op.surface,
            extra_metadata=runtime_metadata,
        ).to_resume_snapshot()

    async def _run_turn(self, op: UserTurnOp) -> None:
        run_id: str | None = op.run_id
        raw_intent_lease_id = (op.runtime_metadata or {}).get("intent_lease_id")
        intent_lease_id = (
            raw_intent_lease_id
            if isinstance(raw_intent_lease_id, str) and raw_intent_lease_id
            else None
        )
        if run_id is not None:
            latency_attributes = {
                **(op.runtime_metadata or {}),
                "surface": op.surface,
                "provider": op.provider,
                "model": op.provider_model,
            }
            if op.received_at_ns is not None:
                run_latency_registry.start(
                    run_id,
                    milestone="ws_received",
                    at_ns=op.received_at_ns,
                    **latency_attributes,
                )
            run_latency_registry.start(
                run_id,
                milestone="actor_dequeued",
                **latency_attributes,
            )
        turn_seq = await self._next_seq_for_run(run_id) if run_id is not None else 0
        self._next_abort_seq = turn_seq
        turn_events: list[RuntimeStreamEvent] = []
        terminal_intent_action: str | None = None
        self._active_run_id = run_id
        if run_id is not None and intent_lease_id is not None:
            self._start_intent_lease_heartbeat(
                run_id=run_id,
                lease_id=intent_lease_id,
            )
        try:
            from vestry.agents.ledger import proposal_runtime_context

            runtime_metadata = op.runtime_metadata or {}
            if (
                runtime_metadata.get("turn_resume_schema_version")
                != TURN_RESUME_SCHEMA_VERSION
            ):
                raise ValueError("turn execution requires admitted runtime context")
            actor_tz = str(runtime_metadata["timezone"])
            business_date = str(runtime_metadata["business_date"])
            with (
                actor_timezone_scope(actor_tz),
                proposal_runtime_context(
                    session_id=self.session_id,
                    actor=op.actor,
                ),
            ):
                async for event in self._open_turn_stream(
                    op,
                    actor_timezone=actor_tz,
                    business_date=business_date,
                    sequence_start=turn_seq,
                ):
                    if run_id is None:
                        run_id = event.run_id
                    elif event.run_id != run_id:
                        raise SessionEventSequenceInvariantError(
                            "Vestry Loop changed run identity: "
                            f"expected {run_id!r}, received {event.run_id!r}"
                        )
                    # Whitelist source for active-chain replay filtering: the
                    # in-flight run must never be dropped by the active_tip
                    # filter while it is still streaming (it has no
                    # ``rag_conversations`` row until persist). Idempotent —
                    # same value every iteration.
                    self._active_run_id = run_id
                    turn_seq = self._advance_event_sequence(
                        event,
                        expected=turn_seq,
                    )
                    self._next_abort_seq = turn_seq
                    if event.event in _TRANSIENT_EVENT_NAMES:
                        self._broadcast_transient(event)
                        continue
                    turn_events.append(event)
                    # A successful terminal is the commit marker for the typed
                    # transcript.  Persist both in one store transaction before
                    # subscribers can observe ``run_completed``.
                    if isinstance(event, RunCompletedEvent):
                        await self._commit_terminal(
                            run_id=run_id,
                            query=op.query,
                            events=turn_events,
                            terminal=event,
                        )
                        terminal_intent_action = "complete"
                    elif isinstance(event, RunFailedEvent):
                        # A Vestry Loop failure is already a durable terminal,
                        # not an exception that reaches the outer handler.
                        # Persist it first, then retire the private frontier so
                        # a dead run cannot retain a claimed lease until the
                        # next process reconciliation.
                        await self._commit_terminal(
                            run_id=run_id,
                            query=op.query,
                            events=turn_events,
                            terminal=event,
                        )
                        terminal_intent_action = "abandon"
                    else:
                        await self._enqueue_event(event)
                await self._flush(run_id)
                # Exhausting the coordinator generator is part of the commit:
                # it persists ``rag_conversations`` after yielding the terminal.
                # Retiring the intent before that point lets its heartbeat see
                # a missing lease, cancel this task, and strand a completed run
                # without its interaction row.
                if terminal_intent_action is not None and run_id is not None:
                    if (
                        terminal_intent_action == "complete"
                        and not await self._ensure_completed_interaction_persisted(
                            run_id
                        )
                    ):
                        raise _InteractionPersistencePending(
                            "Completed interaction persistence is pending"
                        )
                    await self._stop_intent_lease_heartbeat_and_wait()
                    if terminal_intent_action == "complete":
                        await self._complete_intent_checkpoint(
                            run_id=run_id,
                            lease_id=intent_lease_id,
                        )
                    else:
                        await self._abandon_intent_checkpoint(
                            run_id=run_id,
                            lease_id=intent_lease_id,
                        )
        except asyncio.CancelledError:
            if run_id is not None:
                await self._flush(run_id)
                preserve_pending = self._intent_lease_lost_run_id == run_id
                cancel_requested = self._intent_cancel_requested_run_id == run_id
                if self._closed:
                    try:
                        preserve_pending = await self._has_unresolved_tool_permission(
                            run_id
                        )
                    except Exception as exc:
                        logger.warning(
                            "session_actor_shutdown_permission_check_failed",
                            session_id=self.session_id,
                            run_id=run_id,
                            error=str(exc),
                        )
                    if not preserve_pending:
                        try:
                            preserve_pending = await self._intent_store.exists_active(
                                user_id=self.owner_user_id,
                                session_id=self.session_id,
                                run_id=run_id,
                            )
                            if preserve_pending and intent_lease_id is not None:
                                await self._intent_store.release(
                                    user_id=self.owner_user_id,
                                    session_id=self.session_id,
                                    run_id=run_id,
                                    lease_id=intent_lease_id,
                                )
                        except Exception as exc:
                            logger.warning(
                                "session_actor_shutdown_intent_check_failed",
                                session_id=self.session_id,
                                run_id=run_id,
                                error=str(exc),
                            )
                if cancel_requested:
                    abandoned = await self._abandon_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    if intent_lease_id is None or abandoned:
                        await self._emit_aborted(run_id, reason="interrupted")
                elif not preserve_pending:
                    await self._abandon_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    await self._emit_aborted(run_id, reason="interrupted")
                elif not self._closed:
                    self._schedule_continuation_recovery(0.05)
            raise
        except Exception as exc:
            logger.warning(
                "session_actor_turn_failed",
                session_id=self.session_id,
                error=str(exc),
            )
            if run_id is not None:
                await self._flush(run_id)
                if isinstance(exc, ChatRunEventInvariantError):
                    await self._abandon_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    raise
                if is_retryable_intent_failure(exc) and intent_lease_id is not None:
                    released = await self._release_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    logger.warning(
                        "session_actor_turn_recovery_scheduled",
                        session_id=self.session_id,
                        run_id=run_id,
                        lease_released=released,
                        error=str(exc),
                    )
                    self._schedule_continuation_recovery(0.05)
                else:
                    await self._abandon_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    await self._emit_failed(run_id, message=str(exc))
        finally:
            self._stop_intent_lease_heartbeat()
            if self._intent_lease_lost_run_id == run_id:
                self._intent_lease_lost_run_id = None
            if self._intent_cancel_requested_run_id == run_id:
                self._intent_cancel_requested_run_id = None
            if run_id is not None:
                run_latency_registry.abandon(
                    run_id,
                    reason="turn_cleanup_without_terminal",
                )
                run_usage_registry.discard(run_id)
            self._active_turn = None
            self._active_run_id = None
            self.last_active_at = time.monotonic()
            if self._deferred_permission_continuations and not self._closed:
                self._start_tool_permission_continuation(
                    self._deferred_permission_continuations.popleft()
                )
            elif self._deferred_turns and not self._closed:
                await self._start_turn(self._deferred_turns.popleft())

    def _open_turn_stream(
        self,
        op: UserTurnOp,
        *,
        actor_timezone: str | None = None,
        business_date: str | None = None,
        sequence_start: int,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        common = {
            "provider": op.provider,
            "provider_model": op.provider_model,
            "provider_options": op.provider_options,
            "actor": op.actor,
            "user_id": op.user_id,
            "current_route": op.current_route,
            "active_ledger_id": op.active_ledger_id,
            "enable_web_search": op.enable_web_search,
            "_run_id": op.run_id,
            "_runtime_metadata": op.runtime_metadata,
            "_preparation_started_at_ns": op.received_at_ns,
            "_actor_timezone": actor_timezone,
            "_business_date": business_date,
            "_sequence_start": sequence_start,
        }
        if op.intent_resume is not None:
            return self._coordinator.stream(
                query=op.query,
                session_id=self.session_id,
                mentions=[dict(m) for m in op.mentions],
                expected_active_tip_interaction_id=None,
                _surface=op.surface,
                _intent_resume=op.intent_resume,
                **common,
            )
        if op.mode == "edit" and op.interaction_id:
            return self._coordinator.stream_edit(
                session_id=self.session_id,
                interaction_id=op.interaction_id,
                query=op.query,
                mentions=[dict(m) for m in op.mentions],
                expected_active_tip_interaction_id=op.expected_active_tip_interaction_id,
                **common,
            )
        if op.mode == "regenerate" and op.interaction_id:
            return self._coordinator.stream_regenerate(
                session_id=self.session_id,
                interaction_id=op.interaction_id,
                query=op.query,
                mentions=[dict(m) for m in op.mentions],
                expected_active_tip_interaction_id=op.expected_active_tip_interaction_id,
                **common,
            )
        return self._coordinator.stream(
            query=op.query,
            session_id=self.session_id,
            mentions=[dict(m) for m in op.mentions],
            expected_active_tip_interaction_id=op.expected_active_tip_interaction_id,
            _surface=op.surface,
            **common,
        )

    def _completed_response_items(
        self,
        *,
        run_id: str,
        query: str,
        events: list[RuntimeStreamEvent],
    ) -> list[ModelRolloutItem]:
        completed = next(
            (
                event
                for event in reversed(events)
                if isinstance(event, RunCompletedEvent)
            ),
            None,
        )
        if completed is None:
            return []
        started = next(
            (event for event in events if isinstance(event, RunStartedEvent)),
            None,
        )
        provider_visible_query = started.input if started is not None else query
        document = completed.output.document
        if document.visibility != "user":
            return []
        text = model_visible_answer_text(document)
        if not provider_visible_query.strip() or not text:
            return []
        internal_items = [
            validate_response_item(item) for item in completed.rollout_response_items
        ]
        identity = completed.final_response_identity or {}
        response_id = identity.get("response_id")
        item_id = identity.get("item_id")
        output_index = identity.get("output_index")
        provider_turn = identity.get("provider_turn")
        return [
            response_item_from_message(
                role="user",
                content=provider_visible_query,
                run_id=run_id,
            ),
            *internal_items,
            response_item_from_message(
                role="assistant",
                content=text,
                run_id=run_id,
                response_id=(response_id if isinstance(response_id, str) else None),
                phase="final_answer",
                item_id=(item_id if isinstance(item_id, str) else None),
                output_index=(output_index if isinstance(output_index, int) else None),
                provider_turn=(
                    provider_turn if isinstance(provider_turn, int) else None
                ),
            ),
        ]

    async def _commit_terminal(
        self,
        *,
        run_id: str,
        query: str,
        events: list[RuntimeStreamEvent],
        terminal: RunCompletedEvent | RunFailedEvent,
    ) -> None:
        await self._flush(run_id)
        items: list[ModelRolloutItem] = []
        if isinstance(terminal, RunCompletedEvent):
            provider_visible_query = await self._provider_visible_query(
                run_id=run_id,
                fallback=query,
                events=events,
            )
            items = self._completed_response_items(
                run_id=run_id,
                query=provider_visible_query,
                events=events,
            )
        records = await self._store.commit_terminal(
            run_id=run_id,
            session_id=self.session_id,
            user_id=self.owner_user_id,
            items=items,
            terminal=terminal,
        )
        await self._deliver_records(records)

    async def _provider_visible_query(
        self,
        *,
        run_id: str,
        fallback: str,
        events: list[RuntimeStreamEvent],
    ) -> str:
        current_start = next(
            (event for event in events if isinstance(event, RunStartedEvent)),
            None,
        )
        if current_start is not None and current_start.input.strip():
            return current_start.input
        # Permission and durable-intent continuations resume the existing run
        # without publishing another RunStarted. Recover the provider-visible
        # user input from the canonical event log before building rollout
        # items; synthetic continuation labels must never enter model history.
        records = await self._store.list_events(
            run_id=run_id,
            user_id=self.owner_user_id,
        )
        for record in records:
            if record.event.get("event") != "run_started":
                continue
            original_input = record.event.get("input")
            if isinstance(original_input, str) and original_input.strip():
                return original_input
        return fallback

    async def _interrupt(self, run_id: str) -> None:
        """Request cancellation for one exact run without stealing ownership."""

        if not run_id.strip():
            return
        try:
            with ledger_owner_scope(self.owner_user_id):
                if await self._has_terminal_event(run_id):
                    return
                status = await self._intent_store.request_cancellation(
                    user_id=self.owner_user_id,
                    session_id=self.session_id,
                    run_id=run_id,
                )
                if status is None:
                    return

                turn = self._active_turn
                if (
                    status == "claimed"
                    and self._active_run_id == run_id
                    and turn is not None
                    and not turn.done()
                ):
                    # The heartbeat cancels only after any executing tool has
                    # committed its durable result. Check once immediately to
                    # keep Stop responsive at provider-only safe points.
                    lease_id = self._active_intent_lease_id
                    if lease_id is not None and await (
                        self._intent_store.cancellation_ready(
                            user_id=self.owner_user_id,
                            session_id=self.session_id,
                            run_id=run_id,
                            lease_id=lease_id,
                        )
                    ):
                        self._intent_cancel_requested_run_id = run_id
                        turn.cancel()
                        with contextlib.suppress(asyncio.CancelledError, Exception):
                            await turn
                elif status == "active" and await (
                    self._intent_store.abandon_unclaimed_cancellation(
                        user_id=self.owner_user_id,
                        session_id=self.session_id,
                        run_id=run_id,
                    )
                ):
                    self._next_abort_seq = await self._next_seq_for_run(run_id)
                    await self._emit_aborted(run_id, reason="interrupted")
                await self._repair_interrupted_tool_permissions((run_id,))
        except Exception as exc:
            logger.warning(
                "session_actor_interrupt_failed",
                session_id=self.session_id,
                run_id=run_id,
                error=str(exc),
            )

    async def _repair_interrupted_tool_permissions(
        self,
        run_ids: tuple[str, ...],
    ) -> None:
        if not run_ids:
            return
        list_states = getattr(
            self._coordinator,
            "list_tool_continuation_states",
            None,
        )
        repair_permission = getattr(
            self._coordinator,
            "repair_completed_tool_permission_continuation",
            None,
        )
        if not callable(list_states) or not callable(repair_permission):
            return
        try:
            durable_states = await list_states(
                session_id=self.session_id,
                user_id=self.owner_user_id,
            )
        except Exception as exc:
            logger.warning(
                "session_actor_interrupt_permission_list_failed",
                session_id=self.session_id,
                error=str(exc),
            )
            return
        interrupted_run_ids = frozenset(run_ids)
        for state in durable_states:
            if state.run_id not in interrupted_run_ids:
                continue
            with contextlib.suppress(Exception):
                await repair_permission(
                    session_id=self.session_id,
                    call_id=state.call_id,
                    actor=self.owner_user_id,
                    user_id=self.owner_user_id,
                )

    async def _resolve_tool_permission(self, op: ToolPermissionOp) -> None:
        # Fast path: when the original turn is still alive, notify the
        # in-process waiter and let that stream continue. If the user
        # interrupted/refreshed after the permission request, the waiter is
        # gone; fall back to a detached continuation built from the persisted
        # pending permission snapshot.
        try:
            result = await self._coordinator.resolve_tool_permission(
                session_id=self.session_id,
                call_id=op.call_id,
                approved=op.approved,
                actor=op.actor,
                user_id=op.user_id,
                answers=op.answers,
            )
            if result.get("status") == "continuation_required":
                self._start_tool_permission_continuation(op)
        except KeyError:
            logger.info(
                "session_actor_permission_missing",
                session_id=self.session_id,
                call_id=op.call_id,
            )
        except Exception as exc:
            logger.warning(
                "session_actor_permission_resolve_failed",
                session_id=self.session_id,
                call_id=op.call_id,
                error=str(exc),
            )

    def _start_tool_permission_continuation(self, op: ToolPermissionOp) -> None:
        if self._closed:
            return
        if self.has_active_turn:
            # A normal turn may be in the narrow publish-before-wait window.
            # Its durable decision is already latched and the live loop will
            # consume it; queuing a detached replay here would execute the same
            # approved call twice after the live turn exits.  Only chain behind
            # an already-detached continuation (cold recovery / another
            # decided blocker).
            if self._active_permission_call_id is None and not op.recovery:
                logger.info(
                    "session_actor_permission_continuation_rejected_live_turn",
                    session_id=self.session_id,
                    call_id=op.call_id,
                )
                return
            already_scheduled = self._active_permission_call_id == op.call_id or any(
                pending.call_id == op.call_id
                for pending in self._deferred_permission_continuations
            )
            if not already_scheduled:
                self._deferred_permission_continuations.append(op)
            logger.info(
                "session_actor_permission_continuation_deferred",
                session_id=self.session_id,
                call_id=op.call_id,
                duplicate=already_scheduled,
            )
            return
        self._active_permission_call_id = op.call_id
        self._active_turn = asyncio.create_task(
            self._run_tool_permission_continuation(op),
            name=f"session-permission-continuation-{self.session_id}",
        )

    async def _run_tool_permission_continuation(self, op: ToolPermissionOp) -> None:
        run_id: str | None = None
        intent_lease_id: str | None = None
        turn_seq = 0
        self._next_abort_seq = 0
        turn_events: list[RuntimeStreamEvent] = []
        stream: AsyncGenerator[RuntimeStreamEvent, None] | None = None
        terminal_intent_action: Literal["complete", "release", "abandon"] | None = (
            None
        )
        next_permission_pending = False
        from vestry.agents.ledger import proposal_runtime_context
        from vestry.application.services.profiles import ProfileService

        owner_id = op.user_id or self.owner_user_id
        actor_tz = await ProfileService().get_timezone(owner_id)
        try:
            claim_continuation = getattr(
                self._coordinator,
                "claim_tool_permission_continuation",
                None,
            )
            if not callable(claim_continuation):
                raise RuntimeError(
                    "Detached tool permission execution requires a durable claim"
                )
            continuation_claim = await claim_continuation(
                session_id=self.session_id,
                call_id=op.call_id,
                actor=op.actor,
                user_id=owner_id,
            )
            if continuation_claim is None:
                logger.info(
                    "session_actor_permission_continuation_claim_lost",
                    session_id=self.session_id,
                    call_id=op.call_id,
                )
                return
            run_id = continuation_claim.run_id
            intent_lease_id = continuation_claim.lease_id
            if op.run_id is not None and op.run_id != run_id:
                raise RuntimeError(
                    "Claimed tool continuation belongs to a different run"
                )
            intent_claim = await self._intent_store.claim_for_tool_continuation(
                user_id=owner_id,
                session_id=self.session_id,
                run_id=run_id,
                call_id=op.call_id,
                continuation_lease_id=intent_lease_id,
            )
            if intent_claim is None:
                active_intent = await self._intent_store.exists_active(
                    user_id=owner_id,
                    session_id=self.session_id,
                    run_id=run_id,
                )
                if active_intent:
                    raise DurableIntentLeaseLost(
                        "Tool continuation lost ownership before intent takeover"
                    )
                repair = getattr(
                    self._coordinator,
                    "repair_completed_tool_permission_continuation",
                    None,
                )
                if callable(repair):
                    await repair(
                        session_id=self.session_id,
                        call_id=op.call_id,
                        actor=op.actor,
                        user_id=owner_id,
                    )
                if await self._has_terminal_event(run_id):
                    return
                raise RuntimeError(
                    "Tool continuation has no active durable intent checkpoint"
                )
            self._start_intent_lease_heartbeat(
                run_id=run_id,
                lease_id=intent_lease_id,
                continuation_call_id=op.call_id,
            )
            turn_seq = await self._next_seq_for_run(run_id)
            self._next_abort_seq = turn_seq
            self._active_run_id = run_id
            with (
                ledger_owner_scope(owner_id),
                actor_timezone_scope(actor_tz),
                proposal_runtime_context(
                    session_id=self.session_id,
                    actor=op.actor,
                ),
            ):
                stream = self._coordinator.resolve_tool_permission_stream(
                    session_id=self.session_id,
                    call_id=op.call_id,
                    approved=op.approved,
                    actor=op.actor,
                    user_id=op.user_id,
                    answers=op.answers,
                    _intent_lease_id=intent_lease_id,
                    _sequence_start=turn_seq,
                )
                try:
                    async for event in stream:
                        if event.run_id != run_id:
                            raise SessionEventSequenceInvariantError(
                                "Vestry Loop permission continuation changed run "
                                f"identity: expected {run_id!r}, "
                                f"received {event.run_id!r}"
                            )
                        turn_seq = self._advance_event_sequence(
                            event,
                            expected=turn_seq,
                        )
                        self._next_abort_seq = turn_seq
                        if event.event in _TRANSIENT_EVENT_NAMES:
                            self._broadcast_transient(event)
                            continue
                        turn_events.append(event)
                        if isinstance(event, RunCompletedEvent):
                            await self._commit_terminal(
                                run_id=run_id,
                                query="Tool permission resolved.",
                                events=turn_events,
                                terminal=event,
                            )
                            terminal_intent_action = "complete"
                        elif isinstance(event, RunFailedEvent):
                            await self._commit_terminal(
                                run_id=run_id,
                                query="Tool permission resolved.",
                                events=turn_events,
                                terminal=event,
                            )
                            # Every publicly committed RunFailed is an immutable
                            # terminal, irrespective of the client-facing
                            # retryable hint. Same-run recovery is valid only
                            # before a terminal is published.
                            terminal_intent_action = "abandon"
                        else:
                            if isinstance(event, ToolPermissionRequestEvent):
                                next_permission_pending = True
                            await self._enqueue_event(event)
                finally:
                    await stream.aclose()
                await self._flush(run_id)
            if terminal_intent_action == "complete" and not (
                await self._ensure_completed_interaction_persisted(run_id)
            ):
                raise _InteractionPersistencePending(
                    "Completed interaction persistence is pending"
                )
            await self._stop_intent_lease_heartbeat_and_wait()
            if terminal_intent_action == "complete":
                await self._complete_intent_checkpoint(
                    run_id=run_id,
                    lease_id=intent_lease_id,
                )
            elif terminal_intent_action == "abandon":
                await self._abandon_intent_checkpoint(
                    run_id=run_id,
                    lease_id=intent_lease_id,
                )
            else:
                await self._release_intent_checkpoint(
                    run_id=run_id,
                    lease_id=intent_lease_id,
                )
                if not next_permission_pending:
                    self._schedule_continuation_recovery(0.05)
        except asyncio.CancelledError:
            if run_id is not None:
                await self._flush(run_id)
                await self._stop_intent_lease_heartbeat_and_wait()
                cancel_requested = self._intent_cancel_requested_run_id == run_id
                if cancel_requested:
                    abandoned = await self._abandon_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    await self._release_tool_permission_continuation_claim(
                        op,
                        user_id=owner_id,
                    )
                    if intent_lease_id is None or abandoned:
                        await self._emit_aborted(run_id, reason="interrupted")
                elif intent_lease_id is not None:
                    await self._release_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    await self._release_tool_permission_continuation_claim(
                        op,
                        user_id=owner_id,
                    )
                    if not self._closed:
                        self._schedule_continuation_recovery(0.05)
            raise
        except Exception as exc:
            logger.warning(
                "session_actor_permission_continuation_failed",
                session_id=self.session_id,
                call_id=op.call_id,
                error=str(exc),
            )
            if run_id is not None:
                await self._flush(run_id)
                await self._stop_intent_lease_heartbeat_and_wait()
                if isinstance(exc, ChatRunEventInvariantError):
                    await self._abandon_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    raise
                if (
                    is_retryable_intent_failure(exc)
                    and intent_lease_id is not None
                ):
                    await self._release_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    await self._release_tool_permission_continuation_claim(
                        op,
                        user_id=owner_id,
                    )
                    self._schedule_continuation_recovery(0.05)
                else:
                    await self._abandon_intent_checkpoint(
                        run_id=run_id,
                        lease_id=intent_lease_id,
                    )
                    await self._emit_failed(run_id, message=str(exc))
                    repair = getattr(
                        self._coordinator,
                        "repair_completed_tool_permission_continuation",
                        None,
                    )
                    if callable(repair):
                        with contextlib.suppress(Exception):
                            await repair(
                                session_id=self.session_id,
                                call_id=op.call_id,
                                actor=op.actor,
                                user_id=owner_id,
                            )
        finally:
            self._stop_intent_lease_heartbeat()
            if self._intent_lease_lost_run_id == run_id:
                self._intent_lease_lost_run_id = None
            if self._intent_cancel_requested_run_id == run_id:
                self._intent_cancel_requested_run_id = None
            if run_id is not None:
                run_latency_registry.abandon(
                    run_id,
                    reason="continuation_cleanup_without_terminal",
                )
                run_usage_registry.discard(run_id)
            self._active_turn = None
            self._active_run_id = None
            self._active_permission_call_id = None
            self.last_active_at = time.monotonic()
            if self._deferred_permission_continuations and not self._closed:
                self._start_tool_permission_continuation(
                    self._deferred_permission_continuations.popleft()
                )
            elif self._deferred_turns and not self._closed:
                await self._start_turn(self._deferred_turns.popleft())

    async def _release_tool_permission_continuation_claim(
        self,
        op: ToolPermissionOp,
        *,
        user_id: str,
    ) -> None:
        release = getattr(
            self._coordinator,
            "release_tool_permission_continuation",
            None,
        )
        if not callable(release):
            return
        try:
            await release(
                session_id=self.session_id,
                call_id=op.call_id,
                actor=op.actor,
                user_id=user_id,
            )
        except Exception as exc:
            logger.info(
                "session_actor_permission_continuation_release_skipped",
                session_id=self.session_id,
                call_id=op.call_id,
                error=str(exc),
            )

    # -- event persistence + fan-out ------------------------------------

    async def _enqueue_event(self, event: RuntimeStreamEvent) -> None:
        is_realtime_persisted = event.event in _REALTIME_PERSISTED_EVENT_NAMES
        if is_realtime_persisted:
            # The UI path is intentionally independent from append_batch.
            # Persisted fan-out follows later with a global cursor; the client
            # dedupes it by window_id/chunk_seq while advancing replay state.
            self._broadcast_transient(event)
        self._pending.append(event)
        if is_realtime_persisted:
            if len(self._pending) >= _REALTIME_PERSIST_BATCH_LIMIT:
                await self._flush(event.run_id)
            else:
                self._schedule_realtime_flush(event.run_id)
            return
        # Structural state remains persist-before-deliver and also drains any
        # earlier reasoning batch, preserving replay order.
        await self._flush(event.run_id)

    def _schedule_realtime_flush(self, run_id: str) -> None:
        if self._closed:
            return
        task = self._realtime_flush_task
        if task is not None and not task.done():
            return

        async def _flush_after_window() -> None:
            try:
                await asyncio.sleep(_REALTIME_PERSIST_INTERVAL_SECONDS)
                if self._realtime_flush_task is asyncio.current_task():
                    self._realtime_flush_task = None
                await self._flush(run_id)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "session_actor_realtime_flush_failed",
                    session_id=self.session_id,
                    run_id=run_id,
                    error=str(exc),
                )
            finally:
                if self._realtime_flush_task is asyncio.current_task():
                    self._realtime_flush_task = None

        self._realtime_flush_task = asyncio.create_task(
            _flush_after_window(),
            name=f"session-reasoning-flush-{self.session_id}",
        )

    async def _flush(self, run_id: str | None) -> None:
        if run_id is None:
            return
        await self._stop_realtime_flush_and_wait()
        async with self._flush_lock:
            if not self._pending:
                return
            events = self._pending
            self._pending = []
            try:
                records = await self._store.append_batch(
                    run_id=run_id,
                    session_id=self.session_id,
                    user_id=self.owner_user_id,
                    events=events,
                )
            except BaseException:
                # Background persistence must be retryable by the next timer,
                # structural event, or shutdown flush.
                self._pending = [*events, *self._pending]
                raise
            await self._deliver_records(records)

    async def _stop_realtime_flush_and_wait(self) -> None:
        """Cancel and join the timer before another caller owns its batch."""

        task = self._realtime_flush_task
        if task is None:
            return
        current = asyncio.current_task()
        if task is current:
            self._realtime_flush_task = None
            return
        self._realtime_flush_task = None
        if not task.done():
            task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _deliver_records(self, records: list[ChatRunEventRecord]) -> None:
        for record in records:
            self._last_seq = max(self._last_seq, record.global_seq)
            if record.item_kind != ITEM_KIND_EMITTED_EVENT:
                continue
            _record_persisted_latency_milestone(record)
            if self._event_listener is not None:
                try:
                    await self._event_listener(record)
                except Exception as exc:
                    logger.warning(
                        "session_actor_event_listener_failed",
                        session_id=self.session_id,
                        run_id=record.run_id,
                        error=str(exc),
                    )
            self._broadcast(
                {"type": "event", "seq": record.global_seq, "data": record.event}
            )

    def _broadcast(self, message: dict[str, Any]) -> None:
        for subscriber in tuple(self._subscribers):
            try:
                subscriber.put(message)
            except Exception:
                self._subscribers.discard(subscriber)

    def _broadcast_transient(self, event: RuntimeStreamEvent) -> None:
        """Fan out cursor-free realtime state.

        Answer previews remain live-only; reasoning receives a durable copy
        with a global cursor after the timed persistence batch.
        """

        if event.event == "answer_preview_delta":
            run_latency_registry.mark(event.run_id, "preview_broadcast")
        self._broadcast(
            {
                "type": "transient_event",
                "data": event.model_dump(mode="json", exclude_none=True),
            }
        )

    async def _emit_synthetic_terminal(
        self,
        event: RunCompletedEvent | RunFailedEvent,
    ) -> None:
        await self._commit_terminal(
            run_id=event.run_id,
            query="",
            events=[event],
            terminal=event,
        )

    async def _emit_aborted(self, run_id: str, *, reason: str) -> None:
        usage_snapshot = run_usage_registry.get(run_id)
        emitter = RunEventEmitter(
            run_id=run_id,
            start_sequence=self._next_abort_seq,
        )
        await self._emit_synthetic_terminal(
            emitter.emit(
                RunFailedEvent,
                error=RunError(
                    code="TURN_ABORTED",
                    message="Turn was interrupted. Ask again to continue.",
                    retryable=True,
                    details={"reason": reason},
                ),
                usage=usage_snapshot.usage if usage_snapshot is not None else None,
                provider_model=(
                    usage_snapshot.provider_model
                    if usage_snapshot is not None
                    else None
                ),
                provider_attempts=(
                    usage_snapshot.provider_attempts
                    if usage_snapshot is not None
                    else ProviderAttemptSummary()
                ),
            )
        )

    async def _emit_failed(self, run_id: str, *, message: str) -> None:
        usage_snapshot = run_usage_registry.get(run_id)
        emitter = RunEventEmitter(
            run_id=run_id,
            start_sequence=self._next_abort_seq,
        )
        await self._emit_synthetic_terminal(
            emitter.emit(
                RunFailedEvent,
                error=RunError(
                    code="SESSION_TURN_FAILED",
                    message=message.strip() or "Session turn failed",
                    retryable=False,
                ),
                usage=usage_snapshot.usage if usage_snapshot is not None else None,
                provider_model=(
                    usage_snapshot.provider_model
                    if usage_snapshot is not None
                    else None
                ),
                provider_attempts=(
                    usage_snapshot.provider_attempts
                    if usage_snapshot is not None
                    else ProviderAttemptSummary()
                ),
            )
        )

    async def _emit_rejected(self, run_id: str, *, reason: str) -> None:
        """Persist a terminal for a submission that never entered the turn task."""

        await self._flush(self._active_run_id)
        sequence_start = await self._next_seq_for_run(run_id)
        emitter = RunEventEmitter(
            run_id=run_id,
            start_sequence=sequence_start,
        )
        event = emitter.emit(
            RunFailedEvent,
            error=RunError(
                code="SESSION_TURN_BUSY",
                message="Another turn is already running for this session.",
                retryable=True,
                details={"reason": reason},
            ),
        )
        await self._emit_synthetic_terminal(event)

    async def _reconcile_running_turns(self) -> None:
        """Recover durable continuations before aborting stale running turns."""

        if self._closed:
            return
        try:
            list_states = getattr(
                self._coordinator,
                "list_tool_continuation_states",
                None,
            )
            with ledger_owner_scope(self.owner_user_id):
                durable_states = (
                    await list_states(
                        session_id=self.session_id,
                        user_id=self.owner_user_id,
                    )
                    if callable(list_states)
                    else ()
                )
                intent_states = await self._intent_store.list_states(
                    session_id=self.session_id,
                    user_id=self.owner_user_id,
                )
                run_ids = await self._store.running_run_ids(
                    self.session_id,
                    user_id=self.owner_user_id,
                )
        except Exception as exc:
            logger.warning(
                "session_actor_reconcile_failed",
                session_id=self.session_id,
                error=str(exc),
            )
            return
        with ledger_owner_scope(self.owner_user_id):
            live_intent_states = []
            terminal_run_ids: set[str] = set()
            terminal_repair_pending = False
            for state in intent_states:
                if await self._has_terminal_event(state.run_id):
                    terminal_run_ids.add(state.run_id)
                    # The canonical terminal and transcript commit won the
                    # race. Retire the private checkpoint only after canonical
                    # interaction history is present (or repaired from events).
                    if await self._ensure_completed_interaction_persisted(
                        state.run_id
                    ):
                        await self._intent_store.complete(
                            user_id=self.owner_user_id,
                            session_id=self.session_id,
                            run_id=state.run_id,
                            lease_id=None,
                        )
                    else:
                        terminal_repair_pending = True
                    continue
                live_intent_states.append(state)
            intent_states = tuple(live_intent_states)
            live_durable_states = []
            repair_permission = getattr(
                self._coordinator,
                "repair_completed_tool_permission_continuation",
                None,
            )
            for state in durable_states:
                state_is_terminal = bool(
                    state.run_id is not None
                    and (
                        state.run_id in terminal_run_ids
                        or await self._has_terminal_event(state.run_id)
                    )
                )
                if not state_is_terminal:
                    live_durable_states.append(state)
                    continue
                assert state.run_id is not None
                terminal_run_ids.add(state.run_id)
                if callable(repair_permission):
                    with contextlib.suppress(Exception):
                        await repair_permission(
                            session_id=self.session_id,
                            call_id=state.call_id,
                            actor=self.owner_user_id,
                            user_id=self.owner_user_id,
                        )
            durable_states = tuple(live_durable_states)
            protected_run_ids = {
                state.run_id for state in durable_states if state.run_id is not None
            }
            protected_run_ids.update(state.run_id for state in intent_states)
            has_unscoped_durable_continuation = any(
                state.run_id is None for state in durable_states
            )
            for run_id in run_ids:
                if run_id in protected_run_ids or has_unscoped_durable_continuation:
                    logger.info(
                        "session_actor_reconcile_durable_continuation_preserved",
                        session_id=self.session_id,
                        run_id=run_id,
                    )
                    continue
                if await self._has_unresolved_tool_permission(run_id):
                    logger.info(
                        "session_actor_reconcile_pending_permission_preserved",
                        session_id=self.session_id,
                        run_id=run_id,
                    )
                    continue
                self._next_abort_seq = await self._next_seq_for_run(run_id)
                await self._emit_aborted(run_id, reason="server_restart")

            # A nonterminal permission checkpoint is the authoritative frontier
            # for its run. Claim it first; ordinary intent recovery must never
            # replay the provider frontier behind the user-decision boundary.
            permission_frontier_run_ids = {
                state.run_id for state in durable_states if state.run_id is not None
            }
            for state in durable_states:
                if not state.recoverable:
                    continue
                self._start_tool_permission_continuation(
                    ToolPermissionOp(
                        kind="tool_permission",
                        call_id=state.call_id,
                        approved=False,
                        actor=self.owner_user_id,
                        user_id=self.owner_user_id,
                        recovery=True,
                        run_id=state.run_id,
                    )
                )

            for state in intent_states:
                if state.run_id in permission_frontier_run_ids:
                    continue
                if not state.recoverable:
                    continue
                try:
                    claim = await self._intent_store.claim(
                        user_id=self.owner_user_id,
                        session_id=self.session_id,
                        run_id=state.run_id,
                    )
                except DurableIntentCorruption as exc:
                    logger.error(
                        "session_actor_intent_checkpoint_corrupt",
                        session_id=self.session_id,
                        run_id=state.run_id,
                        error=str(exc),
                    )
                    self._next_abort_seq = await self._next_seq_for_run(state.run_id)
                    await self._emit_failed(
                        state.run_id,
                        message=(
                            "The saved analysis state failed integrity validation "
                            "and could not be resumed safely."
                        ),
                    )
                    continue
                if claim is None:
                    continue
                checkpoint = claim.checkpoint
                metadata = thaw_json_object(checkpoint.runtime_metadata)
                metadata["intent_lease_id"] = claim.lease_id
                raw_mentions = metadata.get("mentions")
                mentions = tuple(
                    dict(item)
                    for item in (
                        raw_mentions if isinstance(raw_mentions, (list, tuple)) else ()
                    )
                    if isinstance(item, dict)
                )
                raw_mode = metadata.get("intent_mode")
                mode: Literal["new", "edit", "regenerate"] = (
                    raw_mode
                    if raw_mode in {"new", "edit", "regenerate"}
                    else "new"
                )
                await self._start_turn(
                    UserTurnOp(
                        kind="user_turn",
                        query=checkpoint.query,
                        actor=self.owner_user_id,
                        user_id=self.owner_user_id,
                        provider=checkpoint.provider,
                        provider_model=checkpoint.provider_model,
                        provider_options=(
                            thaw_json_object(checkpoint.provider_options)
                            if checkpoint.provider_options is not None
                            else None
                        ),
                        current_route=(
                            str(metadata["current_route"])
                            if isinstance(metadata.get("current_route"), str)
                            else None
                        ),
                        active_ledger_id=(
                            str(metadata["active_ledger_id"])
                            if isinstance(metadata.get("active_ledger_id"), str)
                            else None
                        ),
                        enable_web_search=(
                            metadata.get("native_web_search_enabled") is True
                        ),
                        mentions=mentions,
                        mode=mode,
                        interaction_id=(
                            str(metadata["intent_interaction_id"])
                            if isinstance(
                                metadata.get("intent_interaction_id"), str
                            )
                            else None
                        ),
                        run_id=checkpoint.run_id,
                        surface=(
                            str(metadata["surface"])
                            if isinstance(metadata.get("surface"), str)
                            else "agents.intent_recovery"
                        ),
                        runtime_metadata=metadata,
                        intent_resume=checkpoint.resume_payload(
                            lease_id=claim.lease_id
                        ),
                        queue_if_busy=True,
                    )
                )
            retry_delays = [
                state.retry_after_seconds
                for state in durable_states
                if state.status == "claimed"
                and not state.recoverable
                and state.retry_after_seconds is not None
            ]
            retry_delays.extend(
                state.retry_after_seconds
                for state in intent_states
                if not state.recoverable and state.retry_after_seconds is not None
            )
            if terminal_repair_pending and not self._closed:
                retry_delays.append(0.5)
            if retry_delays:
                self._schedule_continuation_recovery(min(retry_delays))
            else:
                self._cancel_continuation_recovery_timer()

    def _schedule_continuation_recovery(self, retry_after_seconds: float) -> None:
        """Wake once at lease expiry; this is lease scheduling, not polling."""

        self._cancel_continuation_recovery_timer()
        if self._closed:
            return
        delay = max(0.05, float(retry_after_seconds) + 0.05)

        async def _recover_after_lease() -> None:
            try:
                await asyncio.sleep(delay)
                self._continuation_recovery_task = None
                if not self._closed:
                    await self._reconcile_running_turns()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "session_actor_lease_recovery_failed",
                    session_id=self.session_id,
                    error=str(exc),
                )

        self._continuation_recovery_task = asyncio.create_task(
            _recover_after_lease(),
            name=f"session-continuation-lease-{self.session_id}",
        )

    def _cancel_continuation_recovery_timer(self) -> None:
        task = self._continuation_recovery_task
        if task is not None and task is not asyncio.current_task() and not task.done():
            task.cancel()
        if task is not asyncio.current_task():
            self._continuation_recovery_task = None

    def _start_intent_lease_heartbeat(
        self,
        *,
        run_id: str,
        lease_id: str,
        continuation_call_id: str | None = None,
    ) -> None:
        self._stop_intent_lease_heartbeat()
        self._active_intent_lease_id = lease_id
        if self._closed:
            return

        async def _heartbeat() -> None:
            consecutive_failures = 0
            loop = asyncio.get_running_loop()
            next_renewal = loop.time() + 45.0
            try:
                while not self._closed:
                    await asyncio.sleep(1.0)
                    try:
                        if await self._intent_store.cancellation_ready(
                            user_id=self.owner_user_id,
                            session_id=self.session_id,
                            run_id=run_id,
                            lease_id=lease_id,
                        ):
                            if await self._has_terminal_event(run_id):
                                return
                            self._intent_cancel_requested_run_id = run_id
                            active = self._active_turn
                            if active is not None and not active.done():
                                active.cancel()
                            return
                        if loop.time() < next_renewal:
                            continue
                        if continuation_call_id is None:
                            renewed = await self._intent_store.renew(
                                user_id=self.owner_user_id,
                                session_id=self.session_id,
                                run_id=run_id,
                                lease_id=lease_id,
                            )
                        else:
                            renewed = (
                                await self._intent_store.renew_for_tool_continuation(
                                    user_id=self.owner_user_id,
                                    session_id=self.session_id,
                                    run_id=run_id,
                                    call_id=continuation_call_id,
                                    lease_id=lease_id,
                                )
                            )
                    except Exception as exc:
                        consecutive_failures += 1
                        logger.warning(
                            "session_actor_intent_lease_heartbeat_failed",
                            session_id=self.session_id,
                            run_id=run_id,
                            consecutive_failures=consecutive_failures,
                            error=str(exc),
                        )
                        if consecutive_failures < 3:
                            continue
                        renewed = False
                    if renewed:
                        consecutive_failures = 0
                        next_renewal = loop.time() + 45.0
                        continue
                    self._intent_lease_lost_run_id = run_id
                    logger.error(
                        "session_actor_intent_lease_lost",
                        session_id=self.session_id,
                        run_id=run_id,
                    )
                    active = self._active_turn
                    if active is not None and not active.done():
                        active.cancel()
                    return
            except asyncio.CancelledError:
                raise

        self._intent_lease_heartbeat_task = asyncio.create_task(
            _heartbeat(),
            name=f"session-intent-lease-{self.session_id}-{run_id}",
        )

    def _stop_intent_lease_heartbeat(self) -> None:
        task = self._intent_lease_heartbeat_task
        if task is not None and not task.done():
            task.cancel()
        self._intent_lease_heartbeat_task = None
        self._active_intent_lease_id = None

    async def _stop_intent_lease_heartbeat_and_wait(self) -> None:
        """Stop renewal before atomically retiring its durable checkpoint."""

        task = self._intent_lease_heartbeat_task
        self._intent_lease_heartbeat_task = None
        self._active_intent_lease_id = None
        if task is None or task.done():
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    async def _ensure_completed_interaction_persisted(self, run_id: str) -> bool:
        ensure = getattr(
            self._coordinator,
            "ensure_completed_interaction_persisted",
            None,
        )
        if not callable(ensure):
            return True
        try:
            return bool(
                await ensure(
                    session_id=self.session_id,
                    interaction_id=run_id,
                    user_id=self.owner_user_id,
                )
            )
        except Exception as exc:
            logger.warning(
                "session_actor_interaction_confirmation_failed",
                session_id=self.session_id,
                run_id=run_id,
                error=str(exc),
            )
            return False

    async def _complete_intent_checkpoint(
        self,
        *,
        run_id: str,
        lease_id: str | None,
    ) -> None:
        try:
            await self._intent_store.complete(
                user_id=self.owner_user_id,
                session_id=self.session_id,
                run_id=run_id,
                lease_id=lease_id,
            )
        except Exception as exc:
            # The canonical terminal is already durable. A stale private
            # checkpoint is ignored by reconciliation once that terminal exists.
            logger.warning(
                "session_actor_intent_checkpoint_complete_failed",
                session_id=self.session_id,
                run_id=run_id,
                error=str(exc),
            )

    async def _abandon_intent_checkpoint(
        self,
        *,
        run_id: str,
        lease_id: str | None,
    ) -> bool:
        try:
            return bool(await self._intent_store.abandon(
                user_id=self.owner_user_id,
                session_id=self.session_id,
                run_id=run_id,
                lease_id=lease_id,
            ))
        except Exception as exc:
            logger.warning(
                "session_actor_intent_checkpoint_abandon_failed",
                session_id=self.session_id,
                run_id=run_id,
                error=str(exc),
            )
            return False

    async def _release_intent_checkpoint(
        self,
        *,
        run_id: str,
        lease_id: str,
    ) -> bool:
        try:
            return await self._intent_store.release(
                user_id=self.owner_user_id,
                session_id=self.session_id,
                run_id=run_id,
                lease_id=lease_id,
            )
        except Exception as exc:
            logger.warning(
                "session_actor_intent_checkpoint_release_failed",
                session_id=self.session_id,
                run_id=run_id,
                error=str(exc),
            )
            return False

    async def _has_unresolved_tool_permission(self, run_id: str) -> bool:
        records = await self._store.list_events(
            run_id=run_id,
            user_id=self.owner_user_id,
        )
        requested: set[str] = set()
        resolved: set[str] = set()
        for record in records:
            event_type = record.event.get("event")
            call_id = record.event.get("call_id")
            if not isinstance(call_id, str) or not call_id:
                continue
            if event_type == "tool_permission_request":
                requested.add(call_id)
            elif event_type == "tool_permission_resolved":
                resolved.add(call_id)
        return bool(requested - resolved)

    async def _has_terminal_event(self, run_id: str) -> bool:
        records = await self._store.list_events(
            run_id=run_id,
            user_id=self.owner_user_id,
        )
        return any(
            record.event.get("event") in {"run_completed", "run_failed"}
            for record in records
        )

    async def _tool_continuation_run_id(
        self,
        *,
        call_id: str,
        user_id: str,
    ) -> str:
        list_states = getattr(
            self._coordinator,
            "list_tool_continuation_states",
            None,
        )
        if not callable(list_states):
            raise RuntimeError(
                "Tool permission continuation cannot resolve its run identity"
            )
        states = await list_states(
            session_id=self.session_id,
            user_id=user_id,
        )
        for state in states:
            if state.call_id == call_id and state.run_id is not None:
                return state.run_id
        raise RuntimeError(
            f"Tool permission continuation {call_id!r} has no durable run identity"
        )

    async def _next_seq_for_run(self, run_id: str) -> int:
        records = await self._store.list_events(
            run_id=run_id,
            user_id=self.owner_user_id,
        )
        last = -1
        for record in records:
            last = max(last, record.seq)
        return last + 1

    @staticmethod
    def _advance_event_sequence(
        event: RuntimeStreamEvent,
        *,
        expected: int,
    ) -> int:
        actual = int(event.sequence)
        if actual != expected:
            raise SessionEventSequenceInvariantError(
                "Vestry Loop event sequence mismatch for "
                f"run {event.run_id!r}: expected {expected}, received {actual} "
                f"({event.event})"
            )
        return expected + 1

class SessionManager:
    """Registry of resident :class:`SessionActor`s keyed by ``session_id``."""

    def __init__(
        self,
        *,
        coordinator: TurnCoordinator,
        event_store: ChatRunEventStore,
        proposal_service: Any | None = None,
        event_listener: ChatRunEventListener | None = None,
        automation_heartbeat: AutomationHeartbeat | None = None,
        automation_heartbeat_interval_seconds: float = 60.0,
        grace_seconds: float = _DEFAULT_GRACE_SECONDS,
        eviction_interval_seconds: float = 60.0,
    ) -> None:
        self._coordinator = coordinator
        self._event_store = event_store
        self._proposal_service = proposal_service
        self._event_listener = event_listener
        self._automation_heartbeat = automation_heartbeat
        self._automation_heartbeat_interval = max(
            0.001, automation_heartbeat_interval_seconds
        )
        self._grace_seconds = grace_seconds
        self._eviction_interval = eviction_interval_seconds
        self._actors: dict[tuple[str, str], SessionActor] = {}
        self._lock = asyncio.Lock()
        self._eviction_task: asyncio.Task[None] | None = None
        self._automation_heartbeat_tasks: dict[str, asyncio.Task[None]] = {}

    async def get_or_create(
        self,
        session_id: str,
        *,
        owner_user_id: str,
    ) -> SessionActor:
        async with self._lock:
            key = (owner_user_id, session_id)
            actor = self._actors.get(key)
            if actor is None or actor.closed:
                actor = SessionActor(
                    session_id,
                    owner_user_id=owner_user_id,
                    coordinator=self._coordinator,
                    event_store=self._event_store,
                    proposal_service=self._proposal_service,
                    event_listener=self._event_listener,
                    grace_seconds=self._grace_seconds,
                )
                self._actors[key] = actor
        await actor.ensure_started()
        return actor

    async def recover_durable_intents(self) -> int:
        """Rehydrate active intent actors without waiting for a client reconnect."""

        memory = getattr(self._event_store, "_memory", None)
        if memory is None:
            return 0
        store = DurableIntentCheckpointStore(memory=memory)
        try:
            sessions = await store.list_recoverable_sessions()
        except Exception as exc:
            logger.warning(
                "session_manager_durable_recovery_scan_failed",
                error=str(exc),
            )
            return 0
        for session in sessions:
            await self.get_or_create(
                session.session_id,
                owner_user_id=session.user_id,
            )
        if sessions:
            logger.info(
                "session_manager_durable_recovery_started",
                session_count=len(sessions),
            )
        return len(sessions)

    def set_event_listener(self, listener: ChatRunEventListener | None) -> None:
        """Install a sink that observes only events persisted by the actor."""
        self._event_listener = listener
        for actor in self._actors.values():
            actor._event_listener = listener

    def set_automation_heartbeat(
        self,
        heartbeat: AutomationHeartbeat | None,
        *,
        interval_seconds: float = 60.0,
    ) -> None:
        """Keep claimed Automation attempts alive while queued/running in Chat."""
        self._automation_heartbeat = heartbeat
        self._automation_heartbeat_interval = max(0.001, interval_seconds)

    async def dispatch_automation_turn(
        self,
        request: AutomationDispatchRequest,
    ) -> bool:
        """Submit a durable Automation occurrence through the normal chat path."""
        actor = await self.get_or_create(
            request.session_id,
            owner_user_id=request.user_id,
        )
        actor.submit(
            UserTurnOp(
                kind="user_turn",
                query=request.instruction,
                actor=request.user_id,
                user_id=request.user_id,
                provider=request.provider,
                provider_model=request.model,
                provider_options=dict(request.options),
                current_route="/automations",
                enable_web_search=request.web_search,
                run_id=request.chat_run_id,
                surface=f"automation.{request.trigger}",
                runtime_metadata={
                    "automation_id": str(request.automation_id),
                    "automation_name": request.automation_name,
                    "automation_run_id": str(request.automation_run_id),
                    "automation_attempt_id": str(request.attempt_id),
                    "automation_attempt_no": request.attempt_no,
                    "model_profile_id": (
                        request.options.get("mode")
                        if isinstance(request.options.get("mode"), str)
                        else None
                    ),
                    "automation_started_at": (
                        request.started_at.isoformat()
                        if request.started_at is not None
                        else None
                    ),
                    "automation_skill_ids": list(request.skill_ids),
                    "automation_enabled_tool_names": list(request.enabled_tool_names),
                    "automation_grants": [
                        dict(grant) for grant in request.grant_snapshot
                    ],
                    "automation_trigger_evidence": [
                        observation.model_dump(mode="json")
                        for observation in request.trigger_evidence
                    ],
                    "automation_scheduled_for": (
                        request.scheduled_for.isoformat()
                        if request.scheduled_for is not None
                        else None
                    ),
                },
                queue_if_busy=True,
            )
        )
        self._start_automation_heartbeat(
            chat_run_id=request.chat_run_id,
            user_id=request.user_id,
        )
        return True

    def _start_automation_heartbeat(
        self,
        *,
        chat_run_id: str,
        user_id: str,
    ) -> None:
        if self._automation_heartbeat is None:
            return
        existing = self._automation_heartbeat_tasks.get(chat_run_id)
        if existing is not None and not existing.done():
            return
        task = asyncio.create_task(
            self._automation_heartbeat_loop(
                chat_run_id=chat_run_id,
                user_id=user_id,
            ),
            name=f"automation-heartbeat-{chat_run_id}",
        )
        self._automation_heartbeat_tasks[chat_run_id] = task

    async def _automation_heartbeat_loop(
        self,
        *,
        chat_run_id: str,
        user_id: str,
    ) -> None:
        current = asyncio.current_task()
        lifecycle_reconcile_failures = 0
        try:
            while True:
                heartbeat = self._automation_heartbeat
                if heartbeat is None:
                    return
                lifecycle_records = await self._persisted_lifecycle_records(
                    chat_run_id=chat_run_id,
                    user_id=user_id,
                )
                has_terminal = any(
                    record.event.get("event") in {"run_completed", "run_failed"}
                    for record in lifecycle_records
                )
                heartbeat_checked = False
                if lifecycle_records and not has_terminal:
                    alive = await self._touch_automation_attempt(
                        heartbeat=heartbeat,
                        chat_run_id=chat_run_id,
                        user_id=user_id,
                    )
                    heartbeat_checked = True
                    # A successfully projected terminal state or permission
                    # pause makes touch return false. Avoid replaying it twice.
                    if not alive:
                        return
                if lifecycle_records:
                    listener = self._event_listener
                    if listener is None:
                        return
                    try:
                        for record in lifecycle_records:
                            await listener(record)
                        return
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:
                        lifecycle_reconcile_failures += 1
                        logger.warning(
                            "automation_lifecycle_reconcile_failed",
                            chat_run_id=chat_run_id,
                            attempt=lifecycle_reconcile_failures,
                            error=str(exc),
                        )
                        # Retry persisted lifecycle projection finitely, then
                        # stop renewing so lease recovery can make progress.
                        if lifecycle_reconcile_failures >= 3:
                            return
                if not heartbeat_checked:
                    alive = await self._touch_automation_attempt(
                        heartbeat=heartbeat,
                        chat_run_id=chat_run_id,
                        user_id=user_id,
                    )
                    if not alive:
                        return
                await asyncio.sleep(self._automation_heartbeat_interval)
        finally:
            if self._automation_heartbeat_tasks.get(chat_run_id) is current:
                self._automation_heartbeat_tasks.pop(chat_run_id, None)

    @staticmethod
    async def _touch_automation_attempt(
        *,
        heartbeat: AutomationHeartbeat,
        chat_run_id: str,
        user_id: str,
    ) -> bool:
        try:
            return bool(
                await heartbeat(
                    chat_run_id=chat_run_id,
                    user_id=user_id,
                )
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "automation_heartbeat_failed",
                chat_run_id=chat_run_id,
                error=str(exc),
            )
            return True

    async def _persisted_lifecycle_records(
        self,
        *,
        chat_run_id: str,
        user_id: str,
    ) -> list[ChatRunEventRecord]:
        list_events = getattr(self._event_store, "list_events", None)
        if not callable(list_events):
            return []
        try:
            records = await list_events(
                run_id=chat_run_id,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning(
                "automation_lifecycle_lookup_failed",
                chat_run_id=chat_run_id,
                error=str(exc),
            )
            return []
        return sorted(
            (record for record in records if _is_automation_lifecycle_record(record)),
            key=lambda record: record.global_seq,
        )

    def start_eviction_loop(self) -> asyncio.Task[None]:
        if self._eviction_task is None or self._eviction_task.done():
            self._eviction_task = asyncio.create_task(
                self._eviction_loop(),
                name="session-manager-eviction",
            )
        return self._eviction_task

    async def _eviction_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(self._eviction_interval)
                await self._evict_idle()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("session_manager_eviction_failed", error=str(exc))

    async def _evict_idle(self) -> None:
        now = time.monotonic()
        async with self._lock:
            evictable = [
                key
                for key, actor in self._actors.items()
                if actor.is_evictable(now=now)
            ]
            for key in evictable:
                actor = self._actors.pop(key, None)
                if actor is not None:
                    await actor.close()
        if evictable:
            logger.info("session_manager_evicted", count=len(evictable))

    async def shutdown(self) -> None:
        if self._eviction_task is not None and not self._eviction_task.done():
            self._eviction_task.cancel()
        async with self._lock:
            actors = list(self._actors.values())
            self._actors.clear()
        heartbeat_tasks = list(self._automation_heartbeat_tasks.values())
        self._automation_heartbeat_tasks.clear()
        for task in heartbeat_tasks:
            task.cancel()
        if heartbeat_tasks:
            await asyncio.gather(*heartbeat_tasks, return_exceptions=True)
        for actor in actors:
            await actor.close()


__all__ = [
    "InterruptOp",
    "SessionActor",
    "SessionEventSequenceInvariantError",
    "SessionManager",
    "SessionOp",
    "SessionSubscriber",
    "ToolPermissionOp",
    "UserTurnOp",
]
