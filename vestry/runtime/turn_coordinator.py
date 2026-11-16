from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from vestry.application.services.session_titles import SessionTitleService
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.history import read_persisted_run_snapshot
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import (
    ToolResultProofPersistenceResult,
    ToolResultProofRef,
    ToolResultSnapshot,
    persist_tool_result_snapshot_with_retry,
)
from vestry.automation.session_identity import automation_attempt_title
from vestry.infrastructure.runtime_store import Interaction, RuntimeStore
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    merge_user_answers_into_arguments,
)
from vestry.orchestrator.tool_contract import ToolApprovalResolutionContext
from vestry.orchestrator.tool_display import (
    build_tool_call_display,
    build_tool_permission_request_display,
    build_tool_permission_resolved_display,
    build_tool_result_display,
)
from vestry.orchestrator.tool_invocation import validated_discovery_grant
from vestry.orchestrator.tool_outcome import (
    ToolOutcome,
    function_call_output,
    permission_payload,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
    PermissionDecision,
    ToolPermissionContext,
    build_default_tool_policy_engine,
    prepare_tool_permission,
)
from vestry.orchestrator.tool_pool import (
    ToolExecutionSnapshot,
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
    tool_pool_request_from_payload,
    tool_pool_request_payload,
)
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
    project_tool_event_output,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import (
    ToolRuntimeState,
    merge_tool_runtime_state_payloads,
)
from vestry.orchestrator.tool_scheduler import (
    BufferedToolCall,
    SchedulerEvent,
    SchedulerPermissionRequest,
    SchedulerToolResult,
    SchedulerToolStart,
    ToolSchedulerV2,
)
from vestry.plugins.platform import runtime as plugin_runtime
from vestry.runtime import (
    ArtifactEvent,
    ArtifactPayload,
    ProviderAttemptSummary,
    ReasoningDeltaEvent,
    ReasoningWindowCompletedEvent,
    ReasoningWindowStartedEvent,
    RunCompletedEvent,
    RunError,
    RunFailedEvent,
    RunStartedEvent,
    RuntimeStreamEvent,
    ToolCallEvent,
    ToolExecutionGroup,
    ToolPermissionRequestEvent,
    ToolPermissionResolvedEvent,
    ToolResultEvent,
    WorkActivityEvent,
    merge_artifact_payloads,
)
from vestry.runtime.accounting_barrier import (
    AccountingJob,
    RunAccountingBarrierStore,
    accounting_barrier_store_for,
    open_accounting_manifest,
)
from vestry.runtime.durable_intent import (
    DurableIntentCheckpointStore,
    DurableIntentLeaseLost,
    NullDurableIntentCheckpointStore,
    is_retryable_intent_failure,
)
from vestry.runtime.json_types import thaw_json_object, thaw_json_value
from vestry.runtime.loop.context import TurnContextSnapshot
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.models import (
    PendingTurnInputSource,
    TurnOutcome,
    TurnRequest,
    TurnRoute,
    TurnStatus,
)
from vestry.runtime.loop_state import ResponsesLoopState
from vestry.runtime.model_routing import (
    UserModelPreferences,
    load_user_model_preferences,
    preferences_scope,
)
from vestry.runtime.permission_session import (
    DurableToolContinuationClaim,
    DurableToolContinuationLeaseLost,
    DurableToolContinuationState,
    PermissionSession,
)
from vestry.runtime.provider_credentials import (
    load_actor_provider_credentials,
    provider_credentials_scope,
)
from vestry.runtime.provider_transport import responses_transport_scope
from vestry.runtime.providers.contracts import ProviderName
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.skills.registry import get_skill_registry

if TYPE_CHECKING:
    from vestry.runtime.loop.engine import VestryLoop
    from vestry.runtime.model_routing import ModelPreferencesRepository

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _ResumedToolCallCompleted:
    pending_tool_outputs: tuple[dict[str, Any], ...]
    attribution_snapshot: AttributionRunSnapshot
    pending_permission_requests: tuple[dict[str, Any], ...] = ()
    deferred_calls: tuple[BufferedToolCall, ...] = ()


@dataclass(frozen=True, slots=True)
class _ResumedToolCallFailed:
    error: BaseException


@dataclass(slots=True)
class _TurnProducerState:
    request: TurnRequest | None = None
    context: TurnContextSnapshot | None = None
    model_preferences: UserModelPreferences | None = None
    provider_credentials: dict[str, str] | None = None


@dataclass(frozen=True, slots=True)
class _PostTerminalJobPlan:
    job_kind: str
    task_name: str
    operation: Callable[[], Awaitable[None]]


@dataclass(slots=True)
class InteractionPersistenceReceipt:
    """Run-scoped acknowledgement of the coordinator's completed history write."""

    persisted: bool = False


@dataclass(frozen=True, slots=True)
class _InteractionPersistenceResult:
    persisted: bool
    interaction: Interaction | None = None


def _automation_session_registration(
    metadata: Mapping[str, Any] | None,
) -> dict[str, str] | None:
    if not isinstance(metadata, Mapping):
        return None
    automation_id = metadata.get("automation_id")
    attempt_id = metadata.get("automation_attempt_id")
    if not isinstance(automation_id, str) or not isinstance(attempt_id, str):
        return None
    raw_name = metadata.get("automation_name")
    name = (
        raw_name.strip()
        if isinstance(raw_name, str) and raw_name.strip()
        else "Automation"
    )
    raw_started = metadata.get("automation_started_at")
    started_at: datetime | None = None
    if isinstance(raw_started, str) and raw_started.strip():
        try:
            started_at = datetime.fromisoformat(raw_started.replace("Z", "+00:00"))
        except ValueError:
            started_at = None
    if started_at is None:
        started_at = datetime.now(UTC)
    raw_attempt_no = metadata.get("automation_attempt_no")
    attempt_no = raw_attempt_no if isinstance(raw_attempt_no, int) else 1
    raw_timezone = metadata.get("automation_timezone")
    title_timezone = (
        raw_timezone.strip()
        if isinstance(raw_timezone, str) and raw_timezone.strip()
        else None
    )
    return {
        "title": automation_attempt_title(
            automation_name=name,
            started_at=started_at,
            attempt_no=attempt_no,
            timezone=title_timezone,
        ),
        "source_kind": "automation",
        "automation_id": automation_id,
        "automation_name": name,
        "automation_run_id": str(metadata.get("automation_run_id") or ""),
        "automation_attempt_id": attempt_id,
    }


def _normalize_provider(provider: str | None) -> ProviderName:
    if not isinstance(provider, str) or not (normalized := provider.strip().lower()):
        raise ValueError("turn provider must not be blank")
    try:
        return ProviderName(normalized)
    except ValueError as exc:
        supported = ", ".join(candidate.value for candidate in ProviderName)
        raise ValueError(
            f"unsupported turn provider {provider!r}; supported providers: {supported}"
        ) from exc


def _merge_discovery_grants_from_prepared_outputs(
    tool_runtime_state: ToolRuntimeState,
    prepared_outputs: Iterable[dict[str, Any]],
    *,
    loop_state: ResponsesLoopState,
    tool_registry: ToolExecutionSnapshot,
) -> None:
    capability_registry = tool_registry.registry
    search_def = capability_registry.get("tool_search")
    if search_def is None:
        return
    response_item_rows = loop_state.response_items
    search_calls: dict[str, tuple[int, dict[str, Any]]] = {}
    for response_item in response_item_rows:
        item = dict(response_item)
        if not (
            isinstance(item, Mapping)
            and item.get("type") == "function_call"
            and item.get("wire_tool_name") == "tool_search"
            and item.get("effective_tool_name") == "tool_search"
            and item.get("tool_ref") == search_def.tool_ref
            and isinstance(item.get("call_id"), str)
            and item.get("call_id")
        ):
            continue
        raw_arguments = item.get("arguments")
        try:
            parsed_arguments = (
                json.loads(raw_arguments)
                if isinstance(raw_arguments, str)
                else raw_arguments
            )
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed_arguments, dict):
            continue
        search_calls[str(item["call_id"])] = (
            int(item.get("provider_turn") or 0),
            parsed_arguments,
        )
    if not search_calls:
        return
    for prepared_output in prepared_outputs:
        if prepared_output.get("type") != "function_call_output":
            continue
        call_id = prepared_output.get("call_id")
        if not isinstance(call_id, str) or call_id not in search_calls:
            continue
        raw_output = prepared_output.get("output")
        if not isinstance(raw_output, str):
            continue
        try:
            parsed_output = json.loads(raw_output)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed_output, dict) or parsed_output.get("error") is True:
            continue
        if (
            parsed_output.get("catalog_revision")
            != capability_registry.discovery_catalog_revision
        ):
            continue
        search_turn, _search_arguments = search_calls[call_id]
        raw_grants = parsed_output.get("discovery_grants")
        if not isinstance(raw_grants, list):
            continue
        for raw_grant in raw_grants:
            if not isinstance(raw_grant, Mapping):
                continue
            grant = validated_discovery_grant(
                raw_grant=raw_grant,
                registry=capability_registry,
                discovered_at_turn=search_turn,
            )
            if grant is None:
                continue
            tool_runtime_state.grant_capability(grant)


def _failed_run_usage(run_id: str) -> dict[str, object | None]:
    snapshot = run_usage_registry.get(run_id)
    if snapshot is None:
        return {
            "usage": None,
            "provider_model": None,
            "provider_attempts": ProviderAttemptSummary(),
        }
    return {
        "usage": snapshot.usage,
        "provider_model": snapshot.provider_model,
        "provider_attempts": snapshot.provider_attempts,
    }


def _has_call_output(
    prepared_outputs: Iterable[dict[str, object]],
    *,
    call_id: str,
) -> bool:
    return any(
        output.get("type") == "function_call_output"
        and output.get("call_id") == call_id
        for output in prepared_outputs
        if isinstance(output, dict)
    )


def _session_title_excerpt(text: str) -> str:
    """Bound the assistant context sent to session-title generation."""
    summary = text.strip() or "Analysis complete."
    if len(summary) <= 300:
        return summary
    return f"{summary[:297].rstrip()}..."


