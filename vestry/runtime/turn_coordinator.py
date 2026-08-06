from __future__ import annotations

import asyncio
import json
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable, Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from vestry.application.services.session_titles import SessionTitleService
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.run import AttributionRun
from vestry.attribution.source_snapshot import (
    ToolResultSnapshot,
    persist_tool_result_snapshot_with_retry,
)
from vestry.automation.session_identity import automation_attempt_title
from vestry.infrastructure.rag import Interaction, MemoryService
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    merge_user_answers_into_arguments,
)
from vestry.orchestrator.onboarding_runtime import (
    fail_closed_onboarding_turn_context,
    is_onboarding_route,
    prepare_onboarding_turn_context,
)
from vestry.orchestrator.tool_display import (
    build_tool_call_display,
    build_tool_permission_request_display,
    build_tool_permission_resolved_display,
    build_tool_result_display,
)
from vestry.orchestrator.tool_invocation import validated_discovery_grant
from vestry.orchestrator.tool_outcome import ToolOutcomeAdapter
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
    PermissionDecision,
    ToolPermissionContext,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest, ToolRegistry
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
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
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime import (
    AnswerDocumentEvent,
    AnswerPreviewDeltaEvent,
    AnswerPreviewResetEvent,
    AnswerPreviewRetractEvent,
    ArtifactEvent,
    ProviderAttemptSummary,
    ReasoningDeltaEvent,
    ReasoningWindowCompletedEvent,
    ReasoningWindowStartedEvent,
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
from vestry.runtime.loop.engine import VestryLoop
from vestry.runtime.loop.event_stream import RunEventEmitter
from vestry.runtime.loop.execution import scope_tool_registry_for_turn
from vestry.runtime.loop.models import (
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
from vestry.runtime.providers.contracts import ProviderName
from vestry.runtime.run_usage import run_usage_registry

if TYPE_CHECKING:
    from vestry.orchestrator.onboarding_runtime import OnboardingFacadeFactory
    from vestry.runtime.post_turn.memory_extractor import PostTurnMemoryExtractor

logger = get_logger(__name__)
# Tool name the agent calls to curate a memory inline (PR3). Kept as a
# string constant here so this module does not pull in tools_remember
# (which would create an import cycle at startup since tools.py also
# imports it). Must match ``REMEMBER_TOOL_NAME`` over there.
_REMEMBER_TOOL_NAME = "remember"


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
        started_at = datetime.now(timezone.utc)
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
    if provider == ProviderName.GEMINI.value:
        return ProviderName.GEMINI
    if provider == ProviderName.GLM.value:
        return ProviderName.GLM
    if provider == ProviderName.DEEPSEEK.value:
        return ProviderName.DEEPSEEK
    if provider == ProviderName.QWEN.value:
        return ProviderName.QWEN
    return ProviderName.GLM


def _tool_runtime_state_from_history(
    interactions: Iterable[Interaction | object],
) -> dict[str, Any] | None:
    raw_states: list[dict[str, Any] | None] = []
    interaction_list = list(interactions)
    interaction_list.reverse()

    for interaction in interaction_list:
        interaction_metadata = getattr(interaction, "interaction_metadata", None)
        if interaction_metadata is None and isinstance(interaction, Mapping):
            interaction_metadata = interaction.get("interaction_metadata")
        if not isinstance(interaction_metadata, dict):
            continue
        raw_tool_runtime_state = interaction_metadata.get("tool_runtime_state")
        raw_states.append(
            raw_tool_runtime_state if isinstance(raw_tool_runtime_state, dict) else None
        )

    return merge_tool_runtime_state_payloads(raw_states)


def _merge_discovery_grants_from_prepared_outputs(
    tool_runtime_state: ToolRuntimeState,
    prepared_outputs: Iterable[dict[str, Any]],
    *,
    loop_state: ResponsesLoopState,
    tool_registry: ResponseToolRegistry,
) -> None:
    capability_registry = ToolRegistry(tuple(tool_registry.tool_defs))
    search_def = capability_registry.get("tool_search")
    if search_def is None:
        return
    response_item_rows = loop_state.response_items
    search_calls: dict[str, tuple[int, dict[str, Any]]] = {}
    for item in response_item_rows:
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


def _summarize_markdown(markdown: str) -> str:
    summary = markdown.strip() or "Analysis complete."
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
        onboarding_text_only_closeout=False,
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
    artifacts: list[dict[str, object]] = []
    seen: set[str] = set()

    def add_artifact(artifact: Any) -> None:
        artifact_id = getattr(artifact, "artifact_id", None)
        if not isinstance(artifact_id, str) or not artifact_id or artifact_id in seen:
            return
        seen.add(artifact_id)
        artifacts.append(artifact.model_dump(mode="json"))

    for event in events:
        if isinstance(event, ToolResultEvent):
            for artifact in event.artifacts:
                add_artifact(artifact)
            continue
        if isinstance(event, ArtifactEvent):
            add_artifact(event.artifact)

    if result.output is not None:
        for artifact in result.output.artifacts:
            add_artifact(artifact)

    return artifacts or None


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


def _proposal_approvals_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> list[dict[str, Any]] | None:
    """Build approval rows for session replay from typed proposal results."""
    by_id: dict[str, dict[str, Any]] = {}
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
        proposal_any = out.get("proposal")
        if not isinstance(proposal_any, dict):
            continue
        proposal: dict[str, Any] = proposal_any
        pid = proposal.get("proposal_id")
        action_type = proposal.get("action_type")
        if not isinstance(pid, str) or not isinstance(action_type, str):
            continue
        summary_outer = out.get("summary")
        summary_inner = proposal.get("summary")
        if isinstance(summary_outer, str) and summary_outer.strip():
            summary = summary_outer.strip()
        elif isinstance(summary_inner, str) and summary_inner.strip():
            summary = summary_inner.strip()
        else:
            summary = "Ledger proposal"
        raw_details = proposal.get("details")
        details = raw_details if isinstance(raw_details, dict) else {}
        raw_impact = proposal.get("impact_snapshot")
        impact = raw_impact if isinstance(raw_impact, dict) else None
        raw_status = proposal.get("status")
        status = (
            raw_status
            if raw_status in ("pending", "approved", "rejected")
            else "pending"
        )
        by_id[pid] = {
            "proposal_id": pid,
            "action_type": action_type,
            "summary": summary,
            "details": details,
            "impact": impact,
            "status": status,
        }
    return list(by_id.values()) if by_id else None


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


def _is_answer_preview_runtime_event(event: RuntimeStreamEvent) -> bool:
    return isinstance(
        event,
        AnswerPreviewDeltaEvent | AnswerPreviewRetractEvent | AnswerPreviewResetEvent,
    )


def _public_runtime_events(
    events: Iterable[RuntimeStreamEvent],
) -> tuple[RuntimeStreamEvent, ...]:
    return tuple(
        event
        for event in events
        if not _is_reasoning_runtime_event(event)
        and not _is_answer_preview_runtime_event(event)
    )


def _admission_route_from_events(
    events: Iterable[RuntimeStreamEvent],
) -> TurnRoute | None:
    """Read the canonical route chosen by admission from the public journal."""

    for event in events:
        if not (
            isinstance(event, WorkActivityEvent)
            and event.activity_key == "matching_capabilities"
            and event.status == "completed"
        ):
            continue
        route = thaw_json_object(event.metadata).get("route")
        try:
            return TurnRoute(str(route))
        except ValueError:
            return None
    return None


def _tool_result_status(output: Any) -> str:
    if isinstance(output, Mapping):
        if output.get("error") is True:
            return "error"
        if output.get("kind") in {"tool_error", "tool_cancelled", "tool_timeout"}:
            return "error"
    return "success"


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
        loop: VestryLoop,
        memory_service: MemoryService | None = None,
        tool_permission_store: InMemoryToolPermissionStore | None = None,
        tool_result_store: FileToolResultStore | None = None,
        tool_registry_factory: Callable[[ToolPoolRequest], ResponseToolRegistry]
        | None = None,
        memory_extractor: PostTurnMemoryExtractor | None = None,
        session_title_service: SessionTitleService | None = None,
        background_tasks: set[asyncio.Task[Any]] | None = None,
        onboarding_facade_factory: OnboardingFacadeFactory | None = None,
        intent_checkpoint_store: DurableIntentCheckpointStore | None = None,
        accounting_barrier_store: RunAccountingBarrierStore | None = None,
    ) -> None:
        self._loop = loop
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
        self._memory_extractor = memory_extractor
        self._session_title_service = session_title_service
        self._onboarding_facade_factory = onboarding_facade_factory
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

    async def _load_model_preferences(self, actor: str) -> UserModelPreferences:
        return await load_user_model_preferences(self._memory_service, actor=actor)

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
        expected_active_tip_interaction_id: str | None = None,
        _run_id: str | None = None,
        _surface: str = "agents.ws.user_turn",
        _runtime_metadata: Mapping[str, Any] | None = None,
        _intent_resume: Mapping[str, Any] | None = None,
        _preparation_started_at_ns: int | None = None,
        _actor_timezone: str | None = None,
        _business_date: str | None = None,
        _parent_interaction_id: str | None = None,
        _branch_id: str | None = None,
        _branch_origin_id: str | None = None,
        _sequence_start: int = 0,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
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
                surface=_surface,
                parent_interaction_id=_parent_interaction_id,
                branch_id=_branch_id,
                branch_origin_id=_branch_origin_id,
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
                await self._assert_expected_active_tip(
                    session_id=session_id,
                    expected_active_tip_interaction_id=(
                        expected_active_tip_interaction_id
                    ),
                    user_id=data_user_id,
                )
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
                        preferences_scope(model_preferences),
                        provider_credentials_scope(provider_credentials),
                    ):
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
                        surface=_surface,
                        parent_interaction_id=_parent_interaction_id,
                        branch_id=_branch_id,
                        branch_origin_id=_branch_origin_id,
                        tool_runtime_state=restored_tool_runtime_state,
                        extra_metadata=_runtime_metadata,
                    )
                with (
                    preferences_scope(model_preferences),
                    provider_credentials_scope(provider_credentials),
                ):
                    if self._onboarding_facade_factory is not None:
                        try:
                            turn_context = await prepare_onboarding_turn_context(
                                turn_context,
                                facade_factory=self._onboarding_facade_factory,
                            )
                        except Exception as exc:
                            logger.exception(
                                "onboarding_runtime_context_load_failed",
                                user_id=data_user_id,
                                session_id=session_id,
                                error=str(exc),
                            )
                            turn_context = fail_closed_onboarding_turn_context(
                                turn_context,
                                reason="state_unavailable",
                            )
                    elif is_onboarding_route(turn_context.current_route):
                        turn_context = fail_closed_onboarding_turn_context(
                            turn_context,
                            reason="service_unavailable",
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
                with turn_context.install_runtime_scopes(
                    memory_service=self._memory_service,
                    model_preferences=model_preferences,
                    provider_credentials=provider_credentials,
                ):
                    return await self._loop.execute(
                        request,
                        emitter=emitter,
                        emit_started=False,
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
        try:
            async for event in emitter.stream():
                if _is_reasoning_runtime_event(
                    event
                ) or _is_answer_preview_runtime_event(event):
                    yield event
                    continue
                public_events.append(event)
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
                        parent_interaction_id=_parent_interaction_id,
                        branch_id=_branch_id,
                        branch_origin_id=_branch_origin_id,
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
            stream_events = _public_runtime_events(public_events)
            admission_route = _admission_route_from_events(stream_events)
            interaction_persisted = await self._persist_interaction(
                request,
                final_result,
                events=stream_events,
                parent_interaction_id=_parent_interaction_id,
                branch_id=_branch_id,
                branch_origin_id=_branch_origin_id,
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
            post_terminal_jobs: list[_PostTerminalJobPlan] = []
            if final_result.status is TurnStatus.COMPLETED and interaction_persisted:
                if admission_route is TurnRoute.AGENTIC and not is_onboarding_route(
                    turn_context.current_route
                ):
                    memory_plan = self._memory_extraction_job_plan(
                        run_id=request.run_id,
                        user_id=actor,
                        session_id=session_id,
                        query=query,
                        events=stream_events,
                        automation_id=turn_context.extra_metadata.get(
                            "automation_id"
                        ),
                    )
                    if memory_plan is not None:
                        post_terminal_jobs.append(memory_plan)
                if self._loop.has_shadow_evaluation(final_result):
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
                        terminal_event="run_completed",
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
                        else "run_failed"
                    ),
                    plans=(),
                )
        finally:
            if not producer.done():
                producer.cancel()
            with suppress(asyncio.CancelledError):
                await producer

    async def stream_edit(
        self,
        *,
        session_id: str,
        interaction_id: str,
        query: str,
        provider: str | None,
        provider_model: str | None,
        actor: str,
        provider_options: dict[str, Any] | None = None,
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: list[dict[str, Any]] | None = None,
        expected_active_tip_interaction_id: str | None = None,
        _run_id: str | None = None,
        _runtime_metadata: Mapping[str, Any] | None = None,
        _preparation_started_at_ns: int | None = None,
        _actor_timezone: str | None = None,
        _business_date: str | None = None,
        _sequence_start: int = 0,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        target = await self._get_branch_target(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=user_id or actor,
        )
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
            user_id=user_id or actor,
        )
        async for event in self.stream(
            query=query,
            session_id=session_id,
            provider=provider,
            provider_model=provider_model,
            provider_options=provider_options,
            actor=actor,
            user_id=user_id,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            enable_web_search=enable_web_search,
            mentions=mentions,
            expected_active_tip_interaction_id=None,
            _run_id=_run_id,
            _runtime_metadata=_runtime_metadata,
            _preparation_started_at_ns=_preparation_started_at_ns,
            _actor_timezone=_actor_timezone,
            _business_date=_business_date,
            _surface="agents.ws.edit",
            _parent_interaction_id=target.parent_interaction_id,
            _branch_id=f"branch-{uuid.uuid4()}",
            _branch_origin_id=target.interaction_id,
            _sequence_start=_sequence_start,
        ):
            yield event

    async def stream_regenerate(
        self,
        *,
        session_id: str,
        interaction_id: str,
        query: str | None = None,
        provider: str | None,
        provider_model: str | None,
        actor: str,
        provider_options: dict[str, Any] | None = None,
        user_id: str | None = None,
        current_route: str | None = None,
        active_ledger_id: str | None = None,
        enable_web_search: bool = False,
        mentions: list[dict[str, Any]] | None = None,
        expected_active_tip_interaction_id: str | None = None,
        _run_id: str | None = None,
        _runtime_metadata: Mapping[str, Any] | None = None,
        _preparation_started_at_ns: int | None = None,
        _actor_timezone: str | None = None,
        _business_date: str | None = None,
        _sequence_start: int = 0,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        target = await self._get_branch_target(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=user_id or actor,
        )
        await self._assert_expected_active_tip(
            session_id=session_id,
            expected_active_tip_interaction_id=expected_active_tip_interaction_id,
            user_id=user_id or actor,
        )
        if query is not None and query != target.query:
            raise ValueError("Regenerate query does not match branch target")
        async for event in self.stream(
            query=target.query,
            session_id=session_id,
            provider=provider,
            provider_model=provider_model,
            provider_options=provider_options,
            actor=actor,
            user_id=user_id,
            current_route=current_route,
            active_ledger_id=active_ledger_id,
            enable_web_search=enable_web_search,
            mentions=mentions,
            expected_active_tip_interaction_id=None,
            _run_id=_run_id,
            _runtime_metadata=_runtime_metadata,
            _preparation_started_at_ns=_preparation_started_at_ns,
            _actor_timezone=_actor_timezone,
            _business_date=_business_date,
            _surface="agents.ws.regenerate",
            _parent_interaction_id=target.parent_interaction_id,
            _branch_id=f"branch-{uuid.uuid4()}",
            _branch_origin_id=target.interaction_id,
            _sequence_start=_sequence_start,
        ):
            yield event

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
        _sequence_start: int = 0,
    ) -> AsyncGenerator[RuntimeStreamEvent, None]:
        if not _intent_lease_id.strip():
            raise ValueError("Detached tool continuation requires an intent lease")
        # Bind actor model preferences for the entire resumed turn: the
        # approved tool handler, onboarding preparation, the loop resume,
        # and the post-turn memory-extraction task all resolve model slots.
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
                _sequence_start=_sequence_start,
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
        _sequence_start: int,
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
        if not isinstance(pending.attribution_snapshot, Mapping):
            raise RuntimeError(
                "Pending tool permission is missing its canonical attribution snapshot"
            )
        attribution_snapshot = AttributionRunSnapshot.model_validate_json(
            json.dumps(
                pending.attribution_snapshot,
                ensure_ascii=False,
                separators=(",", ":"),
            )
        )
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
        if self._onboarding_facade_factory is not None:
            try:
                turn_context = await prepare_onboarding_turn_context(
                    turn_context,
                    facade_factory=self._onboarding_facade_factory,
                )
            except Exception as exc:
                logger.exception(
                    "onboarding_runtime_resume_context_load_failed",
                    user_id=data_user_id,
                    session_id=session_id,
                    error=str(exc),
                )
                turn_context = fail_closed_onboarding_turn_context(
                    turn_context,
                    reason="state_unavailable",
                )
        elif is_onboarding_route(turn_context.current_route):
            turn_context = fail_closed_onboarding_turn_context(
                turn_context,
                reason="service_unavailable",
            )

        request_metadata = turn_context.to_metadata()
        tool_registry = self._tool_registry_for_turn(turn_context, request_metadata)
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
        decision = "allow" if approved else "deny"
        resolved_reason = (
            "User approved the action." if approved else "User denied the action."
        )
        resolved_event = emitter.emit(
            ToolPermissionResolvedEvent,
            node="tool_permission",
            call_id=pending.call_id,
            tool_name=pending.effective_tool_name,
            item_id=pending.item_id,
            output_index=pending.output_index,
            provider_turn=pending.provider_turn,
            decision=decision,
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
                if not _has_call_output(prepared_outputs, call_id=pending.call_id):
                    prepared_outputs.append(
                        ToolOutcomeAdapter.function_call_output(
                            call_id=pending.call_id,
                            output=ToolOutcomeAdapter.permission_payload(
                                tool_name=pending.effective_tool_name,
                                decision=denial,
                            ),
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
                async for tool_update in self._execute_resumed_tool_call(
                    pending=pending,
                    tool_registry=tool_registry,
                    tool_runtime_state=tool_runtime_state,
                    session_id=session_id,
                    answers=answers,
                    emitter=emitter,
                    attribution_run=attribution_run,
                    execute_current=execute_current,
                    intent_user_id=data_user_id,
                    intent_run_id=run_id,
                    intent_lease_id=_intent_lease_id,
                    snapshot_ledger_id=turn_context.active_ledger_id,
                ):
                    if isinstance(tool_update, _ResumedToolCallCompleted):
                        resumed_batch = tool_update
                        prepared_outputs.extend(
                            dict(output) for output in tool_update.pending_tool_outputs
                        )
                        continue
                    queued_tool_event = await emitter.queue.get()
                    assert queued_tool_event is tool_update
                    yield tool_update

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
                    parent_interaction_id=turn_context.parent_interaction_id,
                    branch_id=turn_context.branch_id,
                    branch_origin_id=turn_context.branch_origin_id,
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
            }
            resumed_context = turn_context.with_tool_permission_resume(
                resume_payload,
                tool_runtime_state=tool_runtime_state.to_dict(),
            )
            request = resumed_context.to_turn_request()

            with resumed_context.install_runtime_scopes(
                memory_service=self._memory_service,
                model_preferences=model_preferences,
                provider_credentials=provider_credentials,
            ):
                loop_task = asyncio.create_task(
                    self._loop.execute(
                        request,
                        emitter=emitter,
                        emit_started=False,
                    ),
                    name=f"turn-permission-resume-{run_id}",
                )
                try:
                    async for event in emitter.stream():
                        if not (
                            _is_reasoning_runtime_event(event)
                            or _is_answer_preview_runtime_event(event)
                        ) and isinstance(event, ToolPermissionRequestEvent):
                            await self._persist_pending_interaction(
                                request,
                                events=_public_runtime_events(emitter.events),
                                parent_interaction_id=(
                                    resumed_context.parent_interaction_id
                                ),
                                branch_id=resumed_context.branch_id,
                                branch_origin_id=resumed_context.branch_origin_id,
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
                    if not loop_task.done():
                        loop_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await loop_task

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
            interaction_persisted = await self._persist_interaction(
                request,
                final_result,
                events=stream_events,
                parent_interaction_id=resumed_context.parent_interaction_id,
                branch_id=resumed_context.branch_id,
                branch_origin_id=resumed_context.branch_origin_id,
            )
            await self._permission_session.complete_pending(
                session_id=session_id,
                call_id=pending.call_id,
                actor=actor,
                user_id=data_user_id,
            )
            post_terminal_jobs: list[_PostTerminalJobPlan] = []
            if final_result.status is TurnStatus.COMPLETED and interaction_persisted:
                if _admission_route_from_events(
                    stream_events
                ) is TurnRoute.AGENTIC and not is_onboarding_route(
                    resumed_context.current_route
                ):
                    memory_plan = self._memory_extraction_job_plan(
                        run_id=request.run_id,
                        user_id=actor,
                        session_id=session_id,
                        query=query,
                        events=stream_events,
                        automation_id=resumed_context.extra_metadata.get(
                            "automation_id"
                        ),
                    )
                    if memory_plan is not None:
                        post_terminal_jobs.append(memory_plan)
                if self._loop.has_shadow_evaluation(final_result):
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

    async def _get_branch_target(
        self,
        *,
        session_id: str,
        interaction_id: str,
        user_id: str | None = None,
    ) -> Interaction:
        if self._memory_service is None:
            raise KeyError(interaction_id)
        get_interaction = getattr(self._memory_service, "get_interaction", None)
        if not callable(get_interaction):
            raise KeyError(interaction_id)
        target = await get_interaction(
            session_id=session_id,
            interaction_id=interaction_id,
            user_id=user_id,
        )
        if target.interaction_kind not in {None, "", "chat_turn"}:
            raise ValueError("Only chat turns can be branched")
        return target

    async def _assert_expected_active_tip(
        self,
        *,
        session_id: str,
        expected_active_tip_interaction_id: str | None,
        user_id: str | None = None,
    ) -> None:
        if not expected_active_tip_interaction_id or self._memory_service is None:
            return
        get_active_tip = getattr(
            self._memory_service,
            "get_active_tip_interaction_id",
            None,
        )
        if not callable(get_active_tip):
            return
        active_tip = await get_active_tip(session_id, user_id=user_id)
        if active_tip and active_tip != expected_active_tip_interaction_id:
            raise ValueError("Session changed before the branch could start")

    def _tool_registry_for_turn(
        self,
        turn_context: TurnContextSnapshot,
        request_metadata: Mapping[str, Any],
    ) -> ResponseToolRegistry:
        request_ctx = turn_context.tool_pool_request()
        if self._tool_registry_factory is None:
            return ResponseToolRegistry(
                tools=[],
                custom_tool_handlers={},
                request_ctx=request_ctx,
            )
        return scope_tool_registry_for_turn(
            self._tool_registry_factory(request_ctx),
            request_metadata=request_metadata,
        )

    async def _persist_tool_result_snapshot(
        self,
        snapshot: ToolResultSnapshot,
    ) -> None:
        if self._memory_service is None:
            return
        await persist_tool_result_snapshot_with_retry(
            snapshot,
            save_snapshot=self._memory_service.save_tool_result_snapshot,
        )

    async def _execute_resumed_tool_call(
        self,
        *,
        pending,
        tool_registry: ResponseToolRegistry,
        tool_runtime_state: ToolRuntimeState,
        session_id: str,
        answers: dict[str, str] | None,
        emitter: RunEventEmitter,
        attribution_run: AttributionRun,
        execute_current: bool = True,
        intent_user_id: str,
        intent_run_id: str,
        intent_lease_id: str,
        snapshot_ledger_id: str | None,
    ) -> AsyncGenerator[RuntimeStreamEvent | _ResumedToolCallCompleted, None]:
        runtime_handlers = build_runtime_tool_handlers(
            custom_tool_handlers=tool_registry.custom_tool_handlers,
            attribution_run=attribution_run,
            tool_defs=tool_registry.tool_defs,
            intent_store=self._intent_store,
            intent_user_id=intent_user_id,
            intent_session_id=session_id,
            intent_run_id=intent_run_id,
            intent_lease_id=intent_lease_id,
            source_snapshot_sink=(
                self._persist_tool_result_snapshot
                if self._memory_service is not None
                else None
            ),
            snapshot_user_id=intent_user_id,
            snapshot_ledger_id=snapshot_ledger_id,
        )
        handler = runtime_handlers.get(pending.effective_tool_name)
        if handler is None:
            raise KeyError(
                f"No handler registered for tool {pending.effective_tool_name!r}"
            )
        arguments = dict(pending.arguments)
        if pending.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME:
            arguments = merge_user_answers_into_arguments(arguments, answers or {})
        elif answers:
            raise ValueError("answers may only be set when resolving ask_user_question")
        tool_def = tool_registry.get_tool_def_by_ref(pending.tool_ref)
        if tool_def is None:
            raise RuntimeError(
                f"Pending capability {pending.tool_ref!r} is no longer available; "
                "refusing to resume a different version."
            )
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
            item_id=pending.item_id,
            output_index=pending.output_index,
            provider_turn=pending.provider_turn,
            raw_arguments=pending.raw_arguments,
        )
        calls: list[BufferedToolCall] = [call] if execute_current else []
        policy_engine = build_default_tool_policy_engine()
        request_ctx = tool_registry.request_ctx or ToolPoolRequest()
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
                deferred_permission = policy_engine.evaluate(
                    ToolPermissionContext(
                        call_id=deferred.call_id,
                        tool_name=deferred.effective_tool_name,
                        arguments=dict(deferred.arguments),
                        tool_def=deferred_tool_def,
                        request_ctx=request_ctx,
                    )
                )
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
                    status = _tool_result_status(scheduler_update.output)
                    yield emitter.emit(
                        ToolResultEvent,
                        node="tool_permission",
                        call_id=scheduler_update.call_id,
                        tool_name=scheduler_update.tool_name,
                        item_id=scheduler_update.item_id,
                        output_index=scheduler_update.output_index,
                        provider_turn=scheduler_update.provider_turn,
                        status=status,
                        summary=scheduler_update.summary,
                        output=scheduler_update.output,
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
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    # ------------------------------------------------------------------
    # Post-terminal job planning and execution
    # ------------------------------------------------------------------

    def _memory_extraction_job_plan(
        self,
        *,
        run_id: str,
        user_id: str,
        session_id: str,
        query: str,
        events: Iterable[RuntimeStreamEvent],
        automation_id: object = None,
    ) -> _PostTerminalJobPlan | None:
        """Build the memory job before the accounting manifest is frozen."""

        extractor = self._memory_extractor
        if extractor is None or not user_id or automation_id:
            return None

        events_seq = tuple(events)
        remember_called = self._remember_called_in_events(events_seq)
        skip_reason = "agent_already_remembered" if remember_called else None
        messages = self._collect_turn_messages(events_seq, query=query)
        return _PostTerminalJobPlan(
            job_kind="memory_extractor",
            task_name=f"memory-extract-{session_id}",
            operation=lambda: self._run_memory_extraction(
                extractor=extractor,
                run_id=run_id,
                user_id=user_id,
                session_id=session_id,
                messages=messages,
                skip_reason=skip_reason,
            ),
        )

    async def _run_memory_extraction(
        self,
        *,
        extractor: PostTurnMemoryExtractor,
        run_id: str,
        user_id: str,
        session_id: str,
        messages: list[dict[str, Any]],
        skip_reason: str | None,
    ) -> None:
        from vestry.infrastructure.ai_usage import ai_usage_scope

        with ai_usage_scope(
            user_id=user_id,
            scenario="memory_extractor",
            run_id=run_id,
            session_id=session_id,
        ):
            result = await extractor.run(
                user_id=user_id,
                session_id=session_id,
                messages_since_cursor=messages,
                skip_reason=skip_reason,
            )
        logger.info(
            "memory_extractor_completed",
            user_id=user_id,
            session_id=session_id,
            status=result.status,
            reason=result.reason,
            ops_applied=result.ops_applied,
            ops_proposed=result.ops_proposed,
        )
        if result.status == "error":
            raise RuntimeError(
                result.error or result.reason or "memory extraction failed"
            )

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

    @staticmethod
    def _remember_called_in_events(events: Iterable[RuntimeStreamEvent]) -> bool:
        for event in events:
            if (
                isinstance(event, (ToolCallEvent, ToolResultEvent))
                and event.tool_name == _REMEMBER_TOOL_NAME
            ):
                return True
        return False

    @staticmethod
    def _collect_turn_messages(
        events: Iterable[RuntimeStreamEvent],
        *,
        query: str,
    ) -> list[dict[str, Any]]:
        """Build the post-turn transcript fed to the memory extractor.

        Format: a list of ``{"role": "user"|"assistant", "content": str}``
        dicts. Tool calls are collapsed to a single ``[tool: name]`` line
        so the extractor sees what happened without paging through raw
        JSON. The user's original query is always the first entry.
        """
        messages: list[dict[str, Any]] = [{"role": "user", "content": query}]
        tool_markers: list[str] = []
        answer_text: str | None = None
        for event in events:
            if isinstance(event, AnswerDocumentEvent):
                answer_text = event.document.plain_text
            elif isinstance(event, ToolCallEvent):
                tool_name = getattr(event, "tool_name", "")
                if tool_name:
                    tool_markers.append(f"[tool: {tool_name}]")
        assistant_content = "\n".join(
            [*tool_markers, *(item for item in (answer_text,) if item)]
        ).strip()
        if assistant_content:
            messages.append({"role": "assistant", "content": assistant_content})
        return messages

    async def _restore_tool_runtime_state(
        self,
        session_id: str,
        *,
        user_id: str | None = None,
    ) -> dict[str, Any] | None:
        if self._memory_service is None:
            return None
        raw_states: list[dict[str, Any] | None] = []
        retrieve_latest_digest = getattr(
            self._memory_service,
            "retrieve_latest_digest_for_session",
            None,
        )
        if callable(retrieve_latest_digest):
            try:
                latest_digest = await retrieve_latest_digest(
                    session_id=session_id,
                    user_id=user_id,
                )
            except Exception as exc:
                logger.warning(
                    "turn_restore_tool_runtime_state_from_digest_failed",
                    error=str(exc),
                    session_id=session_id,
                )
            else:
                digest_state = getattr(latest_digest, "tool_runtime_state", None)
                raw_states.append(
                    digest_state if isinstance(digest_state, dict) else None
                )
        retrieve_session_history = getattr(
            self._memory_service,
            "retrieve_session_history",
            None,
        )
        if not callable(retrieve_session_history):
            return None
        try:
            interactions = await retrieve_session_history(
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
            interactions = []
        raw_states.append(_tool_runtime_state_from_history(interactions))
        return merge_tool_runtime_state_payloads(raw_states)

    async def _persist_pending_interaction(
        self,
        request: TurnRequest,
        *,
        events: tuple[RuntimeStreamEvent, ...],
        parent_interaction_id: str | None = None,
        branch_id: str | None = None,
        branch_origin_id: str | None = None,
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
            parent_interaction_id=parent_interaction_id,
            branch_id=branch_id,
            branch_origin_id=branch_origin_id,
        )

    async def _persist_interaction(
        self,
        request: TurnRequest,
        result: TurnOutcome,
        *,
        events: tuple[RuntimeStreamEvent, ...],
        parent_interaction_id: str | None = None,
        branch_id: str | None = None,
        branch_origin_id: str | None = None,
    ) -> bool:
        if self._memory_service is None:
            return True

        events = _public_runtime_events(events)
        success = result.status is TurnStatus.COMPLETED
        if success and result.output is None:
            raise RuntimeError("Completed turn result is missing its attributed output")
        document = result.output.document if result.output is not None else None
        attribution = result.output.attribution if result.output is not None else None
        response_text = self._plain_text_from_result(result)
        raw_tool_runtime_state = result.tool_runtime_state
        interaction_metadata: dict[str, Any] = {}
        if isinstance(raw_tool_runtime_state, Mapping) and raw_tool_runtime_state:
            interaction_metadata["tool_runtime_state"] = thaw_json_object(
                raw_tool_runtime_state
            )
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
        approval_rows = _proposal_approvals_from_events(events)
        interaction = Interaction(
            interaction_id=request.run_id,
            session_id=request.session_id or request.run_id,
            parent_interaction_id=parent_interaction_id,
            branch_id=branch_id,
            branch_origin_id=branch_origin_id,
            query=request.query,
            response_summary=_summarize_markdown(response_text),
            tools_used=self._collect_tool_names(events),
            output_schema="attributed_answer_v2",
            thinking_steps=[
                event.model_dump(mode="json", exclude_none=True) for event in events
            ],
            thinking_start_ms=None,
            reasoning_text=_reasoning_text_from_events(events),
            document=document,
            attribution=attribution,
            interaction_kind="chat_turn",
            interaction_metadata=interaction_meta_out,
            approvals=approval_rows,
            tool_permissions=_tool_permissions_from_events(events),
            success=success,
        )

        try:
            await self._memory_service.store_interaction(interaction)
        except Exception as exc:
            logger.warning("turn_interaction_persist_failed", error=str(exc))
            return False
        return True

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
            await memory.get_interaction(
                session_id=session_id,
                interaction_id=interaction_id,
                user_id=user_id,
            )
            return True
        except KeyError:
            pass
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

            with ai_usage_scope(
                user_id=user_id,
                scenario="session_title",
                run_id=run_id,
                session_id=session_id,
            ):
                result = await title_service.generate_title(
                    first_user_query=first_user_query,
                    assistant_response_excerpt=(
                        _summarize_markdown(assistant_response_excerpt)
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
        except Exception as exc:
            logger.warning(
                "session_title_generation_failed",
                session_id=session_id,
                error=str(exc),
            )
            fail = getattr(memory, "fail_session_title_generation", None)
            if callable(fail):
                with suppress(Exception):
                    await fail(
                        session_id,
                        title_error=str(exc),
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

    async def repair_completed_tool_permission_continuation(
        self,
        *,
        session_id: str,
        call_id: str,
        actor: str,
        user_id: str | None = None,
    ) -> bool:
        """Retire stale permission state only after reconciliation sees terminal."""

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
