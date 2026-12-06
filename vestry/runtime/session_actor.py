"""Long-lived chat session actor + manager (VES-168).

Codex-style "the agent process owns the session, the UI is just a
subscriber". Each :class:`SessionActor` owns a single bounded submission loop
that consumes typed ops (``turn/start`` / ``turn/steer`` /
``turn/interrupt`` / ``tool_permission``) and runs at-most-one active turn at
a time. Runtime
structural events are persisted (``ChatRunEventStore.append_batch``) before
fan-out. Text/reasoning deltas are transient, offset-addressed notifications.
The actor holds open item text for reconnect snapshots; complete items and
interrupted partial items are persisted once at their lifecycle boundary.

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
from collections import Counter, deque
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol
from uuid import uuid4

from vestry.automation.session_identity import (
    canonical_automation_attempt_session_id,
    is_automation_attempt_run_id,
)
from vestry.ledger.business_date import actor_timezone_scope
from vestry.ledger.tenancy import ledger_owner_scope
from vestry.logging import get_logger
from vestry.runtime.chat_protocol import (
    ChatProtocolProjector,
    ProjectionRejection,
    fold_protocol_items,
    protocol_record_notification,
    reasoning_delta_channel,
)
from vestry.runtime.chat_run_events import (
    ATTENTION_RUNTIME_EVENTS,
    ChatRunEventInvariantError,
    ChatRunEventRecord,
    ChatRunEventStore,
    is_permanent_event_write_failure,
)
from vestry.runtime.chat_turn_control import (
    TURN_ABORTED_CONTEXT_MARKER,
    TURN_FAILED_CONTEXT_MARKER,
    ChatProtocolRecord,
    ChatTerminalCommitParticipant,
    ChatTurn,
    ChatTurnAdmission,
    ChatTurnControl,
    ChatTurnControlError,
    ChatTurnNeedsContinuation,
    InMemoryChatTurnControl,
    PostgresChatTurnControl,
    new_turn_id,
)
from vestry.runtime.command_process import command_input_scope
from vestry.runtime.contracts import (
    AnswerDocumentEvent,
    AssistantMessageDeltaEvent,
    ProviderAttemptSummary,
    ReasoningDeltaEvent,
    ReasoningWindowCompletedEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunInterruptedEvent,
    RunStartedEvent,
    RuntimeStreamEvent,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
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
from vestry.runtime.loop.models import PendingTurnInput, SignalledPendingTurnInputSource
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.provider_transport import responses_transport_scope
from vestry.runtime.run_latency import run_latency_registry
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.transcript_items import (
    ModelRolloutItem,
    model_visible_answer_text,
    provider_message_content_from_chat_input,
    response_item_from_message,
    validate_response_item,
)

if TYPE_CHECKING:
    from vestry.automation.scheduler import AutomationDispatchRequest
    from vestry.runtime.turn_coordinator import (
        InteractionPersistenceReceipt,
        TurnCoordinator,
    )

logger = get_logger(__name__)


_DEFAULT_GRACE_SECONDS = 30 * 60
_CLOSE_TASK_DRAIN_TIMEOUT_SECONDS = 5.0
_CLOSE_FLUSH_TIMEOUT_SECONDS = 5.0
_TOOL_PERMISSION_PUBLICATION_TIMEOUT_SECONDS = 30.0
_OP_QUEUE_MAXSIZE = 512
ChatRunEventListener = Callable[[ChatRunEventRecord], Awaitable[None]]
AutomationHeartbeat = Callable[..., Awaitable[bool]]


class ChatAttachmentWorkspace(Protocol):
    async def archived_execution(
        self, workspace_id, execution_id, *, session_scope_id
    ): ...

    async def cancel_session(self, *, owner_id: str, session_id: str) -> None: ...

    async def commit_staged_session_data_files(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_ids: frozenset[str],
    ) -> tuple[str, ...]: ...

    async def rollback_session_data_files(
        self,
        *,
        owner_id: str,
        session_id: str,
        source_ids: frozenset[str],
    ) -> None: ...

    async def clone_session_data_files(
        self,
        *,
        owner_id: str,
        source_session_id: str,
        target_session_id: str,
        source_ids: frozenset[str],
        selected_source_ids: frozenset[str] = frozenset(),
    ) -> tuple[Any, ...]: ...

    async def delete_session_data(
        self,
        *,
        owner_id: str,
        session_id: str,
    ) -> None: ...


def _chat_attachment_source_ids(
    input_items: tuple[dict[str, Any], ...],
) -> frozenset[str]:
    return frozenset(
        source_id
        for item in input_items
        if item.get("type") in {"file", "image"}
        and isinstance((source_id := item.get("sourceId")), str)
        and source_id.startswith("attachment:")
    )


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
    if event_type in {"run_completed", "run_interrupted", "run_failed"}:
        run_latency_registry.complete(run_id)


# ---------------------------------------------------------------------------
# Ops (EQ → SQ): the WS endpoint validates pydantic, then enqueues these.
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class TurnStartOp:
    kind: Literal["turn/start"]
    query: str
    actor: str
    user_id: str | None
    provider: str
    provider_model: str
    provider_options: dict[str, Any] | None = None
    current_route: str | None = None
    active_ledger_id: str | None = None
    enable_web_search: bool = False
    mentions: tuple[dict[str, Any], ...] = ()
    # Server-originated turns may provide a stable run id + metadata. These
    # fields are not exposed by the public WS op schema.
    run_id: str | None = None
    received_at_ns: int | None = None
    surface: str = "agents.ws.turn_start"
    runtime_metadata: dict[str, Any] | None = None
    intent_resume: dict[str, Any] | None = None
    queue_if_busy: bool = False
    client_user_message_id: str | None = None
    input_items: tuple[dict[str, Any], ...] = ()

    def __post_init__(self) -> None:
        provider = self.provider.strip() if isinstance(self.provider, str) else ""
        provider_model = (
            self.provider_model.strip() if isinstance(self.provider_model, str) else ""
        )
        if not provider:
            raise ValueError("TurnStartOp.provider must not be blank")
        if not provider_model:
            raise ValueError("TurnStartOp.provider_model must not be blank")
        object.__setattr__(self, "provider", provider)
        object.__setattr__(self, "provider_model", provider_model)


@dataclass(frozen=True, slots=True)
class TurnSteerOp:
    kind: Literal["turn/steer"]
    actor: str
    user_id: str
    expected_turn_id: str
    client_user_message_id: str | None
    input_items: tuple[dict[str, Any], ...]


@dataclass(frozen=True, slots=True)
class TurnInterruptOp:
    kind: Literal["turn/interrupt"]
    actor: str
    turn_id: str


@dataclass(frozen=True, slots=True)
class ThreadRevertOp:
    kind: Literal["thread/revert"]
    actor: str
    before_turn_id: str


@dataclass(frozen=True, slots=True)
class ThreadForkOp:
    kind: Literal["thread/fork"]
    actor: str
    new_thread_id: str
    metadata: dict[str, Any]
    last_turn_id: str | None = None
    before_turn_id: str | None = None
    attachment_source_ids: frozenset[str] = frozenset()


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


SessionOp = (
    TurnStartOp
    | TurnSteerOp
    | TurnInterruptOp
    | ThreadRevertOp
    | ThreadForkOp
    | ToolPermissionOp
)


@dataclass(frozen=True, slots=True)
class SessionSubmissionResult:
    """Correlated result for one accepted Session op."""

    result: dict[str, Any] | None = None
    error: ChatTurnControlError | None = None


@dataclass(frozen=True, slots=True)
class _SessionSubmission:
    op: SessionOp
    completion: asyncio.Future[SessionSubmissionResult]


@dataclass(frozen=True, slots=True)
class _DeferredTurnStart:
    op: TurnStartOp
    completion: asyncio.Future[SessionSubmissionResult] | None = None


@dataclass(slots=True)
class _TransientText:
    event: AssistantMessageDeltaEvent | ReasoningDeltaEvent
    chunks: list[str] = field(default_factory=list)
    length: int = 0

    def notification(self, thread_id: str, *, text: str, offset: int) -> dict[str, Any]:
        if isinstance(self.event, AssistantMessageDeltaEvent):
            method, index = "item/agentMessage/delta", {}
            item_id = self.event.item_id
        else:
            method, index = reasoning_delta_channel(self.event.summary_index)
            item_id = self.event.window_id
        return {
            "method": method,
            "params": {
                "threadId": thread_id,
                "turnId": self.event.run_id,
                "itemId": item_id,
                "delta": text,
                "textOffset": offset,
                **index,
            },
        }


# ---------------------------------------------------------------------------
# Subscribers
# ---------------------------------------------------------------------------


class SessionSubscriberClosed(RuntimeError):
    """Delivery ended; the client must reconnect to canonical history."""


_SUBSCRIBER_QUEUE_MAXSIZE = 256


# Connections are registered by identity, not by their mutable queue contents.
@dataclass(slots=True, eq=False)
class SessionSubscriber:
    """Bounded live delivery, with an independent RPC response lane."""

    queue: asyncio.Queue[dict[str, Any]] = field(
        default_factory=lambda: asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_MAXSIZE)
    )
    responses: asyncio.Queue[dict[str, Any]] = field(
        default_factory=lambda: asyncio.Queue(maxsize=_SUBSCRIBER_QUEUE_MAXSIZE)
    )
    pending_interrupts: dict[str, list[str | int]] = field(default_factory=dict)
    closed: asyncio.Event = field(default_factory=asyncio.Event)
    close_code: int = 1000

    def close(self, *, code: int = 1000) -> None:
        if not self.closed.is_set():
            self.close_code = code
            self.pending_interrupts.clear()
            self.closed.set()

    def _overflow(self) -> None:
        # Never block the actor or silently skip a canonical sequence. End this
        # delivery subscription; reconnect resumes from the client's last ack.
        self.close(code=1013)
        raise SessionSubscriberClosed("Chat subscriber delivery capacity exceeded")

    def put(self, message: dict[str, Any]) -> None:
        if self.closed.is_set():
            raise SessionSubscriberClosed("Chat subscriber is closed")
        target = self.responses if "id" in message else self.queue
        try:
            target.put_nowait(message)
        except asyncio.QueueFull:
            self._overflow()

    def register_interrupt(self, turn_id: str, request_id: str | int) -> None:
        if self.closed.is_set():
            raise SessionSubscriberClosed("Chat subscriber is closed")
        if sum(map(len, self.pending_interrupts.values())) >= _SUBSCRIBER_QUEUE_MAXSIZE:
            self._overflow()
        self.pending_interrupts.setdefault(turn_id, []).append(request_id)

    def unregister_interrupt(self, turn_id: str, request_id: str | int) -> None:
        pending = self.pending_interrupts.get(turn_id)
        if pending is None:
            return
        with contextlib.suppress(ValueError):
            pending.remove(request_id)
        if not pending:
            self.pending_interrupts.pop(turn_id, None)

    def resolve_interrupts(self, turn_id: str) -> None:
        for request_id in self.pending_interrupts.pop(turn_id, ()):
            self.put({"id": request_id, "result": {}})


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
        turn_control: ChatTurnControl | None = None,
        attachment_workspace: ChatAttachmentWorkspace | None = None,
        grace_seconds: float = _DEFAULT_GRACE_SECONDS,
    ) -> None:
        self.session_id = session_id
        self.owner_user_id = owner_user_id
        self._coordinator = coordinator
        self._store = event_store
        self._proposal_service = proposal_service
        self._event_listener = event_listener
        self._attachment_workspace = attachment_workspace
        event_memory = getattr(event_store, "_memory", None)
        self._intent_store = intent_checkpoint_store or (
            DurableIntentCheckpointStore(memory=event_memory)
            if event_memory is not None
            else NullDurableIntentCheckpointStore()
        )
        self._turn_control = turn_control or (
            PostgresChatTurnControl(memory=event_memory, event_store=event_store)
            if event_memory is not None
            else InMemoryChatTurnControl(
                intent_store=self._intent_store,
                event_store=event_store,
            )
        )
        self._chat_protocol = ChatProtocolProjector(
            self._turn_control, analysis_outcomes=self._analysis_outcomes
        )
        self.grace_seconds = grace_seconds

        self._op_queue: asyncio.Queue[_SessionSubmission] = asyncio.Queue(
            maxsize=_OP_QUEUE_MAXSIZE
        )
        self._turn_admission_lock = asyncio.Lock()
        self._subscribers: set[SessionSubscriber] = set()
        self._loop_task: asyncio.Task[None] | None = None
        self._reconciliation_task: asyncio.Task[None] | None = None
        self._active_turn: asyncio.Task[None] | None = None
        self._active_run_id: str | None = None
        self._pending_input_activity = asyncio.Event()
        self._handling_submission = False
        self._active_turn_finalizing = False
        self._deferred_turns: deque[_DeferredTurnStart] = deque()
        self._deferred_permission_continuations: deque[ToolPermissionOp] = deque()
        self._active_permission_call_id: str | None = None
        self._tool_permission_resolution_waiters: dict[
            str,
            set[asyncio.Future[None]],
        ] = {}
        self._continuation_recovery_task: asyncio.Task[None] | None = None
        self._intent_lease_heartbeat_task: asyncio.Task[None] | None = None
        self._active_intent_lease_id: str | None = None
        self._intent_lease_lost_run_id: str | None = None
        self._intent_cancel_requested_run_id: str | None = None
        self._workspace_stop: tuple[str, asyncio.Task[None]] | None = None
        self._pending: list[RuntimeStreamEvent] = []
        self._transient_text: dict[
            tuple[str, str], dict[int | None, _TransientText]
        ] = {}
        from vestry.infrastructure.clients.openai_responses import (
            OpenAIResponsesTransport,
        )

        self._responses_transport = OpenAIResponsesTransport()
        self._flush_lock = asyncio.Lock()
        self._delivery_lock = asyncio.Lock()
        self._pending_delivery: list[ChatRunEventRecord] = []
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
            finally:
                # A disconnected subscriber cancels its own wait, while other
                # subscribers still share the same actor-owned reconciliation.
                if (
                    self._reconciliation_task is reconciliation
                    and reconciliation.done()
                ):
                    self._reconciliation_task = None
                    self._reconciled = (
                        not reconciliation.cancelled()
                        and reconciliation.exception() is None
                    )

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

        closed_error = ChatTurnControlError(
            "SESSION_CLOSED",
            "thread session closed before the op was processed",
        )
        while self._deferred_turns:
            deferred = self._deferred_turns.popleft()
            if deferred.completion is not None and not deferred.completion.done():
                deferred.completion.set_result(
                    SessionSubmissionResult(error=closed_error)
                )
        self._deferred_permission_continuations.clear()
        while True:
            try:
                submission = self._op_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            if not submission.completion.done():
                submission.completion.set_result(
                    SessionSubmissionResult(
                        error=ChatTurnControlError(
                            closed_error.code,
                            str(closed_error),
                        )
                    )
                )
            self._op_queue.task_done()
        for subscriber in self._subscribers:
            subscriber.close(code=1012)
        self._subscribers.clear()
        self._transient_text.clear()
        await self._responses_transport.close()
        for attribute in (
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
        subscriber.close()
        self.last_active_at = time.monotonic()

    def _assert_actor(self, actor: str) -> None:
        if actor != self.owner_user_id:
            raise PermissionError("Session actor owner mismatch")

    async def replay_snapshot(
        self,
        *,
        user_id: str | None = None,
        limit: int | None = None,
        before_sequence: int | None = None,
    ):
        return await self._chat_protocol.replay_snapshot(
            user_id=user_id or self.owner_user_id,
            thread_id=self.session_id,
            limit=limit,
            before_sequence=before_sequence,
        )

    async def _analysis_outcomes(self, *, user_id, thread_id, turn_ids):
        from vestry.analysis_runtime.contracts import analysis_session_scope_id
        from vestry.analysis_runtime.workspace_store import AnalysisWorkspaceError

        rows = await self._intent_store.analysis_outcomes(
            user_id=user_id, session_id=thread_id, turn_ids=turn_ids
        )
        by_turn = {}
        for row in rows:
            turn_id = row.pop("run_id")
            execution_id = row.pop("execution_id")
            workspace_id = row.pop("workspace_id")
            if row["status"] == "running":
                if self._attachment_workspace is None:
                    continue
                try:
                    result = await self._attachment_workspace.archived_execution(
                        workspace_id,
                        execution_id,
                        session_scope_id=analysis_session_scope_id(
                            owner_id=user_id, session_id=thread_id
                        ),
                    )
                except (OSError, ValueError, AnalysisWorkspaceError) as exc:
                    # A damaged local receipt cannot veto a turn terminal.
                    logger.warning(
                        "analysis_receipt_unreadable",
                        execution_id=execution_id,
                        error_type=type(exc).__name__,
                    )
                    continue
                if result is None:
                    continue
                row = result.model_dump(mode="json", include=set(row))
            by_turn.setdefault(turn_id, {})[execution_id] = row
        return by_turn

    def fetch_replay_pages(
        self,
        *,
        after_seq: int = 0,
        user_id: str | None = None,
        through_sequence: int | None = None,
        turn_ids: tuple[str, ...] | None = None,
    ):
        return self._chat_protocol.replay_pages(
            user_id=user_id or self.owner_user_id,
            thread_id=self.session_id,
            after_sequence=after_seq,
            through_sequence=through_sequence,
            turn_ids=turn_ids,
        )

    async def fetch_replay(
        self, *, after_seq: int = 0, user_id: str | None = None
    ) -> list[Any]:
        """Return the thread-owned canonical protocol sequence."""

        return list(
            await self._chat_protocol.replay(
                user_id=user_id or self.owner_user_id,
                thread_id=self.session_id,
                after_sequence=after_seq,
            )
        )

    async def active_tip_turn_id(self, *, user_id: str | None = None) -> str | None:
        """Return the newest Turn visible in this thread."""

        return await self._turn_control.active_tip_turn_id(
            user_id=user_id or self.owner_user_id,
            thread_id=self.session_id,
        )

    async def active_turn_id(self, *, user_id: str | None = None) -> str | None:
        """Return the currently in-progress Turn, if one exists."""

        turn = await self._turn_control.active_turn(
            user_id=user_id or self.owner_user_id,
            thread_id=self.session_id,
        )
        return turn.id if turn is not None else None

    async def visible_turn_ids(self, *, user_id: str | None = None) -> tuple[str, ...]:
        """Return the ordered canonical Turn snapshot visible in this thread."""

        return await self._turn_control.thread_turn_ids(
            user_id=user_id or self.owner_user_id,
            thread_id=self.session_id,
        )

    async def codex_full_turns_wire(
        self,
        turns: tuple[ChatTurn, ...],
        *,
        thread_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Project requested turns from one canonical history read."""

        if not turns:
            return []

        records = await self._turn_control.protocol_records(
            user_id=self.owner_user_id,
            thread_id=thread_id or self.session_id,
            turn_ids=tuple(turn.id for turn in turns),
            include_context=False,
        )
        by_turn: dict[str, list[ChatProtocolRecord]] = {}
        for record in records:
            by_turn.setdefault(record.turn_id, []).append(record)
        return [
            turn.wire(
                items=fold_protocol_items(by_turn.get(turn.id, ())), items_view="full"
            )
            for turn in turns
        ]

    async def _thread_runtime_settings(self) -> dict[str, Any]:
        """Prepare settings without mutating the thread or reading its history."""

        from vestry.orchestrator.chat_model_modes import resolve_chat_model_mode

        stored = await self._turn_control.thread_metadata(
            user_id=self.owner_user_id,
            thread_id=self.session_id,
        )
        raw_profile_id = stored.get("modelProfileId") if stored is not None else None
        profile = resolve_chat_model_mode(
            raw_profile_id if isinstance(raw_profile_id, str) else None
        )
        cwd = str(Path.cwd().resolve())
        defaults = {
            "model": profile.provider_model,
            "modelProvider": profile.provider.value,
            "reasoningEffort": profile.reasoning_effort,
            "serviceTier": None,
            "cwd": cwd,
            "runtimeWorkspaceRoots": [],
            "instructionSources": [],
            "approvalPolicy": "on-request",
            "approvalsReviewer": "user",
            "sandbox": {"type": "dangerFullAccess"},
            "activePermissionProfile": None,
            "threadSource": "user",
            "historyMode": "paginated",
            "name": None,
        }
        if stored is None or isinstance(raw_profile_id, str):
            defaults["modelProfileId"] = profile.id
        return {**defaults, **(stored or {})}

    async def thread_runtime_config(self) -> dict[str, Any]:
        """Read source settings; the fork transaction owns its bounded preview."""

        return await self._thread_runtime_settings()

    async def _prepare_thread_runtime_config(self, op: TurnStartOp) -> dict[str, Any]:
        """Prepare sticky settings for the input admission transaction."""

        from vestry.orchestrator.chat_model_modes import resolve_chat_model_mode

        existing = await self._thread_runtime_settings()
        runtime_metadata = op.runtime_metadata or {}
        profile_id = runtime_metadata.get("model_profile_id")
        provider_options = op.provider_options or {}
        requested_effort = provider_options.get("reasoning_effort")
        explicit_profile = isinstance(profile_id, str)
        if explicit_profile:
            profile = resolve_chat_model_mode(profile_id)
            model = op.provider_model or profile.provider_model
            provider = op.provider or profile.provider.value
            effort = (
                requested_effort
                if isinstance(requested_effort, str)
                else profile.reasoning_effort
            )
        else:
            model = op.provider_model or str(existing["model"])
            provider = op.provider or str(existing["modelProvider"])
            effort = (
                requested_effort
                if isinstance(requested_effort, str)
                else existing["reasoningEffort"]
            )
        updated = {
            **existing,
            "model": model,
            "modelProvider": provider,
            "reasoningEffort": effort,
        }
        if explicit_profile:
            updated["modelProfileId"] = profile.id
        elif (
            model != existing["model"]
            or provider != existing["modelProvider"]
            or effort != existing["reasoningEffort"]
        ):
            updated.pop("modelProfileId", None)
        updated.pop("preview", None)
        return updated

    @property
    def _memory(self) -> Any:
        return self._store._memory

    # -- op submission --------------------------------------------------

    def submit(self, op: SessionOp) -> asyncio.Future[SessionSubmissionResult]:
        if self._closed:
            raise SessionActorClosedError(
                f"session actor {self.session_id!r} is closed"
            )
        actor = getattr(op, "actor", None)
        if isinstance(actor, str):
            self._assert_actor(actor)
        self.last_active_at = time.monotonic()
        completion: asyncio.Future[SessionSubmissionResult] = (
            asyncio.get_running_loop().create_future()
        )
        try:
            self._op_queue.put_nowait(_SessionSubmission(op=op, completion=completion))
        except asyncio.QueueFull as exc:
            raise ChatTurnControlError(
                "TURN_QUEUE_FULL",
                "thread submission queue is full",
                data={"capacity": _OP_QUEUE_MAXSIZE},
            ) from exc
        return completion

    async def _submission_loop(self) -> None:
        while not self._closed:
            try:
                submission = await self._op_queue.get()
            except asyncio.CancelledError:
                break
            op = submission.op
            self._handling_submission = True
            try:
                if isinstance(op, TurnStartOp):
                    admission = await self._admit_turn_start(op)
                    if admission is None:
                        self._defer_start_submission(submission)
                        continue
                    result = {
                        "turn": admission.turn.wire(),
                        "replayed": admission.replayed,
                    }
                else:
                    result = await self._dispatch(op)
            except asyncio.CancelledError:
                if not submission.completion.done():
                    submission.completion.set_result(
                        SessionSubmissionResult(
                            error=ChatTurnControlError(
                                "SESSION_CLOSED",
                                "thread session closed before the op completed",
                            )
                        )
                    )
                break
            except ChatTurnControlError as exc:
                if not submission.completion.done():
                    submission.completion.set_result(SessionSubmissionResult(error=exc))
            except Exception as exc:
                logger.warning(
                    "session_actor_op_failed",
                    session_id=self.session_id,
                    op=getattr(op, "kind", "unknown"),
                    error=str(exc),
                )
                if not submission.completion.done():
                    submission.completion.set_result(
                        SessionSubmissionResult(
                            error=ChatTurnControlError(
                                "INTERNAL_ERROR",
                                "thread op failed",
                            )
                        )
                    )
            else:
                if not submission.completion.done():
                    submission.completion.set_result(
                        SessionSubmissionResult(
                            result=result,
                        )
                    )
            finally:
                self._handling_submission = False
                self._op_queue.task_done()

    async def _dispatch(
        self,
        op: SessionOp,
    ) -> dict[str, Any]:
        if self._closed:
            raise ChatTurnControlError("SESSION_CLOSED", "thread session is closed")
        if isinstance(op, TurnStartOp):
            raise AssertionError("turn/start requires correlated admission")
        if isinstance(op, TurnSteerOp):
            admission = await self._steer_turn(op)
            return {"turnId": admission.turn.id, "replayed": admission.replayed}
        if isinstance(op, TurnInterruptOp):
            self._assert_actor(op.actor)
            await self._request_interrupt(op.turn_id)
            return {}
        if isinstance(op, ThreadRevertOp):
            self._assert_actor(op.actor)
            active = await self._turn_control.active_turn(
                user_id=op.actor, thread_id=self.session_id
            )
            if active is not None:
                if (
                    active.id != op.before_turn_id
                    and await self._turn_control.get_turn(
                        user_id=op.actor,
                        thread_id=self.session_id,
                        turn_id=op.before_turn_id,
                    )
                    is None
                ):
                    raise ChatTurnControlError(
                        "TURN_NOT_FOUND", "Edit boundary is no longer visible"
                    )
                executor = self._active_turn
                try:
                    await self._request_interrupt(active.id)
                except ChatTurnControlError as exc:
                    if exc.code != "NO_ACTIVE_TURN":
                        raise
                if executor is not None:
                    await asyncio.gather(
                        asyncio.shield(executor), return_exceptions=True
                    )
            async with self._turn_admission_lock:
                sequence = await self._turn_control.revert_thread(
                    user_id=op.actor,
                    thread_id=self.session_id,
                    before_turn_id=op.before_turn_id,
                )
            self._last_seq = max(self._last_seq, sequence)
            self._broadcast(
                {
                    "method": "thread/reverted",
                    "params": {"threadId": self.session_id, "sequence": sequence},
                }
            )
            return {"thread": {"id": self.session_id}, "historyRevision": sequence}
        if isinstance(op, ThreadForkOp):
            self._assert_actor(op.actor)
            if op.attachment_source_ids and self._attachment_workspace is None:
                raise RuntimeError("Chat attachment workspace is unavailable")
            prepared = False

            async def prepare_inputs(input_items: tuple[dict[str, Any], ...]) -> None:
                nonlocal prepared
                if self._attachment_workspace is not None:
                    clone = asyncio.create_task(
                        self._attachment_workspace.clone_session_data_files(
                            owner_id=op.actor,
                            source_session_id=self.session_id,
                            target_session_id=op.new_thread_id,
                            source_ids=_chat_attachment_source_ids(input_items),
                            selected_source_ids=op.attachment_source_ids,
                        )
                    )
                    try:
                        await asyncio.shield(clone)
                    except asyncio.CancelledError:
                        # The filesystem worker cannot be cancelled. Wait for
                        # its publication before compensating the aborted fork.
                        await clone
                        prepared = True
                        raise
                    prepared = True

            try:
                fork = await self._turn_control.fork_thread(
                    user_id=op.actor,
                    source_thread_id=self.session_id,
                    new_thread_id=op.new_thread_id,
                    metadata=op.metadata,
                    last_turn_id=op.last_turn_id,
                    before_turn_id=op.before_turn_id,
                    prepare_inputs=prepare_inputs,
                )
            except BaseException:
                if prepared and self._attachment_workspace is not None:
                    await self._attachment_workspace.delete_session_data(
                        owner_id=op.actor,
                        session_id=op.new_thread_id,
                    )
                raise
            return {"fork": fork}
        if isinstance(op, ToolPermissionOp):
            await self._resolve_tool_permission(op)
            return {}
        raise AssertionError(f"unsupported session op: {type(op).__name__}")

    # -- turn execution -------------------------------------------------

    async def _start_turn(self, op: TurnStartOp) -> str | None:
        """Start an internal turn, retaining it when the executor is occupied."""

        admission = await self._admit_turn_start(op)
        if admission is None and not any(
            pending.op.run_id == op.run_id for pending in self._deferred_turns
        ):
            self._deferred_turns.append(_DeferredTurnStart(op=op))
            logger.info(
                "session_actor_turn_deferred",
                session_id=self.session_id,
                run_id=op.run_id,
            )
        return admission.turn.id if admission is not None else None

    def _defer_start_submission(self, submission: _SessionSubmission) -> None:
        op = submission.op
        if not isinstance(op, TurnStartOp):
            raise AssertionError("only turn/start submissions may be deferred")
        if any(
            pending.completion is submission.completion
            for pending in self._deferred_turns
        ):
            return
        self._deferred_turns.append(
            _DeferredTurnStart(op=op, completion=submission.completion)
        )
        logger.info(
            "session_actor_turn_submission_deferred",
            session_id=self.session_id,
            run_id=op.run_id,
        )

    async def _admit_turn_start(self, op: TurnStartOp) -> ChatTurnAdmission | None:
        async with self._turn_admission_lock:
            return await self._admit_turn_start_locked(op)

    async def _admit_turn_start_locked(
        self, op: TurnStartOp
    ) -> ChatTurnAdmission | None:
        if self._closed:
            raise ChatTurnControlError("SESSION_CLOSED", "thread session is closed")
        if op.run_id is None:
            op = replace(op, run_id=new_turn_id())
        input_items = op.input_items or ({"type": "text", "text": op.query},)
        if op.intent_resume is None:
            existing = await self._turn_control.input_admission(
                user_id=op.user_id or self.owner_user_id,
                thread_id=self.session_id,
                client_user_message_id=op.client_user_message_id,
                input_items=input_items,
            )
            if existing is not None:
                return existing
        executor_occupied = self.has_active_turn
        if executor_occupied and self._active_turn_finalizing:
            return None
        active = await self._turn_control.active_turn(
            user_id=op.user_id or self.owner_user_id,
            thread_id=self.session_id,
        )
        resuming_canonical_turn = (
            active is not None
            and not executor_occupied
            and op.intent_resume is not None
            and active.id == op.run_id
        )
        if active is not None and not resuming_canonical_turn:
            if op.queue_if_busy:
                return None
            try:
                admission = await self._turn_control.steer(
                    user_id=op.user_id or self.owner_user_id,
                    thread_id=self.session_id,
                    expected_turn_id=active.id,
                    client_user_message_id=op.client_user_message_id,
                    input_items=input_items,
                    thread_metadata=await self._prepare_thread_runtime_config(op),
                    prepare_inputs=lambda: self._prepare_input_attachments(input_items),
                )
                if not admission.replayed and admission.turn.id != active.id:
                    raise AssertionError(
                        "steered turn identity changed during admission"
                    )
            except ChatTurnControlError as exc:
                if exc.code == "NO_ACTIVE_TURN" and self.has_active_turn:
                    self._active_turn_finalizing = True
                    return None
                raise
            if not admission.replayed:
                self._pending_input_activity.set()
            return admission
        if executor_occupied:
            self._active_turn_finalizing = True
            return None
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
            raise ChatTurnControlError(
                "TURN_START_FAILED",
                str(exc).strip() or "turn admission failed",
            ) from exc
        op = replace(op, runtime_metadata=runtime_metadata)
        assert op.run_id is not None
        if op.intent_resume is None:
            admission = await self._turn_control.admit_start(
                checkpoint=IntentFrontierCheckpoint(
                    phase="admitted",
                    run_id=op.run_id,
                    session_id=self.session_id,
                    user_id=op.user_id or self.owner_user_id,
                    actor=op.actor,
                    query=op.query,
                    provider=op.provider,
                    provider_model=op.provider_model,
                    provider_options=op.provider_options,
                    runtime_metadata=runtime_metadata,
                    frontier_index=0,
                ),
                lease_id=lease_id,
                kind=(
                    "automation" if op.surface.startswith("automation.") else "regular"
                ),
                client_user_message_id=op.client_user_message_id,
                input_items=input_items,
                thread_metadata=await self._prepare_thread_runtime_config(op),
                prepare_inputs=lambda: self._prepare_input_attachments(input_items),
            )
            if admission.replayed:
                return admission
            turn = admission.turn
        else:
            turn = await self._turn_control.active_turn(
                user_id=op.user_id or self.owner_user_id,
                thread_id=self.session_id,
            )
            if turn is None or turn.id != op.run_id:
                raise ChatTurnControlError(
                    "RECOVERY_TURN_NOT_FOUND",
                    "durable intent has no matching active turn",
                    data={"turnId": op.run_id},
                )
            admission = ChatTurnAdmission(turn=turn)
        self._active_run_id = turn.id
        self._active_turn_finalizing = False
        self._active_turn = asyncio.create_task(
            self._run_turn(op),
            name=f"session-turn-{self.session_id}",
        )
        return admission

    async def _steer_turn(self, op: TurnSteerOp) -> ChatTurnAdmission:
        self._assert_actor(op.actor)
        admission = await self._turn_control.steer(
            user_id=op.user_id,
            thread_id=self.session_id,
            expected_turn_id=op.expected_turn_id,
            client_user_message_id=op.client_user_message_id,
            input_items=op.input_items,
            prepare_inputs=lambda: self._prepare_input_attachments(op.input_items),
        )
        if not admission.replayed:
            self._pending_input_activity.set()
        return admission

    @contextlib.asynccontextmanager
    async def _prepare_input_attachments(self, input_items):
        """Prepare and compensate under the turn-control admission owner.

        Filesystem workers outlive cancellation of their awaiter. Resolve their
        preparation before compensation and before releasing the admission lock.
        Once this context succeeds, a COMMIT transport failure is uncertain:
        retain the immutable files until the durable receipt can be reconciled.
        """
        preparation = asyncio.create_task(self._commit_attachments(input_items))
        try:
            committed = await asyncio.shield(preparation)
        except asyncio.CancelledError:
            committed = await preparation
            await self._rollback_attachments(committed)
            raise
        try:
            yield
        except BaseException:
            await self._rollback_attachments(committed)
            raise

    async def _commit_attachments(
        self,
        input_items: tuple[dict[str, Any], ...],
    ) -> frozenset[str]:
        source_ids = _chat_attachment_source_ids(input_items)
        if not source_ids:
            return frozenset()
        if self._attachment_workspace is None:
            raise ChatTurnControlError(
                "ATTACHMENT_WORKSPACE_UNAVAILABLE",
                "Chat attachment workspace is unavailable",
            )
        committed = await self._attachment_workspace.commit_staged_session_data_files(
            owner_id=self.owner_user_id,
            session_id=self.session_id,
            source_ids=source_ids,
        )
        return frozenset(committed)

    async def _rollback_attachments(self, source_ids: frozenset[str]) -> None:
        if not source_ids or self._attachment_workspace is None:
            return
        await self._attachment_workspace.rollback_session_data_files(
            owner_id=self.owner_user_id,
            session_id=self.session_id,
            source_ids=source_ids,
        )

    async def _admission_runtime_metadata(
        self,
        op: TurnStartOp,
        runtime_metadata: dict[str, Any],
    ) -> dict[str, Any]:
        if op.run_id is None:
            raise ValueError("Turn admission requires a stable run identity")
        if op.intent_resume is not None:
            TurnContextSnapshot.from_resume_snapshot(
                run_id=op.run_id,
                query=op.query,
                provider=op.provider,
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
            provider=op.provider,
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
            input_items=op.input_items,
            surface=op.surface,
            extra_metadata=runtime_metadata,
        ).to_resume_snapshot()

    async def _run_turn(self, op: TurnStartOp) -> None:
        from vestry.runtime.turn_coordinator import InteractionPersistenceReceipt

        persistence_receipt = InteractionPersistenceReceipt()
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
                "client_user_message_id": op.client_user_message_id,
                "user_id": self.owner_user_id,
                "session_id": self.session_id,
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
        turn_seq = 0
        turn_events: list[RuntimeStreamEvent] = []
        terminal_intent_action: str | None = None
        initial_input_published = False
        self._active_run_id = run_id
        if run_id is not None and intent_lease_id is not None:
            self._start_intent_lease_heartbeat(
                run_id=run_id,
                lease_id=intent_lease_id,
            )
        try:
            # Reconcile the previous executor's unknown append before allocating
            # source sequences for its continuation. The store returns the same
            # committed records if only the acknowledgement was lost.
            await self._flush(run_id)
            turn_seq = await self._next_seq_for_run(run_id) if run_id is not None else 0
            self._next_abort_seq = turn_seq
            if turn_seq and run_id is not None:
                await self._chat_protocol.check_resume(
                    user_id=self.owner_user_id, thread_id=self.session_id, run_id=run_id
                )
            from vestry.application.services.ledger_commands.context import (
                command_request_scope,
            )

            runtime_metadata = op.runtime_metadata or {}
            if (
                runtime_metadata.get("turn_resume_schema_version")
                != TURN_RESUME_SCHEMA_VERSION
            ):
                raise ValueError("turn execution requires admitted runtime context")
            actor_tz = str(runtime_metadata["timezone"])
            business_date = str(runtime_metadata["business_date"])
            with (
                responses_transport_scope(self._responses_transport),
                command_input_scope(self._pending_input_activity),
                actor_timezone_scope(actor_tz),
                command_request_scope(
                    session_id=self.session_id,
                    actor=op.actor,
                ),
            ):
                if op.intent_resume is not None and run_id is not None:
                    persisted = await self._store.list_events(
                        run_id=run_id,
                        user_id=self.owner_user_id,
                    )
                    if any(
                        record.event.get("event") == "run_started"
                        for record in persisted
                    ):
                        initial_records = (
                            await self._turn_control.publish_initial_input(
                                user_id=op.user_id or self.owner_user_id,
                                thread_id=self.session_id,
                                turn_id=run_id,
                            )
                        )
                        await self._deliver_records(list(initial_records))
                        initial_input_published = True
                async for event in self._open_turn_stream(
                    op,
                    actor_timezone=actor_tz,
                    business_date=business_date,
                    sequence_start=turn_seq,
                    persistence_receipt=persistence_receipt,
                ):
                    if run_id is None:
                        run_id = event.run_id
                    elif event.run_id != run_id:
                        raise SessionEventSequenceInvariantError(
                            "Vestry Loop changed run identity: "
                            f"expected {run_id!r}, received {event.run_id!r}"
                        )
                    # The in-flight Turn is already present in chat_turns, so it
                    # is part of this thread's canonical replay snapshot.
                    self._active_run_id = run_id
                    turn_seq = self._advance_event_sequence(
                        event,
                        expected=turn_seq,
                    )
                    self._next_abort_seq = turn_seq
                    turn_events.append(event)
                    # A successful terminal is the commit marker for the typed
                    # transcript.  Persist both in one store transaction before
                    # subscribers can observe ``run_completed``.
                    if isinstance(event, RunCompletedEvent):
                        await self._commit_terminal(
                            run_id=run_id,
                            query=op.query,
                            input_items=op.input_items,
                            events=turn_events,
                            terminal=event,
                            intent_lease_id=intent_lease_id,
                        )
                        terminal_intent_action = "complete"
                    elif isinstance(event, (RunInterruptedEvent, RunFailedEvent)):
                        # Interrupted and failed Loop outcomes are already
                        # durable terminals, not exceptions that reach the
                        # outer handler.
                        # Persist it first, then retire the private frontier so
                        # a dead run cannot retain a claimed lease until the
                        # next process reconciliation.
                        await self._commit_terminal(
                            run_id=run_id,
                            query=op.query,
                            input_items=op.input_items,
                            events=turn_events,
                            terminal=event,
                            intent_lease_id=intent_lease_id,
                        )
                        terminal_intent_action = "abandon"
                    elif not isinstance(event, AnswerDocumentEvent):
                        await self._enqueue_event(event)
                        if (
                            isinstance(event, RunStartedEvent)
                            and not initial_input_published
                        ):
                            initial_records = (
                                await self._turn_control.publish_initial_input(
                                    user_id=op.user_id or self.owner_user_id,
                                    thread_id=self.session_id,
                                    turn_id=run_id,
                                )
                            )
                            await self._deliver_records(list(initial_records))
                            initial_input_published = True
                await self._flush(run_id)
                # Exhausting the coordinator generator is part of the commit:
                # it persists ``rag_conversations`` after yielding the terminal.
                # Retiring the intent before that point lets its heartbeat see
                # a missing lease, cancel this task, and strand a completed run
                # without its interaction row.
                if terminal_intent_action is not None and run_id is not None:
                    if (
                        terminal_intent_action == "complete"
                        and not persistence_receipt.persisted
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
                try:
                    await self._flush(run_id)
                except Exception as flush_error:
                    if await self._handle_turn_failure(
                        run_id,
                        flush_error,
                        intent_lease_id=intent_lease_id,
                    ):
                        self._schedule_continuation_recovery(0.05)
                    raise asyncio.CancelledError from flush_error
                preserve_pending = self._intent_lease_lost_run_id == run_id
                cancel_requested = self._intent_cancel_requested_run_id == run_id
                if self._closed:
                    try:
                        # The intent owns resumability. A public Questions row
                        # does not keep the stopped executor's lease alive.
                        preserve_pending = await self._intent_store.exists_active(
                            user_id=self.owner_user_id,
                            session_id=self.session_id,
                            run_id=run_id,
                        )
                        if preserve_pending and intent_lease_id is not None:
                            await self._release_intent_checkpoint(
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
        except ChatTurnNeedsContinuation:
            # The atomic finish decision kept this turn active. Resume its last
            # accepted frontier; completed tool receipts remain owned by this run.
            if run_id is not None:
                await self._stop_intent_lease_heartbeat_and_wait()
                await self._release_intent_checkpoint(
                    run_id=run_id,
                    lease_id=intent_lease_id,
                )
                self._schedule_continuation_recovery(0)
        except Exception as exc:
            if not isinstance(exc, _InteractionPersistencePending):
                logger.exception(
                    "session_actor_turn_failed",
                    session_id=self.session_id,
                    run_id=run_id,
                    user_id=self.owner_user_id,
                    stage="session_actor",
                    error=str(exc),
                )
            if run_id is not None and await self._handle_turn_failure(
                run_id,
                exc,
                intent_lease_id=intent_lease_id,
            ):
                self._schedule_continuation_recovery(0.05)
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
            await self._finish_active_executor()

    async def _handle_turn_failure(
        self,
        run_id: str,
        exc: Exception,
        *,
        intent_lease_id: str | None,
    ) -> bool:
        """Retire or release one failed executor without replaying its failed write.

        A pending append/delivery has an unresolved outcome. Recovery reconciles
        its stable source identities before resuming the durable tool frontier.
        A definitively rejected append has already left the queue in `_flush`.
        """
        await self._stop_intent_lease_heartbeat_and_wait()
        if isinstance(exc, ChatRunEventInvariantError):
            await self._abandon_intent_checkpoint(
                run_id=run_id, lease_id=intent_lease_id
            )
            raise exc
        recover = bool(self._pending or self._pending_delivery) or (
            is_retryable_intent_failure(exc) and intent_lease_id is not None
        )
        if recover:
            await self._release_intent_checkpoint(
                run_id=run_id, lease_id=intent_lease_id
            )
        else:
            await self._abandon_intent_checkpoint(
                run_id=run_id, lease_id=intent_lease_id
            )
            if isinstance(exc, ProjectionRejection):
                await self._emit_failed(
                    run_id, message=str(exc), code=ProjectionRejection.code
                )
            else:
                await self._emit_failed(run_id, message=str(exc))
        return recover

    async def _finish_active_executor(
        self,
        *,
        permission_continuation: bool = False,
    ) -> None:
        """Release this executor and drain every immediately admissible successor."""

        current = asyncio.current_task()
        async with self._turn_admission_lock:
            if self._active_turn is not current:
                return
            self._active_turn = None
            self._active_run_id = None
            self._active_turn_finalizing = False
            if permission_continuation:
                self._active_permission_call_id = None
            self.last_active_at = time.monotonic()
            if self._closed:
                return
            if self._deferred_permission_continuations:
                self._start_tool_permission_continuation(
                    self._deferred_permission_continuations.popleft()
                )
                return
            await self._admit_next_deferred_turn_locked()

    async def _admit_next_deferred_turn_locked(self) -> None:
        while self._deferred_turns and not self._closed:
            deferred = self._deferred_turns.popleft()
            try:
                admission = await self._admit_turn_start_locked(deferred.op)
            except ChatTurnControlError as exc:
                if deferred.completion is not None and not deferred.completion.done():
                    deferred.completion.set_result(SessionSubmissionResult(error=exc))
                continue
            except Exception as exc:
                logger.warning(
                    "session_actor_deferred_turn_failed",
                    session_id=self.session_id,
                    run_id=deferred.op.run_id,
                    error=str(exc),
                )
                if deferred.completion is not None and not deferred.completion.done():
                    deferred.completion.set_result(
                        SessionSubmissionResult(
                            error=ChatTurnControlError(
                                "INTERNAL_ERROR",
                                "deferred turn admission failed",
                            )
                        )
                    )
                continue
            if admission is None:
                self._deferred_turns.appendleft(deferred)
                return
            if deferred.completion is not None and not deferred.completion.done():
                deferred.completion.set_result(
                    SessionSubmissionResult(
                        result={
                            "turn": admission.turn.wire(),
                            "replayed": admission.replayed,
                        }
                    )
                )
                if self.has_active_turn:
                    continue
            return

    def _turn_input_runtime(self, *, run_id: str | None, user_id: str | None):
        """One inbox source shared by normal, intent and permission execution."""
        recovered_inputs: tuple[PendingTurnInput, ...] = ()

        async def _pending_input_source() -> tuple[PendingTurnInput, ...]:
            nonlocal recovered_inputs
            if run_id is None:
                return ()
            accepted = await self._turn_control.drain_pending_inputs(
                user_id=user_id or self.owner_user_id,
                thread_id=self.session_id,
                turn_id=run_id,
            )
            await self._deliver_records(list(accepted.records))
            ready = (
                *recovered_inputs,
                *tuple(
                    PendingTurnInput(
                        client_user_message_id=item.client_user_message_id,
                        input=item.input,
                        ordinal=item.ordinal,
                        item_id=f"{item.turn_id}:user:{item.ordinal}",
                    )
                    for item in accepted.inputs
                ),
            )
            recovered_inputs = ()
            return ready

        async def prepare_resume(payload: dict[str, Any]) -> dict[str, Any]:
            nonlocal recovered_inputs
            assert run_id is not None
            prepared, recovered_inputs = await self._restore_committed_inputs(
                payload=payload, run_id=run_id, user_id=user_id
            )
            return prepared

        return (
            SignalledPendingTurnInputSource(
                drain=_pending_input_source, activity=self._pending_input_activity
            ),
            prepare_resume,
        )

    def _open_turn_stream(
        self,
        op: TurnStartOp,
        *,
        actor_timezone: str | None = None,
        business_date: str | None = None,
        sequence_start: int,
        persistence_receipt: InteractionPersistenceReceipt,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        input_source, prepare_resume = self._turn_input_runtime(
            run_id=op.run_id, user_id=op.user_id
        )

        common = {
            "provider": op.provider,
            "provider_model": op.provider_model,
            "provider_options": op.provider_options,
            "actor": op.actor,
            "user_id": op.user_id,
            "current_route": op.current_route,
            "active_ledger_id": op.active_ledger_id,
            "enable_web_search": op.enable_web_search,
            "input_items": [dict(item) for item in op.input_items],
            "_run_id": op.run_id,
            "_runtime_metadata": op.runtime_metadata,
            "_preparation_started_at_ns": op.received_at_ns,
            "_actor_timezone": actor_timezone,
            "_business_date": business_date,
            "_sequence_start": sequence_start,
            "_persistence_receipt": persistence_receipt,
            "_pending_input_source": (
                input_source if not op.surface.startswith("automation.") else None
            ),
        }
        if op.intent_resume is not None:

            async def recover():
                payload = await prepare_resume(op.intent_resume)
                async for event in self._coordinator.stream(
                    query=op.query,
                    session_id=self.session_id,
                    mentions=[dict(m) for m in op.mentions],
                    _surface=op.surface,
                    _intent_resume=payload,
                    **common,
                ):
                    yield event

            return recover()
        return self._coordinator.stream(
            query=op.query,
            session_id=self.session_id,
            mentions=[dict(m) for m in op.mentions],
            _surface=op.surface,
            **common,
        )

    async def _restore_committed_inputs(
        self, *, payload: dict[str, Any], run_id: str, user_id: str | None = None
    ) -> tuple[dict[str, Any], tuple[PendingTurnInput, ...]]:
        """Reconcile the saved consumption cursor with the canonical input inbox."""
        payload = dict(payload)
        committed = await self._turn_control.committed_inputs(
            user_id=user_id or self.owner_user_id,
            thread_id=self.session_id,
            turn_id=run_id,
        )
        steers = tuple(item for item in committed if item.ordinal > 0)
        state = ResponsesLoopState.from_payload(payload.get("loop_state"))
        consumed = state.consumed_input_ordinal if state is not None else 0
        if consumed is None:
            client_id_counts = Counter(item.client_user_message_id for item in steers)
            represented_ids = {
                item.item_id
                for item in state.response_items
                if getattr(item, "item_id", None)
            }
            represented_client_ids = {
                item.client_user_message_id
                for item in state.response_items
                if getattr(item, "client_user_message_id", None)
            }
            consumed = 0
            unseen = False
            for item in steers:
                represented = (
                    f"{item.turn_id}:user:{item.ordinal}" in represented_ids
                    or (
                        item.client_user_message_id is not None
                        and client_id_counts[item.client_user_message_id] == 1
                        and item.client_user_message_id in represented_client_ids
                    )
                )
                if represented and not unseen:
                    consumed = item.ordinal
                    continue
                # An old compacted projection can omit already-consumed inputs;
                # an anonymous old message cannot be matched by identity at all.
                if (
                    represented
                    or state.compaction_count
                    or item.client_user_message_id is None
                    or client_id_counts[item.client_user_message_id] != 1
                ):
                    raise ChatTurnControlError(
                        "LEGACY_INPUT_CONSUMPTION_UNKNOWN",
                        "This saved turn cannot safely restore earlier inputs. "
                        "Its history is retained; start a new turn to continue.",
                    )
                unseen = True
            payload["loop_state"] = state.updated(
                consumed_input_ordinal=consumed
            ).to_payload()
        return payload, tuple(
            PendingTurnInput(
                client_user_message_id=item.client_user_message_id,
                input=item.input,
                ordinal=item.ordinal,
                item_id=f"{item.turn_id}:user:{item.ordinal}",
            )
            for item in steers
            if item.ordinal > consumed
        )

    def _completed_response_items(
        self,
        *,
        completed: RunCompletedEvent,
        provider_visible_query: str,
        input_items: tuple[dict[str, Any], ...] = (),
    ) -> list[ModelRolloutItem]:
        run_id = completed.run_id
        document = completed.output.document
        if document.visibility != "user":
            return []
        text = model_visible_answer_text(document, completed.output.attribution)
        if not provider_visible_query.strip() or not text:
            return []
        internal_items = [
            validate_response_item(item) for item in completed.rollout_response_items
        ]
        identity = completed.final_response_identity
        return [
            response_item_from_message(
                role="user",
                content=provider_message_content_from_chat_input(
                    input_items,
                    fallback_text=provider_visible_query,
                ),
                run_id=run_id,
            ),
            *internal_items,
            response_item_from_message(
                role="assistant",
                content=text,
                run_id=run_id,
                response_id=identity.response_id,
                memory_citation=identity.memory_citation,
                phase="final_answer",
                item_id=identity.item_id,
                output_index=identity.output_index,
                provider_turn=identity.provider_turn,
                native_provider=identity.native_provider,
                provider_item=identity.provider_item,
            ),
        ]

    async def _commit_terminal(
        self,
        *,
        run_id: str,
        query: str,
        input_items: tuple[dict[str, Any], ...] = (),
        events: list[RuntimeStreamEvent],
        terminal: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
        intent_lease_id: str | None = None,
    ) -> None:
        if isinstance(terminal, RunInterruptedEvent) and self._active_run_id in (
            None,
            run_id,
        ):
            stop = self._stop_workspace(run_id)
            if stop is not None:
                try:
                    await asyncio.shield(stop)
                finally:
                    if stop.done() and self._workspace_stop == (run_id, stop):
                        self._workspace_stop = None
        await self._persist_partial_text(run_id)
        outcomes = await self._analysis_outcomes(
            user_id=self.owner_user_id, thread_id=self.session_id, turn_ids=(run_id,)
        )
        terminal = terminal.model_copy(
            update={"analysis_outcomes": outcomes.get(run_id, {})}
        )
        if not input_items:
            load_initial_input = getattr(
                self._turn_control,
                "initial_input_items",
                None,
            )
            if callable(load_initial_input):
                input_items = await load_initial_input(
                    user_id=self.owner_user_id,
                    thread_id=self.session_id,
                    turn_id=run_id,
                )
        provider_visible_query = await self._provider_visible_query(
            run_id=run_id, fallback=query, events=events
        )
        preceding_events: tuple[AnswerDocumentEvent, ...] = ()
        if isinstance(terminal, RunCompletedEvent):
            # The final body becomes public only with its typed model transcript
            # and successful terminal. Stop before this transaction publishes none.
            preceding_events = tuple(
                event for event in events if isinstance(event, AnswerDocumentEvent)
            )
            items = self._completed_response_items(
                completed=terminal,
                provider_visible_query=provider_visible_query,
                input_items=input_items,
            )
        else:
            try:
                checkpoint = await self._intent_store.read_terminal_snapshot(
                    user_id=self.owner_user_id,
                    session_id=self.session_id,
                    run_id=run_id,
                )
            except DurableIntentCorruption as exc:
                # Corrupt recovery state must never be executed or prevent the
                # truthful terminal and committed user inputs from being saved.
                logger.error(
                    "terminal_checkpoint_invalid", run_id=run_id, error=str(exc)
                )
                checkpoint = None
            internal_items = list(terminal.rollout_response_items)
            frontier = terminal.attribution_frontier
            if checkpoint is not None:
                internal_items = list(checkpoint.response_items)
                if checkpoint.attribution_frontier is not None:
                    frontier = checkpoint.attribution_frontier
            terminal = terminal.model_copy(update={"attribution_frontier": frontier})
            items = [validate_response_item(item) for item in internal_items]
            content = provider_message_content_from_chat_input(
                input_items, fallback_text=provider_visible_query
            )
            if content:
                items.insert(
                    0,
                    response_item_from_message(
                        role="user", content=content, run_id=run_id
                    ),
                )
            items.append(
                response_item_from_message(
                    role="user",
                    content=(
                        TURN_ABORTED_CONTEXT_MARKER
                        if isinstance(terminal, RunInterruptedEvent)
                        else TURN_FAILED_CONTEXT_MARKER
                    ),
                    run_id=run_id,
                )
            )
        try:
            records = await self._turn_control.commit_terminal(
                turn_id=run_id,
                thread_id=self.session_id,
                user_id=self.owner_user_id,
                items=items,
                terminal=terminal,
                intent_lease_id=intent_lease_id,
                **({"preceding_events": preceding_events} if preceding_events else {}),
            )
        except ChatTurnControlError as exc:
            if exc.code != "TURN_INTERRUPTED":
                raise
            # The durable Stop latch won the lifecycle lock before publication.
            # Reuse the existing cancellation cleanup, including tool teardown.
            self._intent_cancel_requested_run_id = run_id
            raise asyncio.CancelledError from exc
        if self._active_run_id == run_id:
            self._active_turn_finalizing = True
        try:
            await self._deliver_records(records)
            discard_approvals = getattr(
                self._coordinator, "discard_tool_approvals_for_run", None
            )
            if callable(discard_approvals):
                await discard_approvals(
                    session_id=self.session_id,
                    run_id=run_id,
                    user_id=self.owner_user_id,
                )
        except BaseException:
            # The terminal/raw rows are already durable. Re-run the one
            # idempotent canonical projector on this resident actor as well as
            # on restart, so a post-commit delivery failure cannot strand the
            # client in an inProgress state until process replacement.
            if not self._closed:
                self._schedule_continuation_recovery(0.05)
            raise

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
            event_names=("run_started",),
        )
        for record in records:
            original_input = record.event.get("input")
            if isinstance(original_input, str) and original_input.strip():
                return original_input
        return fallback

    def _stop_workspace(self, run_id: str) -> asyncio.Task[None] | None:
        if self._attachment_workspace is None:
            return None
        if self._workspace_stop is None or self._workspace_stop[0] != run_id:
            stop = asyncio.create_task(
                self._attachment_workspace.cancel_session(
                    owner_id=self.owner_user_id, session_id=self.session_id
                )
            )
            self._workspace_stop = run_id, stop
        return self._workspace_stop[1]

    async def _request_interrupt(
        self,
        turn_id: str,
    ) -> None:
        """Latch cancellation; responses are ordered by subscriber queues."""

        with ledger_owner_scope(self.owner_user_id):
            active = await self._turn_control.request_interrupt(
                user_id=self.owner_user_id,
                thread_id=self.session_id,
                turn_id=turn_id,
            )
            if active is None:
                if not turn_id:
                    self._resolve_interrupt_responses("")
                    return
                raise ChatTurnControlError(
                    "NO_ACTIVE_TURN",
                    "no active turn to interrupt",
                )

            run_id = active.id
            status = await self._intent_store.request_cancellation(
                user_id=self.owner_user_id,
                session_id=self.session_id,
                run_id=run_id,
            )
            if status is None:
                terminal_name = await self._terminal_event_name(run_id)
                if (
                    terminal_name is not None
                    or self._intent_cancel_requested_run_id == run_id
                ):
                    if not turn_id or terminal_name is not None:
                        self._resolve_interrupt_responses(turn_id)
                    return
                raise ChatTurnControlError(
                    "INTERRUPT_FENCE_NOT_FOUND",
                    "active turn has no cancellation fence",
                    data={"turnId": run_id},
                )

            if not turn_id:
                self._resolve_interrupt_responses("")
            target = self._active_turn
            if (
                status == "claimed"
                and self._active_run_id == run_id
                and target is not None
                and not target.done()
            ):
                # Submit cancellation immediately, as Codex does. Tool cleanup
                # is joined before the actor publishes the interrupted terminal.
                if (
                    target.cancelling()
                    or self._intent_cancel_requested_run_id == run_id
                ):
                    return
                self._intent_cancel_requested_run_id = run_id
                self._stop_workspace(run_id)
                target.cancel()
            elif await self._intent_store.abandon_unclaimed_cancellation(
                user_id=self.owner_user_id,
                session_id=self.session_id,
                run_id=run_id,
            ):
                await self._emit_aborted(run_id, reason="interrupted")
            else:
                # A remote/crashed owner may still hold a valid lease. Stop
                # fences new work now; reconcile once that lease expires.
                states = await self._intent_store.list_states(
                    user_id=self.owner_user_id,
                    session_id=self.session_id,
                )
                for state in states:
                    if state.run_id == run_id:
                        self._schedule_continuation_recovery(
                            state.retry_after_seconds or 0.05
                        )
                        break

    def _resolve_interrupt_responses(self, turn_id: str) -> None:
        """Release the RPCs waiting for this turn."""

        for subscriber in tuple(self._subscribers):
            try:
                subscriber.resolve_interrupts(turn_id)
            except SessionSubscriberClosed:
                self._subscribers.discard(subscriber)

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
                    run_id=state.run_id,
                )

    async def _resolve_tool_permission(self, op: ToolPermissionOp) -> None:
        # Fast path: when the original turn is still alive, notify the
        # in-process waiter and let that stream continue. If the user
        # interrupted/refreshed after the permission request, the waiter is
        # gone; fall back to a detached continuation built from the persisted
        # pending permission snapshot.
        waiter = asyncio.get_running_loop().create_future()
        waiters = self._tool_permission_resolution_waiters.setdefault(
            op.call_id,
            set(),
        )
        waiters.add(waiter)
        try:
            try:
                result = await self._coordinator.resolve_tool_permission(
                    session_id=self.session_id,
                    call_id=op.call_id,
                    approved=op.approved,
                    actor=op.actor,
                    user_id=op.user_id,
                    answers=op.answers,
                )
            except KeyError as exc:
                logger.info(
                    "session_actor_permission_missing",
                    session_id=self.session_id,
                    call_id=op.call_id,
                )
                raise ChatTurnControlError(
                    "TOOL_PERMISSION_NOT_FOUND",
                    "pending tool permission was not found",
                    data={"callId": op.call_id},
                ) from exc
            except ChatTurnControlError:
                raise
            except Exception as exc:
                logger.warning(
                    "session_actor_permission_resolve_failed",
                    session_id=self.session_id,
                    call_id=op.call_id,
                    error=str(exc),
                )
                raise ChatTurnControlError(
                    "TOOL_PERMISSION_RESOLUTION_FAILED",
                    "tool permission could not be durably resolved",
                    data={"callId": op.call_id},
                ) from exc

            if result.get("status") == "continuation_required":
                self._start_tool_permission_continuation(op)
            await self._wait_for_tool_permission_resolution_publication(
                op.call_id,
                waiter,
            )
        finally:
            waiters.discard(waiter)
            if not waiters:
                self._tool_permission_resolution_waiters.pop(op.call_id, None)
            if not waiter.done():
                waiter.cancel()

    async def _wait_for_tool_permission_resolution_publication(
        self,
        call_id: str,
        waiter: asyncio.Future[None],
    ) -> None:
        try:
            await asyncio.wait_for(
                asyncio.shield(waiter),
                timeout=_TOOL_PERMISSION_PUBLICATION_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            raise ChatTurnControlError(
                "TOOL_PERMISSION_RESOLUTION_NOT_PUBLISHED",
                "tool permission resolution was not durably published",
                data={"callId": call_id},
            ) from exc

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
        from vestry.runtime.turn_coordinator import InteractionPersistenceReceipt

        persistence_receipt = InteractionPersistenceReceipt()
        run_id: str | None = None
        intent_lease_id: str | None = None
        turn_seq = 0
        self._next_abort_seq = 0
        turn_events: list[RuntimeStreamEvent] = []
        stream: AsyncGenerator[RuntimeStreamEvent, None] | None = None
        terminal_intent_action: Literal["complete", "release", "abandon"] | None = None
        next_permission_pending = False
        from vestry.application.services.ledger_commands.context import (
            command_request_scope,
        )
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
            # Recovery can fail while validating or taking over the private
            # checkpoint.  Seed the synthetic-terminal emitter from the
            # already-persisted public stream before either operation so the
            # failure terminal cannot collide with run_started or the blocker.
            await self._flush(run_id)
            turn_seq = await self._next_seq_for_run(run_id)
            self._next_abort_seq = turn_seq
            if await self._has_terminal_event(run_id):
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
                return
            intent_claim = await self._intent_store.claim_for_tool_continuation(
                user_id=owner_id,
                session_id=self.session_id,
                run_id=run_id,
                call_id=op.call_id,
                continuation_lease_id=intent_lease_id,
            )
            if intent_claim is None:
                active = await self._turn_control.active_turn(
                    user_id=owner_id,
                    thread_id=self.session_id,
                )
                if (
                    active is not None
                    and active.id == run_id
                    and active.interrupt_requested
                ):
                    # Stop won between the permission claim and intent takeover.
                    # Release the claim and use the same interrupt path; this
                    # is not a retryable continuation failure.
                    await self._release_tool_permission_continuation_claim(
                        op, user_id=owner_id
                    )
                    await self._request_interrupt(run_id)
                    return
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
            self._active_run_id = run_id
            await self._chat_protocol.check_resume(
                user_id=self.owner_user_id, thread_id=self.session_id, run_id=run_id
            )
            with (
                responses_transport_scope(self._responses_transport),
                command_input_scope(self._pending_input_activity),
                ledger_owner_scope(owner_id),
                actor_timezone_scope(actor_tz),
                command_request_scope(
                    session_id=self.session_id,
                    actor=op.actor,
                ),
            ):
                input_source, prepare_resume = self._turn_input_runtime(
                    run_id=run_id, user_id=owner_id
                )
                resolution_published = await self._store.has_permission_resolution(
                    run_id=run_id,
                    session_id=self.session_id,
                    user_id=self.owner_user_id,
                    call_id=op.call_id,
                )
                stream = self._coordinator.resolve_tool_permission_stream(
                    session_id=self.session_id,
                    call_id=op.call_id,
                    approved=op.approved,
                    actor=op.actor,
                    user_id=op.user_id,
                    answers=op.answers,
                    _intent_lease_id=intent_lease_id,
                    _intent_frontier_index=intent_claim.checkpoint.frontier_index,
                    _sequence_start=turn_seq,
                    _persistence_receipt=persistence_receipt,
                    _pending_input_source=input_source,
                    _prepare_input_resume=prepare_resume,
                    _resolution_already_published=resolution_published,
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
                        turn_events.append(event)
                        if isinstance(event, RunCompletedEvent):
                            await self._commit_terminal(
                                run_id=run_id,
                                query="Tool permission resolved.",
                                events=turn_events,
                                terminal=event,
                                intent_lease_id=intent_lease_id,
                            )
                            terminal_intent_action = "complete"
                        elif isinstance(
                            event,
                            (RunInterruptedEvent, RunFailedEvent),
                        ):
                            await self._commit_terminal(
                                run_id=run_id,
                                query="Tool permission resolved.",
                                events=turn_events,
                                terminal=event,
                                intent_lease_id=intent_lease_id,
                            )
                            # Every publicly committed RunFailed is an immutable
                            # terminal, irrespective of the client-facing
                            # retryable hint. Same-run recovery is valid only
                            # before a terminal is published.
                            terminal_intent_action = "abandon"
                        elif not isinstance(event, AnswerDocumentEvent):
                            if isinstance(event, ToolPermissionRequestEvent):
                                next_permission_pending = True
                            await self._enqueue_event(event)
                finally:
                    await stream.aclose()
                await self._flush(run_id)
            if (
                terminal_intent_action == "complete"
                and not persistence_receipt.persisted
                and not await self._ensure_completed_interaction_persisted(run_id)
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
                try:
                    await self._flush(run_id)
                except Exception as flush_error:
                    recovered = await self._handle_turn_failure(
                        run_id,
                        flush_error,
                        intent_lease_id=intent_lease_id,
                    )
                    await self._release_tool_permission_continuation_claim(
                        op, user_id=owner_id
                    )
                    if recovered:
                        self._schedule_continuation_recovery(0.05)
                    raise asyncio.CancelledError from flush_error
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
                recovered = await self._handle_turn_failure(
                    run_id,
                    exc,
                    intent_lease_id=intent_lease_id,
                )
                if recovered:
                    await self._release_tool_permission_continuation_claim(
                        op,
                        user_id=owner_id,
                    )
                    self._schedule_continuation_recovery(0.05)
                else:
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
            await self._finish_active_executor(permission_continuation=True)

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

    def transient_notifications(self) -> tuple[dict[str, Any], ...]:
        """Resident active text, captured once after a subscriber's durable replay.

        Offsets let the same subscriber discard buffered deltas covered by this
        snapshot without moving its durable replay cursor.
        """
        return tuple(
            item.notification(self.session_id, text="".join(item.chunks), offset=0)
            for parts in self._transient_text.values()
            for item in parts.values()
        )

    async def _enqueue_event(self, event: RuntimeStreamEvent) -> None:
        if isinstance(event, (AssistantMessageDeltaEvent, ReasoningDeltaEvent)):
            item_id = (
                event.item_id
                if isinstance(event, AssistantMessageDeltaEvent)
                else event.window_id
            )
            key = (event.run_id, item_id)
            parts = self._transient_text.setdefault(key, {})
            index = (
                event.summary_index if isinstance(event, ReasoningDeltaEvent) else None
            )
            item = parts.get(index)
            if item is None:
                item = _TransientText(event=event)
                parts[index] = item
            offset = item.length
            item.event = event
            item.chunks.append(event.delta)
            # Browser string offsets count UTF-16 code units, not code points.
            item.length += len(event.delta.encode("utf-16-le")) // 2
            self._broadcast(
                item.notification(self.session_id, text=event.delta, offset=offset)
            )
            if isinstance(event, AssistantMessageDeltaEvent):
                run_latency_registry.mark(event.run_id, "agent_message_broadcast")
            return

        if isinstance(event, ReasoningWindowCompletedEvent):
            key = (event.run_id, event.window_id)
            parts = self._transient_text.get(key)
            if event.finish_reason == "content_filter":
                # A subscriber reconnecting while the seal is being persisted
                # must not receive a provider-withdrawn draft.
                self._transient_text.pop(key, None)
                event = event.model_copy(update={"text": "", "summary_parts": ()})
            elif parts:
                content = parts.get(None)
                event = event.model_copy(
                    update={
                        "text": "".join(content.chunks) if content else "",
                        "summary_parts": tuple(
                            (index, "".join(parts[index].chunks))
                            for index in sorted(i for i in parts if i is not None)
                        ),
                    }
                )
        self._pending.append(event)
        # Item/lifecycle facts remain durable before publication. Text deltas
        # above are resident notifications, never database transactions.
        await self._flush(event.run_id)

    async def _persist_partial_text(self, run_id: str) -> None:
        """Keep interrupted/unclosed items as one full-text durable snapshot."""
        keys = [key for key in self._transient_text if key[0] == run_id]
        snapshots = [
            part.event.model_copy(
                update={
                    "delta": "".join(part.chunks),
                    "text_offset": 0,
                }
            )
            for key in keys
            for part in self._transient_text[key].values()
        ]
        self._pending.extend(sorted(snapshots, key=lambda event: event.sequence))
        for key in keys:
            del self._transient_text[key]
        await self._flush(run_id)

    async def _flush(self, run_id: str | None) -> None:
        if run_id is None:
            return
        async with self._flush_lock:
            if not self._pending:
                if self._pending_delivery:
                    await self._deliver_records([])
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
            except BaseException as exc:
                if not is_permanent_event_write_failure(exc):
                    # Unknown outcomes and transient rejections retain source identity.
                    self._pending = [*events, *self._pending]
                self._reject_tool_permission_publication_waiters(events, exc)
                raise
            try:
                await self._deliver_records(records)
            except BaseException as exc:
                self._reject_tool_permission_publication_waiters(events, exc)
                raise

    def _reject_tool_permission_publication_waiters(
        self,
        events: list[RuntimeStreamEvent],
        cause: BaseException,
    ) -> None:
        for event in events:
            if not isinstance(event, ToolPermissionResolvedEvent):
                continue
            waiters = self._tool_permission_resolution_waiters.pop(
                event.call_id,
                set(),
            )
            for waiter in waiters:
                if waiter.done():
                    continue
                waiter.set_exception(
                    ChatTurnControlError(
                        "TOOL_PERMISSION_RESOLUTION_PUBLICATION_FAILED",
                        "tool permission resolution could not be published",
                        data={"callId": event.call_id},
                    )
                )
        if any(isinstance(event, ToolPermissionResolvedEvent) for event in events):
            logger.warning(
                "session_actor_permission_publication_failed",
                session_id=self.session_id,
                error=str(cause),
            )

    async def _deliver_records(self, records: list[ChatRunEventRecord]) -> None:
        observed: list[ChatRunEventRecord] = []
        rejection = None
        try:
            async with self._delivery_lock:
                if self._pending_delivery:
                    # A later caller may already have committed raw records while
                    # this batch was failing. Recover that bounded unprojected
                    # backlog too, before any later record can overtake it.
                    unprojected = await self._turn_control.unprojected_events(
                        user_id=self.owner_user_id, thread_id=self.session_id
                    )
                    by_sequence = {
                        record.global_seq: record
                        for record in (*self._pending_delivery, *unprojected, *records)
                    }
                    records = [by_sequence[seq] for seq in sorted(by_sequence)]
                if not records:
                    return
                self._pending_delivery = records
                projected = await self._chat_protocol.project_batch(
                    records,
                    user_id=self.owner_user_id,
                    thread_id=self.session_id,
                )
                # Complete async cleanup before the synchronous fan-out. A
                # cancellation here leaves the whole batch available for retry.
                interrupted = tuple(
                    record.run_id
                    for record, canonical_records in projected
                    if record.event.get("event") == "run_interrupted"
                    and any(
                        item.sequence > self._last_seq for item in canonical_records
                    )
                )
                await self._repair_interrupted_tool_permissions(interrupted)
                for record, canonical_records in projected:
                    rejected = next(
                        (
                            item
                            for item in canonical_records
                            if item.record_kind == "error"
                            and item.payload.get("projectionRejected")
                        ),
                        None,
                    )
                    if (
                        rejected
                        and record.run_id == self._active_run_id
                        and not self._active_turn_finalizing
                    ):
                        rejection = ProjectionRejection(
                            rejected.payload["error"]["message"]
                        )
                    fresh = [
                        item
                        for item in canonical_records
                        if item.sequence > self._last_seq
                    ]
                    if not fresh:
                        continue
                    _record_persisted_latency_milestone(record)
                    for canonical in fresh:
                        self._last_seq = canonical.sequence
                        notification = protocol_record_notification(canonical)
                        if notification is None:
                            continue
                        self._broadcast(
                            {
                                "type": "protocol_record",
                                "seq": canonical.sequence,
                                "data": notification,
                            }
                        )
                        if notification.get("method") == "item/agentMessage/delta":
                            run_latency_registry.mark(
                                record.run_id, "agent_message_broadcast"
                            )
                    if rejected:
                        continue
                    if record.event.get("event") == "tool_permission_resolved":
                        call_id = record.event.get("call_id")
                        if isinstance(call_id, str):
                            for waiter in self._tool_permission_resolution_waiters.pop(
                                call_id, set()
                            ):
                                if not waiter.done():
                                    waiter.set_result(None)
                    event_name = record.event.get("event")
                    if event_name in {"run_completed", "run_interrupted", "run_failed"}:
                        self._resolve_interrupt_responses(record.run_id)
                    if event_name == "reasoning_window_completed":
                        self._transient_text.pop(
                            (record.run_id, record.event["window_id"]), None
                        )
                    elif event_name == "assistant_message" and (
                        record.event.get("phase") == "commentary"
                        or record.event.get("status") == "retracted"
                    ):
                        self._transient_text.pop(
                            (record.run_id, record.event["item_id"]), None
                        )
                    observed.append(record)
                processed = {record.global_seq for record in records}
                self._pending_delivery = [
                    record
                    for record in self._pending_delivery
                    if record.global_seq not in processed
                ]
        except BaseException:
            # A committed caller can be cancelled while waiting for this lock.
            # Preserve its source records too; the current owner removes only
            # the sources it actually finishes, never another waiting batch.
            by_sequence = {
                record.global_seq: record
                for record in (*self._pending_delivery, *records)
            }
            self._pending_delivery = [by_sequence[seq] for seq in sorted(by_sequence)]
            if not self._closed:
                self._schedule_continuation_recovery(0.05)
            raise
        for record in observed:
            # Optional observers consume the already-persisted record after
            # its canonical notification. They are not terminal participants
            # and cannot hold back answer deltas or terminal UI state.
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

        if rejection is not None:
            raise rejection

    def _broadcast(self, message: dict[str, Any]) -> None:
        for subscriber in tuple(self._subscribers):
            try:
                subscriber.put(message)
            except SessionSubscriberClosed:
                self._subscribers.discard(subscriber)

    async def _emit_synthetic_terminal(
        self,
        event: RunCompletedEvent | RunInterruptedEvent | RunFailedEvent,
    ) -> None:
        await self._flush(event.run_id)
        if await self._terminal_event_name(event.run_id):
            return
        event = event.model_copy(update={
            "sequence": max(event.sequence, await self._next_seq_for_run(event.run_id))
        })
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
        terminal = emitter.emit(
            RunInterruptedEvent,
            reason=reason,
            usage=usage_snapshot.usage if usage_snapshot is not None else None,
            provider_model=(
                usage_snapshot.provider_model if usage_snapshot is not None else None
            ),
            provider_attempts=(
                usage_snapshot.provider_attempts
                if usage_snapshot is not None
                else ProviderAttemptSummary()
            ),
        )
        await self._emit_synthetic_terminal(terminal)

    async def _emit_failed(
        self,
        run_id: str,
        *,
        message: str,
        retryable: bool = False,
        code: str = "SESSION_TURN_FAILED",
    ) -> None:
        usage_snapshot = run_usage_registry.get(run_id)
        emitter = RunEventEmitter(
            run_id=run_id,
            start_sequence=self._next_abort_seq,
        )
        await self._emit_synthetic_terminal(
            emitter.emit(
                RunFailedEvent,
                error=RunError(
                    code=code,
                    message=message.strip() or "Session turn failed",
                    retryable=retryable,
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

    async def _reconcile_running_turns(self) -> None:
        """Recover durable continuations before aborting stale running turns."""

        if self._closed:
            return
        try:
            # Repair only the raw events whose atomic canonical append did not
            # finish. This includes committed terminals, not just active turns.
            # Existing history retains its original projection and semantics.
            pending_records = await self._turn_control.unprojected_events(
                user_id=self.owner_user_id,
                thread_id=self.session_id,
            )
            # Even an empty unprojected result can have a resident failed batch:
            # the canonical append may have committed before its ack was lost.
            await self._deliver_records(pending_records)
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
                event_run_ids = await self._store.running_run_ids(
                    self.session_id,
                    user_id=self.owner_user_id,
                )
                active_turn = await self._turn_control.active_turn(
                    user_id=self.owner_user_id,
                    thread_id=self.session_id,
                )
                # Another executor may have committed and projected the terminal
                # before our lease-expiry wakeup.
                waiting = {
                    turn_id
                    for subscriber in self._subscribers
                    for turn_id in subscriber.pending_interrupts
                    if turn_id
                }
                for turn_id in waiting:
                    if (
                        active_turn is None or turn_id != active_turn.id
                    ) and await self._terminal_event_name(turn_id) is not None:
                        self._resolve_interrupt_responses(turn_id)
                run_ids = list(
                    dict.fromkeys(
                        [
                            *event_run_ids,
                            *([active_turn.id] if active_turn is not None else []),
                        ]
                    )
                )
        except Exception as exc:
            logger.warning(
                "session_actor_reconcile_failed",
                session_id=self.session_id,
                error=str(exc),
            )
            raise
        with ledger_owner_scope(self.owner_user_id):
            # The turn already owns the durable Stop decision. Honor it before
            # any permission/intent recovery, including a crash before its
            # execution fence was written. No second recovery state is needed.
            if active_turn is not None and active_turn.interrupt_requested:
                await self._request_interrupt(active_turn.id)
                return
            live_intent_states = []
            terminal_run_ids: set[str] = set()
            terminal_repair_pending = False
            for state in intent_states:
                terminal_name = await self._terminal_event_name(state.run_id)
                if terminal_name is not None:
                    terminal_run_ids.add(state.run_id)
                    if terminal_name != "run_completed":
                        await self._intent_store.abandon(
                            user_id=self.owner_user_id,
                            session_id=self.session_id,
                            run_id=state.run_id,
                            lease_id=None,
                        )
                        continue
                    # The canonical terminal and transcript commit won the
                    # race. Retire the private checkpoint only after canonical
                    # interaction history is present (or repaired from events).
                    if await self._ensure_completed_interaction_persisted(state.run_id):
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
                            run_id=state.run_id,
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
                    # The private durable continuation is written before the
                    # public blocker.  Seeing only the public request after a
                    # restart means recovery is impossible; preserving it
                    # leaves a clickable question attached to a run that no
                    # backend worker can ever resume.
                    logger.warning(
                        "session_actor_reconcile_orphaned_permission_interrupted",
                        session_id=self.session_id,
                        run_id=run_id,
                    )
                try:
                    await self._chat_protocol.check_resume(
                        user_id=self.owner_user_id,
                        thread_id=self.session_id,
                        run_id=run_id,
                    )
                except ProjectionRejection as exc:
                    await self._emit_failed(run_id, message=str(exc), code=exc.code)
                else:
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
                    # The claim already abandoned the corrupted frontier, so
                    # nothing stale can be replayed. Automation attempts are
                    # marked retryable: the automation bridge reads the flag
                    # and requeues one brand-new attempt from admission.
                    # Interactive sessions stay fail-closed for the user.
                    is_automation_attempt = is_automation_attempt_run_id(state.run_id)
                    logger.error(
                        "session_actor_intent_checkpoint_corrupt",
                        session_id=self.session_id,
                        run_id=state.run_id,
                        automation_attempt=is_automation_attempt,
                        error=str(exc),
                    )
                    await self._emit_failed(
                        state.run_id,
                        message=(
                            "The saved analysis state failed integrity validation. "
                            "The corrupted checkpoint was discarded and this run "
                            + (
                                "will be retried from the beginning."
                                if is_automation_attempt
                                else "could not be resumed; start the request again."
                            )
                        ),
                        retryable=is_automation_attempt,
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
                await self._start_turn(
                    TurnStartOp(
                        kind="turn/start",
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
                        enable_web_search=(metadata.get("web_search_enabled") is True),
                        mentions=mentions,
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
                # The completed transcript is durable. Leave room for the
                # history store to recover before replaying the entire transcript.
                retry_delays.append(30.0)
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
                        if await self._intent_store.cancellation_requested(
                            user_id=self.owner_user_id,
                            session_id=self.session_id,
                            run_id=run_id,
                            lease_id=lease_id,
                        ):
                            if (
                                await self._has_terminal_event(run_id)
                                or self._intent_cancel_requested_run_id == run_id
                            ):
                                return
                            self._intent_cancel_requested_run_id = run_id
                            active = self._active_turn
                            if (
                                active is not None
                                and not active.done()
                                and not active.cancelling()
                            ):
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
            logger.exception(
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
            return bool(
                await self._intent_store.abandon(
                    user_id=self.owner_user_id,
                    session_id=self.session_id,
                    run_id=run_id,
                    lease_id=lease_id,
                )
            )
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
            event_names=("tool_permission_request", "tool_permission_resolved"),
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
        return await self._terminal_event_name(run_id) is not None

    async def _terminal_event_name(self, run_id: str) -> str | None:
        return await self._store.terminal_event_name(
            run_id=run_id, user_id=self.owner_user_id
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
        return await self._store.next_event_sequence(
            run_id=run_id, user_id=self.owner_user_id
        )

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
        terminal_commit_participant: ChatTerminalCommitParticipant | None = None,
        attachment_workspace: ChatAttachmentWorkspace | None = None,
        automation_heartbeat: AutomationHeartbeat | None = None,
        automation_heartbeat_interval_seconds: float = 60.0,
        grace_seconds: float = _DEFAULT_GRACE_SECONDS,
        eviction_interval_seconds: float = 60.0,
    ) -> None:
        self._coordinator = coordinator
        self._event_store = event_store
        self._proposal_service = proposal_service
        self._event_listener = event_listener
        self._attachment_workspace = attachment_workspace
        self._automation_heartbeat = automation_heartbeat
        self._automation_heartbeat_interval = max(
            0.001, automation_heartbeat_interval_seconds
        )
        self._grace_seconds = grace_seconds
        self._eviction_interval = eviction_interval_seconds
        event_memory = getattr(event_store, "_memory", None)
        self._turn_control: ChatTurnControl = (
            PostgresChatTurnControl(
                memory=event_memory,
                event_store=event_store,
                terminal_commit_participant=terminal_commit_participant,
            )
            if event_memory is not None
            else InMemoryChatTurnControl(
                intent_store=NullDurableIntentCheckpointStore(),
                event_store=event_store,
            )
        )
        self._actors: dict[tuple[str, str], SessionActor] = {}
        self._lock = asyncio.Lock()
        self._eviction_task: asyncio.Task[None] | None = None
        self._automation_heartbeat_tasks: dict[str, asyncio.Task[None]] = {}
        self._background_online_users: Callable[[], tuple[str, ...]] | None = None
        self._closed = False
        self._shutdown_task: asyncio.Task[None] | None = None

    def set_background_availability(
        self, online_users: Callable[[], tuple[str, ...]]
    ) -> None:
        self._background_online_users = online_users

    async def suspend_automations(self, user_id: str) -> None:
        """Quiesce existing actors, retaining their durable intent and tool receipts."""
        async with self._lock:
            keys = [
                key
                for key in self._actors
                if key[0] == user_id
                and canonical_automation_attempt_session_id(key[1]) is not None
            ]
            actors = [self._actors.pop(key) for key in keys]
        for actor in actors:
            if actor._active_run_id is not None:
                task = self._automation_heartbeat_tasks.pop(actor._active_run_id, None)
                if task is not None:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
            await actor.close()

    async def get_or_create(
        self,
        session_id: str,
        *,
        owner_user_id: str,
    ) -> SessionActor:
        from vestry.application.services.account_lifecycle import account_is_resetting

        async with self._lock:
            if self._closed:
                raise SessionManagerClosedError("Session manager is shutting down")
            if account_is_resetting(owner_user_id):
                raise ChatTurnControlError(
                    "ACCOUNT_RESETTING", "Account reset is in progress"
                )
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
                    turn_control=self._turn_control,
                    attachment_workspace=self._attachment_workspace,
                    grace_seconds=self._grace_seconds,
                )
                self._actors[key] = actor
        await actor.ensure_started()
        return actor

    async def close_for_delete(self, session_id: str, *, owner_user_id: str) -> None:
        """Retire an idle resident actor before its owned rows are deleted."""

        key = (owner_user_id, session_id)
        async with self._lock:
            actor = self._actors.get(key)
            if actor is None:
                return
            if actor.has_active_turn:
                raise ChatTurnControlError(
                    "ACTIVE_TURN",
                    "cannot delete a thread with an active turn",
                )
            self._actors.pop(key, None)
        await actor.close()

    async def recover_durable_intents(
        self, *, user_id: str | None = None, automation_only: bool = False
    ) -> int:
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
        eligible = [
            session
            for session in sessions
            if (user_id is None or session.user_id == user_id)
            and (
                not automation_only
                or canonical_automation_attempt_session_id(session.session_id)
            )
            and (
                self._background_online_users is None
                or canonical_automation_attempt_session_id(session.session_id) is None
                or session.user_id in self._background_online_users()
            )
        ]
        for session in eligible:
            await self.get_or_create(
                session.session_id,
                owner_user_id=session.user_id,
            )
        if eligible:
            logger.info(
                "session_manager_durable_recovery_started",
                session_count=len(eligible),
            )
        return len(eligible)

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
            TurnStartOp(
                kind="turn/start",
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
                if (
                    self._background_online_users is not None
                    and user_id not in self._background_online_users()
                ):
                    return
                heartbeat = self._automation_heartbeat
                if heartbeat is None:
                    return
                lifecycle_records = await self._persisted_lifecycle_records(
                    chat_run_id=chat_run_id,
                    user_id=user_id,
                )
                has_terminal = any(
                    record.event.get("event")
                    in {"run_completed", "run_interrupted", "run_failed"}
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
        self._closed = True
        if self._shutdown_task is None:
            self._shutdown_task = asyncio.create_task(
                self._shutdown_impl(), name="session-manager-shutdown"
            )
        await asyncio.shield(self._shutdown_task)

    async def _shutdown_impl(self) -> None:
        maintenance = list(self._automation_heartbeat_tasks.values())
        if self._eviction_task is not None:
            maintenance.append(self._eviction_task)
        for task in maintenance:
            task.cancel()
        async with self._lock:
            actors = list(self._actors.values())
            self._actors.clear()
        self._automation_heartbeat_tasks.clear()
        # Start every actor's owned close operation together. A slow or failed
        # actor must not leave the others running against closing providers/DB.
        results = await asyncio.gather(
            *(actor.close() for actor in actors),
            *maintenance,
            return_exceptions=True,
        )
        failures = [
            result
            for result in results[: len(actors)]
            if isinstance(result, BaseException)
        ]
        if failures:
            raise SessionManagerCloseError(
                f"{len(failures)} session(s) could not finish shutdown"
            ) from failures[0]


__all__ = [
    "SessionActor",
    "SessionEventSequenceInvariantError",
    "SessionManager",
    "SessionOp",
    "SessionSubscriber",
    "SessionSubscriberClosed",
    "ThreadForkOp",
    "ThreadRevertOp",
    "ToolPermissionOp",
    "TurnInterruptOp",
    "TurnStartOp",
    "TurnSteerOp",
]