def _loop_state_after_user_answer(
    loop_state: ResponsesLoopState,
    *,
    deferred_call_count: int,
) -> ResponsesLoopState:
    """Start a fresh tool-call budget after a real human answer."""

    return loop_state.updated(
        executed_tool_call_count=max(0, deferred_call_count),
    )


def _loop_state_with_tool_outputs(
    loop_state: ResponsesLoopState,
    outputs: Iterable[Mapping[str, Any]],
) -> ResponsesLoopState:
    """Commit cold-resume outputs into the canonical typed transcript state."""

    response_items = [dict(item) for item in loop_state.response_items]
    calls_by_id = {
        str(item["call_id"]): item
        for item in response_items
        if item.get("type") == "function_call"
        and isinstance(item.get("call_id"), str)
        and item.get("call_id")
    }
    recorded_outputs = {
        str(item["call_id"])
        for item in response_items
        if item.get("type") == "function_call_output"
        and isinstance(item.get("call_id"), str)
        and item.get("call_id")
    }
    for output in outputs:
        call_id = output.get("call_id")
        model_output = output.get("output")
        if (
            not isinstance(call_id, str)
            or not call_id
            or call_id in recorded_outputs
            or not isinstance(model_output, str)
            or not model_output
        ):
            continue
        call = calls_by_id.get(call_id)
        if call is None:
            continue
        response_items.append(
            {
                "type": "function_call_output",
                "call_id": call_id,
                "output": model_output,
                **{
                    key: value
                    for key, value in {
                        "run_id": call.get("run_id"),
                        "response_id": call.get("response_id"),
                        "item_id": f"{call.get('item_id') or call_id}:output",
                        "output_index": call.get("output_index"),
                        "provider_turn": call.get("provider_turn"),
                    }.items()
                    if value is not None
                },
            }
        )
        recorded_outputs.add(call_id)
    return loop_state.updated(response_items=response_items)


def _artifacts_from_events(
    events: Iterable[RuntimeStreamEvent],
    result: TurnOutcome,
) -> list[dict[str, object]] | None:
    candidates: list[ArtifactPayload] = []

    for event in events:
        if isinstance(event, ToolResultEvent):
            candidates.extend(event.artifacts)
            continue
        if isinstance(event, ArtifactEvent):
            candidates.append(event.artifact)

    if result.output is not None:
        candidates.extend(result.output.artifacts)

    artifacts = merge_artifact_payloads(candidates)
    return [artifact.model_dump(mode="json") for artifact in artifacts] or None


def _tool_permission_status(decision: str) -> str:
    if decision == "ask":
        return "pending"
    if decision == "deny":
        return "denied"
    if decision == "passthrough":
        return "passthrough"
    return "allowed"


def _runtime_event_interaction_kind(event: RuntimeStreamEvent) -> str:
    display = getattr(event, "display", None)
    if display is None or display.schema_version != 2:
        return "none"
    return str(display.interaction_kind or "none")


def _tool_permissions_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, object]] | None:
    snapshots: dict[str, dict[str, object]] = {}
    order: list[str] = []

    for event in events:
        if isinstance(event, ToolPermissionRequestEvent):
            snapshot = {
                "call_id": event.call_id,
                "tool_name": event.tool_name,
                "arguments": thaw_json_object(event.arguments),
                "decision": "ask",
                "status": "pending",
                "reason": event.reason,
                "matched_rule": event.matched_rule,
            }
        elif isinstance(event, ToolPermissionResolvedEvent):
            previous = snapshots.get(event.call_id)
            snapshot = {
                "call_id": event.call_id,
                "tool_name": event.tool_name,
                "arguments": (
                    thaw_json_object(previous.get("arguments", {}))
                    if previous and isinstance(previous.get("arguments"), Mapping)
                    else {}
                ),
                "decision": event.decision,
                "status": _tool_permission_status(event.decision),
                "reason": event.reason,
                "matched_rule": event.matched_rule,
            }
            if event.answers is not None:
                snapshot["arguments"] = {
                    **dict(snapshot["arguments"]),
                    "answers": {
                        str(key): str(value) for key, value in event.answers.items()
                    },
                }
        elif isinstance(event, ToolResultEvent):
            if (
                _runtime_event_interaction_kind(event) != "question"
                or event.status != "success"
            ):
                continue
            out_raw = event.output
            if out_raw is None:
                continue
            out_any = thaw_json_value(out_raw)
            if not isinstance(out_any, dict):
                continue
            answers_any = out_any.get("answers_by_id", out_any.get("answers"))
            if not isinstance(answers_any, dict):
                continue
            previous = snapshots.get(event.call_id)
            if previous is None:
                continue
            args = dict(thaw_json_object(previous.get("arguments", {})))
            args["answers"] = {str(k): str(v) for k, v in answers_any.items()}
            snapshot = {**previous, "arguments": args}
        else:
            continue

        if event.call_id not in snapshots:
            order.append(event.call_id)
        snapshots[event.call_id] = snapshot

    return [snapshots[call_id] for call_id in order] or None


def _proposal_groups_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, Any]] | None:
    """Collect latest proposal-group snapshots from typed proposal results."""
    by_gid: dict[str, dict[str, Any]] = {}
    for event in events:
        if not isinstance(event, ToolResultEvent):
            continue
        if event.status != "success":
            continue
        if _runtime_event_interaction_kind(event) != "proposal":
            continue
        out_raw = event.output
        if out_raw is None or not isinstance(out_raw, Mapping):
            continue
        out_any = thaw_json_value(out_raw)
        if not isinstance(out_any, dict):
            continue
        out: dict[str, Any] = out_any
        if out.get("kind") == "tool_result_reference":
            continue
        pg = out.get("proposal_group")
        if not isinstance(pg, dict):
            continue
        gid = pg.get("group_id")
        if isinstance(gid, str) and gid:
            by_gid[gid] = pg
    return list(by_gid.values()) if by_gid else None


def _reasoning_text_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> str | None:
    """Keep raw reasoning out of denormalized interaction snapshots.

    The append-only ``chat_run_events`` log remains the replay source for the
    dedicated Thinking UI; duplicating the text into interaction rows would
    create a second, divergent history contract.
    """
    del events
    return None


def _is_reasoning_runtime_event(event: RuntimeStreamEvent) -> bool:
    return isinstance(
        event,
        ReasoningWindowStartedEvent
        | ReasoningDeltaEvent
        | ReasoningWindowCompletedEvent,
    )


async def _cancel_and_join_turn_task(task: asyncio.Task[Any]) -> None:
    """Cancel an owned task, allow Codex's 100ms grace, then interrupt cleanup.

    asyncio has no Tokio hard-abort primitive. A second cancellation interrupts
    an awaited cleanup; joining still precedes the actor's terminal publication.
    """
    if not task.done():
        task.cancel()
        _, pending = await asyncio.wait((task,), timeout=0.1)
        if pending:
            task.cancel()
    with suppress(asyncio.CancelledError):
        await task


def _public_runtime_events(
    events: Iterable[RuntimeStreamEvent],
) -> tuple[RuntimeStreamEvent, ...]:
    return tuple(
        event
        for event in events
        if not _is_reasoning_runtime_event(event)
        and event.event != "assistant_message_delta"
    )


def _admission_route_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> TurnRoute | None:
    """Read the canonical route chosen by admission from the public journal."""

    for event in events:
        if not (
            isinstance(event, WorkActivityEvent)
            and event.activity_key == "matching_capabilities"
            and event.status in {"completed", "failed"}
        ):
            continue
        route = thaw_json_object(event.metadata).get("route")
        try:
            return TurnRoute(str(route))
        except ValueError:
            return None
    return None


def _tool_permission_interaction_metadata(
    *,
    call_id: str,
    tool_name: str,
    decision: str,
    approved: bool,
    reason: str | None,
    matched_rule: str | None,
) -> dict[str, object]:
    return {
        "call_id": call_id,
        "tool_name": tool_name,
        "decision": decision,
        "approved": approved,
        "reason": reason,
        "matched_rule": matched_rule,
    }


class TurnCoordinator:
    def __init__(
        self,
        *,
        loop: VestryLoop | Callable[[], VestryLoop],
        execution_ready: Callable[[], Awaitable[Any]] | None = None,
        memory_service: RuntimeStore | None = None,
        tool_permission_store: InMemoryToolPermissionStore | None = None,
        tool_result_store: FileToolResultStore | None = None,
        tool_registry_factory: Callable[[ToolPoolRequest], ToolExecutionSnapshot]
        | None = None,
        memories=None,
        session_title_service: SessionTitleService | None = None,
        background_tasks: set[asyncio.Task[Any]] | None = None,
        model_preferences_repository: ModelPreferencesRepository,
        intent_checkpoint_store: DurableIntentCheckpointStore | None = None,
        accounting_barrier_store: RunAccountingBarrierStore | None = None,
    ) -> None:
        self._loop_source = loop
        self._execution_ready = execution_ready
        self._memory_service = memory_service
        self._tool_permission_store = tool_permission_store
        self._permission_session = PermissionSession(
            store=tool_permission_store,
            memory_service=memory_service,
        )
        self._intent_store = intent_checkpoint_store or (
            DurableIntentCheckpointStore(memory=memory_service)
            if memory_service is not None
            else NullDurableIntentCheckpointStore()
        )
        self._tool_result_store = tool_result_store
        self._tool_registry_factory = tool_registry_factory
        self._memories = memories
        self._session_title_service = session_title_service
        self._model_preferences_repository = model_preferences_repository
        self._accounting_barrier_store = accounting_barrier_store or (
            accounting_barrier_store_for(memory_service)
            if memory_service is not None
            and callable(getattr(memory_service, "_connection", None))
            else None
        )
        # Caller-provided set so app shutdown can drain in-flight tasks
        # before exiting. ``None`` means "we'll keep our own private set"
        # which keeps unit tests + scripts working without extra wiring.
        self._background_tasks: set[asyncio.Task[Any]] = (
            background_tasks if background_tasks is not None else set()
        )

    @property
    def _loop(self) -> VestryLoop:
        return self._loop_source() if callable(self._loop_source) else self._loop_source

    async def _load_model_preferences(self, actor: str) -> UserModelPreferences:
        return await load_user_model_preferences(
            self._model_preferences_repository,
            actor=actor,
        )

    async def stream(
        self,
        *,
        query: str,
        session_id: str,
        provider: str | None,
        provider_model: str | None,
        actor: str,
        provider_options: dict[str, Any] | None = None,
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: list[dict[str, Any]] | None = None,
        input_items: list[dict[str, Any]] | None = None,
        _run_id: str | None = None,
        _surface: str = "agents.ws.turn_start",
        _runtime_metadata: Mapping[str, Any] | None = None,
        _intent_resume: Mapping[str, Any] | None = None,
        _preparation_started_at_ns: int | None = None,
        _actor_timezone: str | None = None,
        _business_date: str | None = None,
        _sequence_start: int = 0,
        _pending_input_source: PendingTurnInputSource | None = None,
        _persistence_receipt: InteractionPersistenceReceipt | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        if self._execution_ready is not None:
            await self._execution_ready()
        trace_run_id = _run_id or str(uuid.uuid4())
        preparation_started_at_ns = (
            _preparation_started_at_ns
            if _preparation_started_at_ns is not None
            else time.monotonic_ns()
        )
        start_metadata = thaw_json_object(_runtime_metadata or {})
        if mentions:
            start_metadata["mentions"] = [dict(mention) for mention in mentions]
        data_user_id = user_id or actor
        emitter = RunEventEmitter(
            run_id=trace_run_id,
            start_sequence=_sequence_start,
        )
        producer_state = _TurnProducerState()

        async def _produce() -> TurnOutcome:
            fallback_context = TurnContextSnapshot.from_chat_stream(
                run_id=trace_run_id,
                query=query,
                provider=_normalize_provider(provider),
                provider_model=provider_model,
                provider_options=provider_options,
                session_id=session_id,
                actor=actor,
                user_id=data_user_id,
                timezone=_actor_timezone,
                business_date=_business_date,
                current_route=current_route,
                active_ledger_id=active_ledger_id,
                enable_web_search=enable_web_search,
                mentions=mentions,
                input_items=input_items,
                surface=_surface,
                extra_metadata=_runtime_metadata,
            )
            producer_state.context = fallback_context
            producer_state.request = fallback_context.to_turn_request()
            if _sequence_start == 0 and _intent_resume is None:
                emitter.emit(
                    RunStartedEvent,
                    node="session",
                    input=query,
                    thread_id=session_id,
                    metadata=start_metadata,
                )
            try:
                if self._memory_service is not None:
                    try:
                        registration = _automation_session_registration(
                            _runtime_metadata
                        )
                        if registration is None:
                            await self._memory_service.register_session(
                                session_id,
                                user_id=data_user_id,
                            )
                        else:
                            await self._memory_service.register_session(
                                session_id,
                                user_id=data_user_id,
                                **registration,
                            )
                    except Exception as exc:
                        logger.warning("session_register_failed", error=str(exc))

                model_preferences = await self._load_model_preferences(actor)
                provider_credentials = await load_actor_provider_credentials(actor)
                producer_state.model_preferences = model_preferences
                producer_state.provider_credentials = provider_credentials
                if _sequence_start == 0 and _intent_resume is None:
                    with (
                        responses_transport_scope(None),
                        preferences_scope(model_preferences),
                        provider_credentials_scope(provider_credentials),
                    ):
                        if self._memories is not None and session_id and data_user_id:
                            self._memories.start(
                                data_user_id,
                                session_id,
                                ephemeral=bool(
                                    fallback_context.extra_metadata.get("ephemeral")
                                ),
                                is_root=not bool(
                                    fallback_context.extra_metadata.get("automation_id")
                                ),
                            )
                        await self._schedule_session_title_generation(
                            run_id=trace_run_id,
                            session_id=session_id,
                            user_id=data_user_id,
                            first_user_query=query,
                        )
                restored_tool_runtime_state = await self._restore_tool_runtime_state(
                    session_id,
                    user_id=data_user_id,
                )
                if _intent_resume is not None:
                    resume_tool_state = _intent_resume.get("tool_runtime_state")
                    turn_context = TurnContextSnapshot.from_resume_snapshot(
                        run_id=trace_run_id,
                        query=query,
                        provider=_normalize_provider(provider),
                        provider_model=provider_model,
                        session_id=session_id,
                        actor=actor,
                        user_id=data_user_id,
                        tool_runtime_state=(
                            resume_tool_state
                            if isinstance(resume_tool_state, Mapping)
                            else restored_tool_runtime_state
                        ),
                        intent_resume=_intent_resume,
                        extra_metadata=_runtime_metadata,
                    )
                else:
                    actor_timezone = _actor_timezone
                    if actor_timezone is None:
                        from vestry.application.services.profiles import ProfileService

                        actor_timezone = await ProfileService().get_timezone(
                            data_user_id
                        )
                    turn_context = TurnContextSnapshot.from_chat_stream(
                        run_id=trace_run_id,
                        query=query,
                        provider=_normalize_provider(provider),
                        provider_model=provider_model,
                        provider_options=provider_options,
                        session_id=session_id,
                        actor=actor,
                        user_id=data_user_id,
                        timezone=actor_timezone,
                        business_date=_business_date,
                        current_route=current_route,
                        active_ledger_id=active_ledger_id,
                        enable_web_search=enable_web_search,
                        mentions=mentions,
                        input_items=input_items,
                        surface=_surface,
                        tool_runtime_state=restored_tool_runtime_state,
                        extra_metadata=_runtime_metadata,
                    )
                request = turn_context.to_turn_request()
                producer_state.context = turn_context
                producer_state.request = request
                emitter.emit(
                    WorkActivityEvent,
                    node="session",
                    item_id=turn_context.work_activity_item_id("preparing"),
                    activity_key="preparing",
                    status="completed",
                    duration_ms=max(
                        0,
                        (time.monotonic_ns() - preparation_started_at_ns) // 1_000_000,
                    ),
                )
                await plugin_runtime.get_plugin_platform().prepare_skills(
                    turn_context.actor or "anonymous",
                    get_skill_registry(builtin_only=True),
                    scope_id=turn_context.active_ledger_id or "personal",
                )
                with turn_context.install_runtime_scopes(
                    model_preferences=model_preferences,
                    provider_credentials=provider_credentials,
                ):
                    return await self._loop.execute(
                        request,
                        emitter=emitter,
                        emit_started=False,
                        pending_input_source=_pending_input_source,
                    )
            except asyncio.CancelledError:
                error = RunError(
                    code="TURN_CANCELLED",
                    message="Vestry turn was cancelled during preparation.",
                    retryable=True,
                )
            except Exception as exc:
                logger.exception(
                    "turn_preparation_failed",
                    run_id=trace_run_id,
                    error=str(exc),
                )
                error = RunError(
                    code="TURN_PREPARATION_FAILED",
                    message=str(exc).strip() or "Vestry turn preparation failed",
                    retryable=False,
                )
            if emitter.terminal_event is None:
                emitter.emit(
                    RunFailedEvent,
                    node="session",
                    **_failed_run_usage(trace_run_id),
                    error=error,
                )
            assert producer_state.request is not None
            return TurnOutcome(
                request=producer_state.request,
                provider=None,
                status=TurnStatus.FAILED,
                events=emitter.events,
                error=error,
            )

        producer = asyncio.create_task(
            _produce(),
            name=f"turn-coordinator-{trace_run_id}",
        )
        public_events: list[RuntimeStreamEvent] = []
        completed_event: RunCompletedEvent | None = None
        try:
            async for event in emitter.stream():
                if (
                    _is_reasoning_runtime_event(event)
                    or event.event == "assistant_message_delta"
                ):
                    yield event
                    continue
                public_events.append(event)
                if isinstance(event, RunCompletedEvent):
                    completed_event = event
                    continue
                if (
                    isinstance(event, ToolPermissionRequestEvent)
                    and self._tool_permission_store is not None
                ):
                    request = producer_state.request
                    if request is None:
                        raise RuntimeError(
                            "Permission request emitted before turn preparation"
                        )
                    await self._persist_pending_interaction(
                        request,
                        events=tuple(public_events),
                    )
                    await self._permission_session.complete_resolved_for_events(
                        tuple(public_events),
                        session_id=session_id,
                        actor=actor,
                        user_id=data_user_id,
                    )
                    self._permission_session.clear_resolved(
                        tuple(public_events),
                        session_id=session_id,
                        actor=actor,
                    )
                yield event

            final_result = await producer
            request = producer_state.request
            turn_context = producer_state.context
            if request is None or turn_context is None:
                raise RuntimeError("Turn producer ended without canonical context")
            stream_events = tuple(public_events)
            interaction_persistence = await self._persist_interaction(
                request,
                final_result,
                events=stream_events,
            )
            if _persistence_receipt is not None:
                _persistence_receipt.persisted = (
                    final_result.status is TurnStatus.COMPLETED
                    and interaction_persistence.persisted
                )
            if final_result.status is TurnStatus.COMPLETED:
                await self._permission_session.complete_resolved_for_events(
                    stream_events,
                    session_id=session_id,
                    actor=actor,
                    user_id=data_user_id,
                )
                self._permission_session.clear_resolved(
                    stream_events,
                    session_id=session_id,
                    actor=actor,
                )
            # Consumers may close at the terminal. Persist history and consume
            # resolved permissions before exposing completion.
            if completed_event is not None:
                yield completed_event
            post_terminal_jobs: list[_PostTerminalJobPlan] = []
            if (
                final_result.status is TurnStatus.COMPLETED
                and interaction_persistence.persisted
                and self._loop.has_shadow_evaluation(final_result)
            ):
                post_terminal_jobs.append(
                    _PostTerminalJobPlan(
                        job_kind="shadow_evaluator",
                        task_name=f"shadow-evaluator-{request.run_id}",
                        operation=lambda: self._loop.run_shadow_evaluation(
                            final_result
                        ),
                    )
                )

            if post_terminal_jobs:
                model_preferences = producer_state.model_preferences
                provider_credentials = producer_state.provider_credentials
                if model_preferences is None or provider_credentials is None:
                    raise RuntimeError(
                        "Completed turn is missing its model preference snapshot"
                    )
                with (
                    preferences_scope(model_preferences),
                    provider_credentials_scope(provider_credentials),
                ):
                    await self._dispatch_post_terminal_jobs(
                        user_id=actor,
                        session_id=session_id,
                        run_id=request.run_id,
                        terminal_event=(
                            "run_completed"
                            if final_result.status is TurnStatus.COMPLETED
                            else "run_interrupted"
                            if final_result.status is TurnStatus.INTERRUPTED
                            else "run_failed"
                        ),
                        plans=post_terminal_jobs,
                    )
            else:
                await self._dispatch_post_terminal_jobs(
                    user_id=actor,
                    session_id=session_id,
                    run_id=request.run_id,
                    terminal_event=(
                        "run_completed"
                        if final_result.status is TurnStatus.COMPLETED
                        else "run_interrupted"
                        if final_result.status is TurnStatus.INTERRUPTED
                        else "run_failed"
                    ),
                    plans=(),
                )
        finally:
            await _cancel_and_join_turn_task(producer)

    async def resolve_tool_permission_stream(
        self,
        *,
        session_id: str,
        call_id: str,
        approved: bool,
        actor: str,
        user_id: str | None = None,
        answers: dict[str, str] | None = None,
        _intent_lease_id: str,
        _intent_frontier_index: int,
        _sequence_start: int = 0,
        _resolution_already_published: bool = False,
        _persistence_receipt: InteractionPersistenceReceipt | None = None,
        _pending_input_source: PendingTurnInputSource | None = None,
        _prepare_input_resume: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
        | None = None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        if self._execution_ready is not None:
            await self._execution_ready()
        if not _intent_lease_id.strip():
            raise ValueError("Detached tool continuation requires an intent lease")
        # Bind actor model preferences for the entire resumed turn: the
        # approved tool handler, loop resume, and post-terminal evaluation
        # all resolve the same model preference snapshot.
        model_preferences = await self._load_model_preferences(actor)
        provider_credentials = await load_actor_provider_credentials(actor)
        with (
            preferences_scope(model_preferences),
            provider_credentials_scope(provider_credentials),
        ):
            async for event in self._resolve_tool_permission_stream_impl(
                session_id=session_id,
                call_id=call_id,
                approved=approved,
                actor=actor,
                user_id=user_id,
                answers=answers,
                model_preferences=model_preferences,
                provider_credentials=provider_credentials,
                _intent_lease_id=_intent_lease_id,
                _intent_frontier_index=_intent_frontier_index,
                _sequence_start=_sequence_start,
                _resolution_already_published=_resolution_already_published,
                _persistence_receipt=_persistence_receipt,
                _pending_input_source=_pending_input_source,
                _prepare_input_resume=_prepare_input_resume,
            ):
                yield event

    async def _resolve_tool_permission_stream_impl(
        self,
        *,
        session_id: str,
        call_id: str,
        approved: bool,
        actor: str,
        user_id: str | None,
        answers: dict[str, str] | None,
        model_preferences: UserModelPreferences,
        provider_credentials: dict[str, str],
        _intent_lease_id: str,
        _intent_frontier_index: int,
        _sequence_start: int,
        _resolution_already_published: bool,
        _persistence_receipt: InteractionPersistenceReceipt | None,
        _pending_input_source: PendingTurnInputSource | None,
        _prepare_input_resume: Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
        | None,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        if self._tool_permission_store is None:
            raise RuntimeError("Tool permission resolution is not configured")

        data_user_id = user_id or actor
        pending = await self._permission_session.get_or_restore_pending(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            user_id=data_user_id,
        )
        claimed_lease_id = self._permission_session.claimed_lease_id(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
        )
        if claimed_lease_id != _intent_lease_id:
            raise DurableToolContinuationLeaseLost(
                "Detached tool continuation does not own the supplied intent lease"
            )
        durable_resolution = self._permission_session.claimed_resolution(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
        )
        if durable_resolution is not None:
            approved = durable_resolution.approved
            answers = durable_resolution.answers
        query = pending.original_query
        if pending.run_id is None:
            raise RuntimeError("Pending tool permission is missing its run identity")
        run_id = pending.run_id
        if _prepare_input_resume is not None:
            recovered = await _prepare_input_resume(
                {"loop_state": pending.loop_state.to_payload()}
            )
            pending = replace(
                pending,
                loop_state=ResponsesLoopState.from_payload(recovered["loop_state"]),
            )
        if not isinstance(pending.attribution_snapshot, Mapping):
            raise RuntimeError(
                "Pending tool permission is missing its canonical attribution snapshot"
            )
        attribution_snapshot = read_persisted_run_snapshot(pending.attribution_snapshot)
        if attribution_snapshot.run_id != run_id:
            raise RuntimeError(
                "Pending attribution snapshot belongs to a different run"
            )
        if attribution_snapshot.session_id != session_id:
            raise RuntimeError(
                "Pending attribution snapshot belongs to a different session"
            )
        attribution_run = AttributionRun.from_snapshot(attribution_snapshot)
        emitter = RunEventEmitter(run_id=run_id, start_sequence=_sequence_start)
        prepared_outputs = [dict(output) for output in pending.prepared_outputs]

        restored_tool_runtime_state = (pending.runtime_metadata or {}).get(
            "tool_runtime_state"
        )
        if not isinstance(restored_tool_runtime_state, dict):
            restored_tool_runtime_state = await self._restore_tool_runtime_state(
                session_id,
                user_id=data_user_id,
            )
        tool_runtime_state = ToolRuntimeState.from_dict(restored_tool_runtime_state)
        resume_metadata = {
            **(pending.runtime_metadata or {}),
            "intent_lease_id": _intent_lease_id,
        }
        turn_context = TurnContextSnapshot.from_resume_snapshot(
            run_id=run_id,
            query=query,
            session_id=session_id,
            provider=pending.provider,
            provider_model=pending.provider_model,
            actor=actor,
            user_id=data_user_id,
            tool_runtime_state=tool_runtime_state.to_dict(),
            extra_metadata=resume_metadata,
        )
        request_metadata = turn_context.to_metadata()
        tool_registry = await self._tool_registry_for_turn(
            turn_context,
            request_metadata,
            request_ctx=tool_pool_request_from_payload(pending.tool_pool_request),
        )
        contracts = (pending.runtime_metadata or {}).get("pending_tool_contracts")
        if isinstance(contracts, Mapping):
            for tool_ref in {
                pending.tool_ref,
                *(call.tool_ref for call in pending.deferred_calls),
            }:
                current = tool_registry.get_tool_def_by_ref(tool_ref)
                if (
                    current is None
                    or contracts.get(tool_ref) != current.contract_digest
                ):
                    raise RuntimeError(
                        f"Pending capability {tool_ref!r} has changed "
                        "its execution contract"
                    )
        elif pending.tool_snapshot_id != tool_registry.snapshot_id:
            # Historical continuations contain only the full snapshot identity.
            raise RuntimeError(
                "Pending tool permission belongs to a different execution snapshot"
            )
        _merge_discovery_grants_from_prepared_outputs(
            tool_runtime_state,
            prepared_outputs,
            loop_state=pending.loop_state,
            tool_registry=tool_registry,
        )
        tool_def = tool_registry.get_tool_def_by_ref(pending.tool_ref)
        if tool_def is None:
            raise RuntimeError(
                f"Pending capability {pending.tool_ref!r} is no longer available; "
                "refusing to resume a different version."
            )
        if not approved and tool_def.permissions.discard_approval is not None:
            tool_def.permissions.discard_approval(
                dict(pending.arguments),
                ToolApprovalResolutionContext(
                    actor_id=pending.actor,
                    session_id=session_id,
                    call_id=pending.call_id,
                    tool_name=pending.effective_tool_name,
                ),
            )
        decision = "allow" if approved else "deny"
        resolved_reason = (
            "User approved the action." if approved else "User denied the action."
        )
        if not _resolution_already_published:
            resolved_event = emitter.emit(
                ToolPermissionResolvedEvent,
                node="tool_permission",
                call_id=pending.call_id,
                tool_name=pending.effective_tool_name,
                item_id=pending.item_id,
                output_index=pending.output_index,
                provider_turn=pending.provider_turn,
                decision=decision,
                answers=answers,
                reason=resolved_reason,
                matched_rule="user-decision",
                display=build_tool_permission_resolved_display(
                    tool_def,
                    tool_name=pending.effective_tool_name,
                    decision=decision,
                    reason=resolved_reason,
                ),
            )
            queued_resolved = await emitter.queue.get()
            assert queued_resolved is resolved_event
            yield resolved_event
        loop_state = pending.loop_state
        replacement_pending: PendingToolPermission | None = None
        replacement_checkpointed = False

        try:
            execute_current = approved and not _has_call_output(
                prepared_outputs,
                call_id=pending.call_id,
            )
            if not approved:
                denial = PermissionDecision.deny(
                    reason=resolved_reason,
                    rule_id="user-decision",
                )
                denial_output = permission_payload(
                    tool_name=pending.effective_tool_name,
                    decision=denial,
                )
                denial_outcome = ToolOutcome.permission_denied(
                    tool_name=pending.effective_tool_name,
                    decision=denial,
                )
                denial_result = emitter.emit(
                    ToolResultEvent,
                    node="tool_permission",
                    call_id=pending.call_id,
                    tool_name=pending.effective_tool_name,
                    item_id=pending.item_id,
                    output_index=pending.output_index,
                    provider_turn=pending.provider_turn,
                    status=denial_outcome.event_status,
                    outcome=denial_outcome.audit_record(),
                    summary=denial_outcome.summary,
                    output=denial_output,
                    duration_ms=0,
                    display=build_tool_result_display(
                        tool_def,
                        tool_name=pending.effective_tool_name,
                        summary=denial_outcome.summary,
                        output=denial_output,
                        status=denial_outcome.event_status,
                    ),
                )
                queued_denial = await emitter.queue.get()
                assert queued_denial is denial_result
                yield denial_result
                if not _has_call_output(prepared_outputs, call_id=pending.call_id):
                    prepared_outputs.append(
                        function_call_output(
                            call_id=pending.call_id,
                            output=denial_output,
                        )
                    )
            elif not execute_current:
                _merge_discovery_grants_from_prepared_outputs(
                    tool_runtime_state,
                    prepared_outputs,
                    loop_state=loop_state,
                    tool_registry=tool_registry,
                )

            resumed_batch: _ResumedToolCallCompleted | None = None
            if execute_current or pending.deferred_calls:
                await plugin_runtime.get_plugin_platform().prepare_skills(
                    turn_context.actor or "anonymous",
                    get_skill_registry(builtin_only=True),
                    scope_id=turn_context.active_ledger_id or "personal",
                )
                tool_updates = self._execute_resumed_tool_call(
                    pending=pending,
                    tool_registry=tool_registry,
                    tool_runtime_state=tool_runtime_state,
                    session_id=session_id,
                    answers=answers,
                    emitter=emitter,
                    attribution_run=attribution_run,
                    execute_current=execute_current,
                    intent_actor_id=turn_context.actor,
                    intent_user_id=data_user_id,
                    intent_run_id=run_id,
                    intent_lease_id=_intent_lease_id,
                    snapshot_ledger_id=turn_context.active_ledger_id,
                )
                try:
                    while True:
                        # Install the actor's plugin skills for both permission
                        # preparation and scheduler task creation. Exit before
                        # yielding: consumers may advance the stream in another
                        # task, where ContextVar tokens cannot be reset.
                        with turn_context.install_runtime_scopes(
                            model_preferences=model_preferences,
                            provider_credentials=provider_credentials,
                        ):
                            tool_update = await anext(tool_updates, None)
                        if tool_update is None:
                            break
                        if isinstance(tool_update, _ResumedToolCallCompleted):
                            resumed_batch = tool_update
                            prepared_outputs.extend(
                                dict(output)
                                for output in tool_update.pending_tool_outputs
                            )
                            continue
                        queued_tool_event = await emitter.queue.get()
                        assert queued_tool_event is tool_update
                        yield tool_update
                finally:
                    with turn_context.install_runtime_scopes(
                        model_preferences=model_preferences,
                        provider_credentials=provider_credentials,
                    ):
                        await tool_updates.aclose()

            attribution_snapshot = attribution_run.freeze()
            loop_state = _loop_state_with_tool_outputs(
                loop_state,
                prepared_outputs,
            )
            if approved and pending.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME:
                loop_state = _loop_state_after_user_answer(
                    loop_state,
                    deferred_call_count=len(pending.deferred_calls),
                )

            if resumed_batch is not None and resumed_batch.pending_permission_requests:
                next_request = resumed_batch.pending_permission_requests[0]
                next_call_id = str(next_request["call_id"])
                next_tool_name = str(next_request["tool_name"])
                next_arguments = dict(next_request["arguments"])
                next_pending = PendingToolPermission(
                    session_id=session_id,
                    actor=actor,
                    call_id=next_call_id,
                    wire_tool_name=str(next_request["wire_tool_name"]),
                    effective_tool_name=next_tool_name,
                    tool_ref=str(next_request["tool_ref"]),
                    tool_snapshot_id=tool_registry.snapshot_id,
                    tool_pool_request=tool_pool_request_payload(tool_registry.request),
                    arguments=next_arguments,
                    previous_response_id=pending.previous_response_id,
                    provider=pending.provider,
                    provider_model=pending.provider_model,
                    continuation_state=pending.continuation_state,
                    prepared_outputs=tuple(prepared_outputs),
                    deferred_calls=tuple(
                        PendingToolInvocation(
                            index=call.index,
                            call_id=call.call_id,
                            wire_tool_name=call.wire_tool_name,
                            effective_tool_name=call.effective_tool_name,
                            tool_ref=call.tool_ref,
                            arguments=dict(call.arguments),
                            item_id=call.item_id,
                            output_index=call.output_index,
                            provider_turn=call.provider_turn,
                            raw_arguments=call.raw_arguments,
                        )
                        for call in resumed_batch.deferred_calls
                    ),
                    attribution_snapshot=attribution_snapshot.model_dump(mode="json"),
                    original_query=pending.original_query,
                    run_id=run_id,
                    runtime_metadata={
                        **turn_context.to_resume_snapshot(),
                        "intent_lease_id": _intent_lease_id,
                        "tool_runtime_state": tool_runtime_state.to_dict(),
                        "pending_tool_contracts": {
                            tool_ref: tool_registry.get_tool_def_by_ref(
                                tool_ref
                            ).contract_digest
                            for tool_ref in {
                                str(next_request["tool_ref"]),
                                *(
                                    call.tool_ref
                                    for call in resumed_batch.deferred_calls
                                ),
                            }
                        },
                    },
                    loop_state=loop_state,
                    item_id=(
                        next_request.get("item_id")
                        if isinstance(next_request.get("item_id"), str)
                        else None
                    ),
                    output_index=(
                        next_request.get("output_index")
                        if isinstance(next_request.get("output_index"), int)
                        else None
                    ),
                    provider_turn=(
                        int(next_request.get("provider_turn", 0))
                        if isinstance(next_request.get("provider_turn", 0), int)
                        else 0
                    ),
                    raw_arguments=(
                        next_request.get("raw_arguments")
                        if isinstance(next_request.get("raw_arguments"), str)
                        else None
                    ),
                )
                replacement_pending = next_pending
                self._permission_session.put_pending(next_pending)
                request = turn_context.to_turn_request()
                await self._persist_pending_interaction(
                    request,
                    events=_public_runtime_events(emitter.events),
                )
                # The next private checkpoint is committed before its blocker
                # enters the public FIFO. A reconnect can therefore recover
                # the exact frontier without replaying the completed batch.
                await self._permission_session.persist_pending(
                    next_pending,
                    user_id=data_user_id,
                )
                replacement_checkpointed = True
                await self._permission_session.complete_pending(
                    session_id=session_id,
                    call_id=pending.call_id,
                    actor=actor,
                    user_id=data_user_id,
                )
                with suppress(KeyError):
                    self._permission_session.pop_pending(
                        session_id=session_id,
                        call_id=pending.call_id,
                        actor=actor,
                    )
                next_tool_def = tool_registry.get_tool_def(next_tool_name)
                next_permission_event = emitter.emit(
                    ToolPermissionRequestEvent,
                    node="tool_permission",
                    call_id=next_call_id,
                    tool_name=next_tool_name,
                    item_id=next_pending.item_id,
                    output_index=next_pending.output_index,
                    provider_turn=next_pending.provider_turn,
                    arguments=next_arguments,
                    reason=(
                        str(next_request["reason"])
                        if next_request.get("reason") is not None
                        else None
                    ),
                    matched_rule=(
                        str(next_request["matched_rule"])
                        if next_request.get("matched_rule") is not None
                        else None
                    ),
                    display=build_tool_permission_request_display(
                        next_tool_def,
                        tool_name=next_tool_name,
                        arguments=next_arguments,
                        reason=(
                            str(next_request["reason"])
                            if next_request.get("reason") is not None
                            else None
                        ),
                    ),
                )
                queued_permission = await emitter.queue.get()
                assert queued_permission is next_permission_event
                await emitter.close()
                yield next_permission_event
                return

            resume_payload = {
                "frontier_index": _intent_frontier_index,
                "call_id": pending.call_id,
                "tool_name": pending.effective_tool_name,
                "approved": approved,
                "previous_response_id": pending.previous_response_id,
                "continuation_state": pending.continuation_state,
                "prepared_outputs": prepared_outputs,
                "attribution_snapshot_before_permission": (
                    attribution_snapshot.model_dump(mode="json")
                ),
                "loop_state": loop_state.to_payload(),
                "tool_pool_request": tool_pool_request_payload(tool_registry.request),
            }
            resumed_context = turn_context.with_tool_permission_resume(
                resume_payload,
                tool_runtime_state=tool_runtime_state.to_dict(),
            )
            request = resumed_context.to_turn_request()
            completed_event: RunCompletedEvent | None = None

            await plugin_runtime.get_plugin_platform().prepare_skills(
                resumed_context.actor or "anonymous",
                get_skill_registry(builtin_only=True),
                scope_id=resumed_context.active_ledger_id or "personal",
            )
            with resumed_context.install_runtime_scopes(
                model_preferences=model_preferences,
                provider_credentials=provider_credentials,
            ):
                loop_task = asyncio.create_task(
                    self._loop.execute(
                        request,
                        emitter=emitter,
                        emit_started=False,
                        pending_input_source=_pending_input_source,
                    ),
                    name=f"turn-permission-resume-{run_id}",
                )
                try:
                    async for event in emitter.stream():
                        if isinstance(event, RunCompletedEvent):
                            completed_event = event
                            continue
                        if not _is_reasoning_runtime_event(event) and isinstance(
                            event, ToolPermissionRequestEvent
                        ):
                            await self._persist_pending_interaction(
                                request,
                                events=_public_runtime_events(emitter.events),
                            )
                            await self._permission_session.complete_resolved_for_events(
                                emitter.events,
                                session_id=session_id,
                                actor=actor,
                                user_id=data_user_id,
                            )
                            self._permission_session.clear_resolved(
                                emitter.events,
                                session_id=session_id,
                                actor=actor,
                            )
                        yield event
                    final_result = await loop_task
                finally:
                    await _cancel_and_join_turn_task(loop_task)

            stream_events = _public_runtime_events(emitter.events)
            # The loop has already emitted its canonical public terminal. A
            # retryable RunFailed invites a *new* run; it cannot retain a
            # private same-run permission frontier behind that terminal.
            with suppress(KeyError):
                self._permission_session.pop_pending(
                    session_id=session_id,
                    call_id=pending.call_id,
                    actor=actor,
                )
            interaction_persistence = await self._persist_interaction(
                request,
                final_result,
                events=stream_events,
            )
            if _persistence_receipt is not None:
                _persistence_receipt.persisted = (
                    final_result.status is TurnStatus.COMPLETED
                    and interaction_persistence.persisted
                )
            await self._permission_session.complete_pending(
                session_id=session_id,
                call_id=pending.call_id,
                actor=actor,
                user_id=data_user_id,
            )
            if completed_event is not None:
                yield completed_event
            post_terminal_jobs: list[_PostTerminalJobPlan] = []
            if (
                final_result.status is TurnStatus.COMPLETED
                and interaction_persistence.persisted
                and self._loop.has_shadow_evaluation(final_result)
            ):
                post_terminal_jobs.append(
                    _PostTerminalJobPlan(
                        job_kind="shadow_evaluator",
                        task_name=f"shadow-evaluator-{request.run_id}",
                        operation=lambda: self._loop.run_shadow_evaluation(
                            final_result
                        ),
                    )
                )
            with (
                preferences_scope(model_preferences),
                provider_credentials_scope(provider_credentials),
            ):
                await self._dispatch_post_terminal_jobs(
                    user_id=actor,
                    session_id=session_id,
                    run_id=request.run_id,
                    terminal_event=(
                        "run_completed"
                        if final_result.status is TurnStatus.COMPLETED
                        else "run_interrupted"
                        if final_result.status is TurnStatus.INTERRUPTED
                        else "run_failed"
                    ),
                    plans=post_terminal_jobs,
                )
        except DurableIntentLeaseLost:
            # A fenced worker must stop without publishing a synthetic terminal;
            # the current owner will continue or recover the same run.
            raise
        except Exception as exc:
            retryable = is_retryable_intent_failure(exc)
            if replacement_pending is not None:
                with suppress(KeyError):
                    self._permission_session.pop_pending(
                        session_id=session_id,
                        call_id=replacement_pending.call_id,
                        actor=actor,
                    )
                if replacement_checkpointed:
                    with suppress(Exception):
                        await self._permission_session.complete_pending(
                            session_id=session_id,
                            call_id=replacement_pending.call_id,
                            actor=actor,
                            user_id=data_user_id,
                        )
            self._permission_session.put_pending(
                replace(
                    pending,
                    prepared_outputs=tuple(prepared_outputs),
                    attribution_snapshot=attribution_snapshot.model_dump(mode="json"),
                    loop_state=loop_state,
                )
            )
            if emitter.terminal_event is not None:
                raise
            if retryable:
                # SessionActor owns the paired intent/continuation release and
                # must close this generator before giving the lease back.
                raise
            await self._permission_session.complete_pending(
                session_id=session_id,
                call_id=pending.call_id,
                actor=actor,
                user_id=data_user_id,
            )
            with suppress(KeyError):
                self._permission_session.pop_pending(
                    session_id=session_id,
                    call_id=pending.call_id,
                    actor=actor,
                )
            logger.exception(
                "tool_permission_continuation_failed",
                error=str(exc),
                session_id=session_id,
                call_id=call_id,
            )
            failure_event = emitter.emit(
                RunFailedEvent,
                node="tool_permission",
                **_failed_run_usage(run_id),
                error=RunError(
                    code="TOOL_PERMISSION_CONTINUATION_FAILED",
                    message=str(exc).strip() or "Tool permission continuation failed",
                    retryable=False,
                ),
            )
            queued_failure = await emitter.queue.get()
            assert queued_failure is failure_event
            yield failure_event

    async def _tool_registry_for_turn(
        self,
        turn_context: TurnContextSnapshot,
        request_metadata: Mapping[str, Any],
        *,
        request_ctx: ToolPoolRequest | None = None,
    ) -> ToolExecutionSnapshot:
        request_ctx = request_ctx or turn_context.tool_pool_request()
        if self._tool_registry_factory is None:
            return compile_tool_execution_snapshot(
                ToolRegistry(tool_defs=()),
                request_ctx,
            )
        from vestry.runtime.loop.execution import compile_tool_snapshot_for_turn

        snapshot = await plugin_runtime.get_plugin_platform().extend_snapshot(
            self._tool_registry_factory(request_ctx),
            turn_context.actor or turn_context.user_id or "anonymous",
            scope_id=turn_context.active_ledger_id or "personal",
        )
        return compile_tool_snapshot_for_turn(
            snapshot,
            request_metadata=request_metadata,
            request_ctx=request_ctx,
        )

    async def _persist_tool_result_snapshot(
        self,
        snapshot: ToolResultSnapshot,
    ) -> ToolResultProofPersistenceResult:
        if self._memory_service is None:
            return ToolResultProofPersistenceResult(
                status="missing",
                attempts=1,
                last_error_type="ProofStoreUnavailable",
            )
        return await persist_tool_result_snapshot_with_retry(
            snapshot,
            save_snapshot=self._memory_service.save_tool_result_snapshot,
        )

    async def _execute_resumed_tool_call(
        self,
        *,
        pending,
        tool_registry: ToolExecutionSnapshot,
        tool_runtime_state: ToolRuntimeState,
        session_id: str,
        answers: dict[str, str] | None,
        emitter: RunEventEmitter,
        attribution_run: AttributionRun,
        execute_current: bool = True,
        intent_actor_id: str | None,
        intent_user_id: str,
        intent_run_id: str,
        intent_lease_id: str,
        snapshot_ledger_id: str | None,
    ) -> AsyncGenerator[RuntimeStreamEvent | _ResumedToolCallCompleted, None]:
        async def _resolve_source_snapshots(
            proof_refs: tuple[ToolResultProofRef, ...],
        ) -> tuple[ToolResultSnapshot, ...]:
            if self._memory_service is None:
                raise RuntimeError("Tool source snapshot store is unavailable")
            return await self._memory_service.get_tool_result_snapshots_for_proofs(
                session_id=session_id,
                user_id=intent_user_id,
                proof_refs=proof_refs,
            )

        runtime_handlers = build_runtime_tool_handlers(
            custom_tool_handlers=tool_registry.registry.handlers,
            registry=tool_registry.registry,
            request_ctx=tool_registry.request,
            attribution_run=attribution_run,
            tool_defs=tool_registry.tool_defs,
            intent_store=self._intent_store,
            intent_actor_id=intent_actor_id,
            intent_user_id=intent_user_id,
            intent_session_id=session_id,
            intent_run_id=intent_run_id,
            intent_lease_id=intent_lease_id,
            source_snapshot_sink=self._persist_tool_result_snapshot,
            source_snapshot_resolver=_resolve_source_snapshots,
            snapshot_user_id=intent_user_id,
            snapshot_ledger_id=snapshot_ledger_id,
            tool_snapshot_id=tool_registry.snapshot_id,
        )
        handler = runtime_handlers.get(pending.effective_tool_name)
        if handler is None:
            raise KeyError(
                f"No handler registered for tool {pending.effective_tool_name!r}"
            )
        tool_def = tool_registry.get_tool_def_by_ref(pending.tool_ref)
        if tool_def is None:
            raise RuntimeError(
                f"Pending capability {pending.tool_ref!r} is no longer available; "
                "refusing to resume a different version."
            )
        arguments = dict(pending.arguments)
        resolve_approval = tool_def.permissions.resolve_approval
        if resolve_approval is not None:
            if execute_current:
                arguments = resolve_approval(
                    arguments,
                    answers or {},
                    ToolApprovalResolutionContext(
                        actor_id=pending.actor,
                        session_id=session_id,
                        call_id=pending.call_id,
                        tool_name=pending.effective_tool_name,
                    ),
                )
        elif pending.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME:
            arguments = merge_user_answers_into_arguments(arguments, answers or {})
        elif answers:
            raise ValueError("answers may only be set when resolving ask_user_question")
        scheduler = ToolSchedulerV2(
            tool_runtime_state=tool_runtime_state,
            tool_result_store=self._tool_result_store,
        )
        call = BufferedToolCall(
            index=0,
            call_id=pending.call_id,
            wire_tool_name=pending.wire_tool_name,
            effective_tool_name=pending.effective_tool_name,
            tool_ref=pending.tool_ref,
            arguments=arguments,
            tool_def=tool_def,
            handler=handler,
            permission=None,
            resource_claims=tool_def.resolve_resource_claims(arguments),
            interrupt_behavior=tool_def.semantics.interrupt_behavior,
            deadline_seconds=tool_def.semantics.deadline_seconds,
            item_id=pending.item_id,
            output_index=pending.output_index,
            provider_turn=pending.provider_turn,
            raw_arguments=pending.raw_arguments,
        )
        calls: list[BufferedToolCall] = [call] if execute_current else []
        from vestry.orchestrator.tool_policy import AutomationToolPolicyEngine

        policy_engine = (
            AutomationToolPolicyEngine()
            if tool_registry.request.automation_id is not None
            or tool_registry.request.mode == "automation"
            else build_default_tool_policy_engine()
        )
        request_ctx = tool_registry.request
        for deferred in pending.deferred_calls:
            deferred_handler = runtime_handlers.get(deferred.effective_tool_name)
            if deferred_handler is None:
                raise KeyError(
                    f"No handler registered for tool {deferred.effective_tool_name!r}"
                )
            deferred_tool_def = tool_registry.get_tool_def_by_ref(deferred.tool_ref)
            if deferred_tool_def is None:
                raise RuntimeError(
                    f"Deferred capability {deferred.tool_ref!r} is no longer "
                    "available; refusing to resume a different version."
                )
            deferred_permission = None
            resource_claims = ()
            interrupt_behavior = "block"
            deadline_seconds = None
            if deferred_tool_def is not None:
                deferred_permission, deferred_handler = await prepare_tool_permission(
                    policy_engine,
                    ToolPermissionContext(
                        call_id=deferred.call_id,
                        tool_name=deferred.effective_tool_name,
                        arguments=dict(deferred.arguments),
                        tool_def=deferred_tool_def,
                        request_ctx=request_ctx,
                        actor_id=pending.actor,
                        session_id=pending.session_id,
                    ),
                    deferred_handler,
                )
                if deferred_permission is not None:
                    resource_claims = deferred_tool_def.resolve_resource_claims(
                        dict(deferred.arguments)
                    )
                interrupt_behavior = deferred_tool_def.semantics.interrupt_behavior
                deadline_seconds = deferred_tool_def.semantics.deadline_seconds
            calls.append(
                BufferedToolCall(
                    index=deferred.index,
                    call_id=deferred.call_id,
                    wire_tool_name=deferred.wire_tool_name,
                    effective_tool_name=deferred.effective_tool_name,
                    tool_ref=deferred.tool_ref,
                    arguments=dict(deferred.arguments),
                    tool_def=deferred_tool_def,
                    handler=deferred_handler,
                    permission=deferred_permission,
                    resource_claims=resource_claims,
                    interrupt_behavior=interrupt_behavior,
                    deadline_seconds=deadline_seconds,
                    item_id=deferred.item_id,
                    output_index=deferred.output_index,
                    provider_turn=deferred.provider_turn,
                    raw_arguments=deferred.raw_arguments,
                )
            )
        queue: asyncio.Queue[
            SchedulerEvent | _ResumedToolCallCompleted | _ResumedToolCallFailed
        ] = asyncio.Queue()

        async def _execute() -> None:
            def _publish(event: SchedulerEvent) -> None:
                # Persist the next resumable snapshot before exposing another
                # user-actionable blocker.
                if isinstance(event, SchedulerPermissionRequest):
                    return
                queue.put_nowait(event)

            try:
                result = await scheduler.execute_turn(
                    tuple(calls),
                    session_id=session_id,
                    event_sink=_publish,
                )
            except BaseException as exc:
                queue.put_nowait(_ResumedToolCallFailed(error=exc))
                return
            queue.put_nowait(
                _ResumedToolCallCompleted(
                    pending_tool_outputs=tuple(result.pending_tool_outputs),
                    pending_permission_requests=tuple(
                        result.pending_permission_requests
                    ),
                    deferred_calls=tuple(result.deferred_calls),
                    attribution_snapshot=attribution_run.freeze(),
                )
            )

        task = asyncio.create_task(_execute())
        try:
            while True:
                scheduler_update = await queue.get()
                if isinstance(scheduler_update, _ResumedToolCallFailed):
                    raise scheduler_update.error
                if isinstance(scheduler_update, _ResumedToolCallCompleted):
                    yield scheduler_update
                    return
                if isinstance(scheduler_update, SchedulerToolStart):
                    update_tool_def = (
                        scheduler_update.tool_def
                        or tool_registry.get_tool_def(scheduler_update.tool_name)
                    )
                    yield emitter.emit(
                        ToolCallEvent,
                        node="tool_permission",
                        call_id=scheduler_update.call_id,
                        tool_name=scheduler_update.tool_name,
                        item_id=scheduler_update.item_id,
                        output_index=scheduler_update.output_index,
                        provider_turn=scheduler_update.provider_turn,
                        arguments=dict(scheduler_update.arguments),
                        display=build_tool_call_display(
                            update_tool_def,
                            tool_name=scheduler_update.tool_name,
                            arguments=dict(scheduler_update.arguments),
                        ),
                        execution_group=(
                            ToolExecutionGroup(
                                id=scheduler_update.execution_group.id,
                                mode=scheduler_update.execution_group.mode,
                                index=scheduler_update.execution_group.index,
                                size=scheduler_update.execution_group.size,
                            )
                            if scheduler_update.execution_group is not None
                            else None
                        ),
                    )
                    continue
                if isinstance(scheduler_update, SchedulerPermissionRequest):
                    update_tool_def = (
                        scheduler_update.tool_def
                        or tool_registry.get_tool_def(scheduler_update.tool_name)
                    )
                    yield emitter.emit(
                        ToolPermissionRequestEvent,
                        node="tool_permission",
                        call_id=scheduler_update.call_id,
                        tool_name=scheduler_update.tool_name,
                        item_id=scheduler_update.item_id,
                        output_index=scheduler_update.output_index,
                        provider_turn=scheduler_update.provider_turn,
                        arguments=dict(scheduler_update.arguments),
                        reason=scheduler_update.reason,
                        matched_rule=scheduler_update.matched_rule,
                        display=build_tool_permission_request_display(
                            update_tool_def,
                            tool_name=scheduler_update.tool_name,
                            arguments=dict(scheduler_update.arguments),
                            reason=scheduler_update.reason,
                        ),
                    )
                    continue
                if isinstance(scheduler_update, SchedulerToolResult):
                    update_tool_def = (
                        scheduler_update.tool_def
                        or tool_registry.get_tool_def(scheduler_update.tool_name)
                    )
                    status = scheduler_update.outcome.event_status
                    yield emitter.emit(
                        ToolResultEvent,
                        node="tool_permission",
                        call_id=scheduler_update.call_id,
                        tool_name=scheduler_update.tool_name,
                        item_id=scheduler_update.item_id,
                        output_index=scheduler_update.output_index,
                        provider_turn=scheduler_update.provider_turn,
                        status=status,
                        outcome=scheduler_update.outcome.audit_record(),
                        summary=scheduler_update.summary,
                        output=project_tool_event_output(
                            scheduler_update.output,
                            update_tool_def,
                            succeeded=scheduler_update.outcome.succeeded,
                        ),
                        duration_ms=scheduler_update.duration_ms,
                        display=build_tool_result_display(
                            update_tool_def,
                            tool_name=scheduler_update.tool_name,
                            summary=scheduler_update.summary,
                            output=scheduler_update.output,
                            status=status,
                        ),
                        execution_group=(
                            ToolExecutionGroup(
                                id=scheduler_update.execution_group.id,
                                mode=scheduler_update.execution_group.mode,
                                index=scheduler_update.execution_group.index,
                                size=scheduler_update.execution_group.size,
                            )
                            if scheduler_update.execution_group is not None
                            else None
                        ),
                    )
        finally:
            await _cancel_and_join_turn_task(task)

    # ------------------------------------------------------------------
    # Post-terminal job planning and execution
    # ------------------------------------------------------------------

    async def _dispatch_post_terminal_jobs(
        self,
        *,
        user_id: str,
        session_id: str,
        run_id: str,
        terminal_event: str,
        plans: Iterable[_PostTerminalJobPlan],
    ) -> None:
        """Seal the complete manifest, then dispatch every accounted job."""

        store = self._accounting_barrier_store
        if store is None:
            logger.warning(
                "post_terminal_jobs_not_scheduled",
                run_id=run_id,
                reason="accounting_barrier_unavailable",
            )
            return
        frozen_plans = tuple(plans)
        try:
            jobs = await open_accounting_manifest(
                store=store,
                user_id=user_id,
                session_id=session_id,
                run_id=run_id,
                terminal_event=terminal_event,  # type: ignore[arg-type]
                job_kinds=tuple(plan.job_kind for plan in frozen_plans),
            )
        except Exception as exc:
            logger.warning(
                "post_terminal_manifest_failed",
                run_id=run_id,
                error=str(exc),
                exception_type=type(exc).__name__,
            )
            return

        loop = asyncio.get_running_loop()
        for plan in frozen_plans:
            task = loop.create_task(
                self._run_accounted_post_terminal_job(
                    run_id=run_id,
                    plan=plan,
                    accounting_job=jobs[plan.job_kind],
                ),
                name=plan.task_name,
            )
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)

    @staticmethod
    async def _run_accounted_post_terminal_job(
        *,
        run_id: str,
        plan: _PostTerminalJobPlan,
        accounting_job: AccountingJob,
    ) -> None:
        try:
            with responses_transport_scope(None):
                await accounting_job.execute(plan.operation)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning(
                "post_terminal_job_failed",
                run_id=run_id,
                job_kind=plan.job_kind,
                error=str(exc),
                exception_type=type(exc).__name__,
            )

    async def _restore_tool_runtime_state(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> dict[str, Any] | None:
        if self._memory_service is None:
            return None
        try:
            states = await self._memory_service.retrieve_session_tool_runtime_states(
                session_id=session_id,
                limit=10,
                user_id=user_id,
            )
        except Exception as exc:
            logger.warning(
                "turn_restore_tool_runtime_state_failed",
                error=str(exc),
                session_id=session_id,
            )
            return None
        return merge_tool_runtime_state_payloads(reversed(states))

    async def _persist_pending_interaction(
        self,
        request: TurnRequest,
        *,
        events: tuple[RuntimeStreamEvent, ...],
    ) -> None:
        pending_result = TurnOutcome(
            request=request,
            provider=None,
            status=TurnStatus.RUNNING,
            events=events,
            output=None,
            error=None,
        )
        await self._persist_interaction(
            request,
            pending_result,
            events=events,
        )

    async def _persist_interaction(
        self,
        request: TurnRequest,
        result: TurnOutcome,
        *,
        events: tuple[RuntimeStreamEvent, ...],
    ) -> _InteractionPersistenceResult:
        if self._memory_service is None:
            return _InteractionPersistenceResult(persisted=True)

        success = result.status is TurnStatus.COMPLETED
        if success and result.output is None:
            raise RuntimeError("Completed turn result is missing its attributed output")
        document = result.output.document if result.output is not None else None
        attribution = result.output.attribution if result.output is not None else None
        response_text = self._plain_text_from_result(result)
        raw_tool_runtime_state = result.tool_runtime_state
        interaction_metadata: dict[str, Any] = {}
        if isinstance(raw_tool_runtime_state, Mapping) and raw_tool_runtime_state:
            runtime_state = ToolRuntimeState.from_dict(
                thaw_json_object(raw_tool_runtime_state)
            )
            session_state = runtime_state.to_session_dict()
            if session_state is not None:
                interaction_metadata["tool_runtime_state"] = session_state
        turn_context = TurnContextSnapshot.from_turn_request(request)
        if turn_context.user_id is not None:
            interaction_metadata["user_id"] = turn_context.user_id
        if turn_context.actor is not None and turn_context.session_id is not None:
            await self._permission_session.persist_pending_for_events(
                events,
                session_id=turn_context.session_id,
                actor=turn_context.actor,
                user_id=turn_context.user_id,
            )
        if turn_context.mentions:
            interaction_metadata["mentions"] = [
                dict(mention) for mention in turn_context.mentions
            ]
        proposal_groups = _proposal_groups_from_events(events)
        if proposal_groups:
            interaction_metadata["proposal_groups"] = proposal_groups
        artifacts = _artifacts_from_events(events, result) if success else None
        if artifacts:
            interaction_metadata["artifacts"] = artifacts
        interaction_meta_out = interaction_metadata if interaction_metadata else None
        interaction = Interaction(
            interaction_id=request.run_id,
            session_id=request.session_id or request.run_id,
            query=request.query,
            response_summary=response_text,
            tools_used=self._collect_tool_names(events),
            output_schema="attributed_answer_v3",
            thinking_steps=[
                event.model_dump(mode="json", exclude_none=True)
                for event in events
                # Activity history keeps completed facts, not streaming frames.
                if event.event
                not in {
                    "evidence_frontier_updated",
                    "assistant_message_delta",
                    "reasoning_delta",
                }
                and not _is_reasoning_runtime_event(event)
            ],
            thinking_start_ms=None,
            reasoning_text=_reasoning_text_from_events(events),
            document=document,
            attribution=attribution,
            interaction_kind="chat_turn",
            interaction_metadata=interaction_meta_out,
            tool_permissions=_tool_permissions_from_events(events),
            success=success,
        )

        try:
            await self._memory_service.store_interaction_history(interaction)
        except Exception as exc:
            logger.warning("turn_interaction_persist_failed", error=str(exc))
            return _InteractionPersistenceResult(persisted=False)
        return _InteractionPersistenceResult(
            persisted=True,
            interaction=interaction,
        )

    async def ensure_completed_interaction_persisted(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str | None,
    ) -> bool:
        """Confirm a completed transcript has its canonical history row.

        The terminal run event is the durable recovery source.  A transient
        history write failure is repaired from that immutable event stream
        before the private intent checkpoint may be retired.
        """

        memory = self._memory_service
        if memory is None:
            return True
        try:
            if await memory.has_completed_interaction(
                session_id=session_id,
                interaction_id=interaction_id,
                user_id=user_id,
            ):
                return True
        except Exception as exc:
            logger.warning(
                "turn_interaction_confirmation_failed",
                session_id=session_id,
                interaction_id=interaction_id,
                error=str(exc),
            )
            return False

        try:
            await memory.recover_completed_interaction_from_events(
                session_id=session_id,
                interaction_id=interaction_id,
                user_id=user_id,
            )
            return True
        except Exception as exc:
            logger.warning(
                "turn_interaction_recovery_failed",
                session_id=session_id,
                interaction_id=interaction_id,
                error=str(exc),
            )
            return False

    async def _prepare_session_title_generation(
        self,
        *,
        session_id: str,
        user_id: str | None,
        first_user_query: str,
    ) -> bool:
        """Atomically reserve first-turn title generation before history commit."""

        title_service = self._session_title_service
        memory = self._memory_service
        if title_service is None or memory is None:
            return False
        if not session_id or not first_user_query.strip():
            return False
        prepare = getattr(memory, "prepare_session_title_generation", None)
        complete = getattr(memory, "complete_session_title_generation", None)
        if not callable(prepare) or not callable(complete):
            return False

        try:
            return bool(
                await memory.prepare_session_title_generation(
                    session_id,
                    user_id=user_id,
                )
            )
        except Exception as exc:
            logger.warning(
                "session_title_pending_failed",
                session_id=session_id,
                error=str(exc),
            )
            return False

    async def _schedule_session_title_generation(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None,
        first_user_query: str,
    ) -> bool:
        """Reserve and start first-turn title generation beside the main loop."""

        prepared = await self._prepare_session_title_generation(
            session_id=session_id,
            user_id=user_id,
            first_user_query=first_user_query,
        )
        if not prepared:
            return False

        async def _generate() -> None:
            try:
                await self._run_session_title_generation(
                    run_id=run_id,
                    session_id=session_id,
                    user_id=user_id,
                    first_user_query=first_user_query,
                    assistant_response_excerpt="",
                )
            except asyncio.CancelledError:
                raise
            except Exception:
                # The generation path records the failure on the session. The
                # task is deliberately detached from the answer lifecycle.
                return

        task = asyncio.get_running_loop().create_task(
            _generate(),
            name=f"session-title-{session_id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return True

    async def _run_session_title_generation(
        self,
        *,
        run_id: str,
        session_id: str,
        user_id: str | None,
        first_user_query: str,
        assistant_response_excerpt: str,
    ) -> None:
        title_service = self._session_title_service
        memory = self._memory_service
        if title_service is None or memory is None:
            return

        try:
            from vestry.infrastructure.ai_usage import ai_usage_scope

            context_reader = getattr(memory, "get_session_title_context", None)
            if callable(context_reader):
                original = await context_reader(session_id, user_id=user_id)
                if original is not None:
                    first_user_query = original["first_user_query"]
                    assistant_response_excerpt = original["assistant_response_excerpt"]
            with ai_usage_scope(
                user_id=user_id,
                scenario="session_title",
                run_id=run_id,
                session_id=session_id,
            ):
                result = await title_service.generate_title(
                    first_user_query=first_user_query,
                    assistant_response_excerpt=(
                        _session_title_excerpt(assistant_response_excerpt)
                        if assistant_response_excerpt.strip()
                        else ""
                    ),
                )
            await memory.complete_session_title_generation(
                session_id,
                title=result.title,
                title_status=result.status,
                title_source=result.source,
                title_error=result.error,
                user_id=user_id,
            )
        except (Exception, asyncio.CancelledError) as exc:
            error = (
                "title generation cancelled"
                if isinstance(exc, asyncio.CancelledError)
                else str(exc)
            )
            logger.warning(
                "session_title_generation_failed",
                session_id=session_id,
                error=error,
            )
            fail = getattr(memory, "fail_session_title_generation", None)
            if callable(fail):
                with suppress(Exception):
                    await fail(
                        session_id,
                        title_error=error,
                        user_id=user_id,
                    )
            raise

    @staticmethod
    def _plain_text_from_result(result: TurnOutcome) -> str:
        if result.output is not None:
            plain_text = result.output.document.plain_text.strip()
            if plain_text:
                return plain_text
        if result.error is not None:
            return f"Run failed: {result.error.message}"
        return "Run incomplete: no final answer was produced."

    @staticmethod
    def _collect_tool_names(events: Iterable[RuntimeStreamEvent]) -> list[str]:
        names: list[str] = []
        for event in events:
            if (
                isinstance(event, (ToolCallEvent, ToolResultEvent))
                and event.tool_name not in names
            ):
                names.append(event.tool_name)
        return names

    async def resolve_tool_permission(
        self,
        *,
        session_id: str,
        call_id: str,
        approved: bool,
        actor: str,
        user_id: str | None = None,
        answers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        if self._tool_permission_store is None:
            raise RuntimeError("Tool permission resolution is not configured")
        result = await self._permission_session.resolve(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            approved=approved,
            user_id=user_id,
            answers=answers,
        )
        return result.to_response_payload()

    async def claim_tool_permission_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> DurableToolContinuationClaim | None:
        """CAS-claim a resolved private frontier before detached execution."""

        return await self._permission_session.claim_for_execution(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            user_id=user_id,
        )

    async def release_tool_permission_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> None:
        await self._permission_session.release_pending(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            user_id=user_id,
        )

    async def discard_tool_approvals_for_run(
        self, *, session_id: str, run_id: str, user_id: str
    ) -> None:
        """Discard tool-owned drafts only after the run's terminal is durable."""
        pending_items = await self._permission_session.approval_cleanup_for_run(
            session_id=session_id, run_id=run_id, user_id=user_id
        )
        if not pending_items:
            return
        if self._tool_registry_factory is None:
            raise RuntimeError("Terminal approval cleanup requires the tool registry")
        discarded: set[tuple[str, str]] = set()
        for pending in pending_items:
            request = tool_pool_request_from_payload(pending["tool_pool_request"])
            registry = self._tool_registry_factory(request)
            snapshot = (
                compile_tool_execution_snapshot(registry, request)
                if isinstance(registry, ToolRegistry)
                else registry
            )
            for call in pending["calls"]:
                identity = (pending["actor"], call["call_id"])
                if identity in discarded:
                    continue
                tool_def = snapshot.get_tool_def_by_ref(call["tool_ref"])
                if tool_def is None or tool_def.permissions.discard_approval is None:
                    continue
                tool_def.permissions.discard_approval(
                    dict(call["arguments"]),
                    ToolApprovalResolutionContext(
                        actor_id=pending["actor"],
                        session_id=session_id,
                        call_id=call["call_id"],
                        tool_name=call["effective_tool_name"],
                    ),
                )
                discarded.add(identity)

    async def repair_completed_tool_permission_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
        run_id: str | None = None,
    ) -> bool:
        """Retire stale permission state only after reconciliation sees terminal."""

        if run_id is not None:
            await self.discard_tool_approvals_for_run(
                session_id=session_id, run_id=run_id, user_id=user_id or actor
            )
        return await self._permission_session.repair_complete_pending(
            session_id=session_id,
            call_id=call_id,
            actor=actor,
            user_id=user_id,
        )

    async def list_tool_continuation_states(
        self,
        *,
        session_id: str,
        user_id: str,
    ) -> tuple[DurableToolContinuationState, ...]:
        """Return private continuation identities used by cold actor recovery."""

        return await self._permission_session.list_durable_states(
            session_id=session_id,
            user_id=user_id,
        )


__all__ = ["TurnCoordinator"]
