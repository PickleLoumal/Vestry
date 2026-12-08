from __future__ import annotations

import asyncio
import copy
import inspect
import time
from collections.abc import AsyncIterator, Callable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import sentry_sdk
from sentry_sdk.tracing import Span

from vestry.domain.fx import MissingFxRatesError
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    ClarificationInputError,
    normalize_ask_user_question_arguments,
)
from vestry.orchestrator.tool_contract import (
    ExecutionMode,
    ResourceClaim,
    ToolActivityTitle,
    ToolDef,
    ToolHandler,
)
from vestry.orchestrator.tool_invocation import (
    record_search_result,
    record_skill_dependencies,
)
from vestry.orchestrator.tool_outcome import (
    ToolDependencyUnavailableError,
    ToolOutcome,
    ToolOutcomeKind,
    ToolResponseAction,
    ToolRuntimeFatalError,
    ToolSideEffectState,
    function_call_output,
    permission_payload,
    serialize_model_output,
)
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_pool import ToolExecutionSnapshot
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
    prepare_tool_result,
    project_tool_model_output,
)
from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.durable_intent import stable_payload_sha256

logger = get_logger(__name__)


def _reportable_failure(outcome: ToolOutcome) -> bool:
    if outcome.kind in {
        ToolOutcomeKind.SUCCEEDED,
        ToolOutcomeKind.INPUT_REJECTED,
        ToolOutcomeKind.BLOCKED,
        ToolOutcomeKind.DEFERRED,
        ToolOutcomeKind.CANCELLED,
    }:
        return False
    if (
        outcome.kind is ToolOutcomeKind.HANDLER_FAILED
        and outcome.side_effect_state is ToolSideEffectState.NONE
    ):
        # The caller already has the repair instruction. A failed or uncertain
        # write, an invalid output contract, and unexpected exceptions stay visible.
        return not (
            outcome.response_action is ToolResponseAction.REPAIR_CALL
            or outcome.error_code
            in {"gmail_not_connected", "reauth_required", "attachment_not_found"}
            or isinstance(outcome.diagnostic_exception, MissingFxRatesError)
        )
    return True


def _tool_code_location(handler: ToolHandler) -> dict[str, str | int]:
    owner = inspect.unwrap(handler)
    code = getattr(owner, "__code__", None)
    if code is None:
        return {}
    return {
        "code.file.path": code.co_filename,
        "code.function.name": code.co_qualname,
        "code.line.number": code.co_firstlineno,
    }


@dataclass(frozen=True, slots=True)
class BufferedToolCall:
    index: int
    call_id: str
    wire_tool_name: str
    effective_tool_name: str
    tool_ref: str
    arguments: dict[str, Any]
    tool_def: ToolDef | None
    handler: ToolHandler
    permission: PermissionDecision | None
    resource_claims: tuple[ResourceClaim, ...] = ()
    interrupt_behavior: Literal["cancel", "block"] | None = None
    deadline_seconds: float | None = None
    item_id: str | None = None
    output_index: int | None = None
    provider_turn: int = 0
    raw_arguments: str | None = field(default=None, compare=False, repr=False)
    activity_title: ToolActivityTitle | None = field(
        init=False, default=None, compare=False
    )

    def __post_init__(self) -> None:
        # Frozen provider arguments also survive permission checkpoints. Business
        # arguments remain the sole inputs to handlers, policies and cache keys.
        if self.tool_def is not None and self.tool_def.display.model_activity_title:
            object.__setattr__(
                self, "activity_title", ToolActivityTitle.from_wire(self.raw_arguments)
            )


@dataclass(frozen=True, slots=True)
class SchedulerPermissionResolved:
    call_id: str
    tool_name: str
    decision: str
    reason: str | None = None
    matched_rule: str | None = None
    # Preserve the immutable registry contract chosen when the provider call was
    # buffered. Downstream runtime projection must not re-classify the tool from
    # its name after a permission continuation or registry refresh.
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class SchedulerPermissionRequest:
    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str | None = None
    matched_rule: str | None = None
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class SchedulerToolStart:
    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    execution_group: SchedulerExecutionGroup | None = None
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)
    activity_title: ToolActivityTitle | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class SchedulerToolResult:
    call_id: str
    tool_name: str
    outcome: ToolOutcome
    event_output: Any
    duration_ms: int
    execution_group: SchedulerExecutionGroup | None = None
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)
    activity_title: ToolActivityTitle | None = field(default=None, compare=False)

    @property
    def summary(self) -> str:
        return self.outcome.summary

    @property
    def output(self) -> Any:
        return self.event_output

    @property
    def evidence(self) -> list[dict[str, Any]] | None:
        return self.outcome.evidence()


@dataclass(frozen=True, slots=True)
class SchedulerExecutionGroup:
    """Stable scheduler-owned grouping metadata for one execution batch."""

    id: str
    mode: Literal["parallel", "sequential"]
    index: int
    size: int


SchedulerEvent = (
    SchedulerPermissionResolved
    | SchedulerPermissionRequest
    | SchedulerToolStart
    | SchedulerToolResult
)
SchedulerEventSink = Callable[[SchedulerEvent], None]
_active_provider_turn: ContextVar[int] = ContextVar(
    "vestry_active_tool_provider_turn",
    default=0,
)


def get_active_tool_provider_turn() -> int:
    return _active_provider_turn.get()


def _emit_scheduler_event(
    ordered_events: list[SchedulerEvent],
    event: SchedulerEvent,
    *,
    event_sink: SchedulerEventSink | None,
) -> None:
    ordered_events.append(event)
    if event_sink is not None:
        event_sink(event)


@dataclass(frozen=True, slots=True)
class ScheduledTurnResult:
    events: tuple[SchedulerEvent, ...]
    pending_tool_outputs: tuple[dict[str, Any], ...]
    pending_permission_requests: tuple[dict[str, Any], ...]
    deferred_calls: tuple[BufferedToolCall, ...]
    turn_result_chars: int


_UNMATERIALIZED = object()


@dataclass(frozen=True, slots=True)
class _RawToolExecution:
    call: BufferedToolCall
    outcome: ToolOutcome
    duration_ms: int
    execution_group: SchedulerExecutionGroup | None = None
    exception: Exception | None = field(default=None, repr=False, compare=False)
    diagnostic_span: Span | None = field(default=None, repr=False, compare=False)
    _public_output: Any = field(default=_UNMATERIALIZED, repr=False, compare=False)
    _model_projection: tuple[Any, str] | None = field(
        default=None, repr=False, compare=False
    )

    @property
    def public_output(self) -> Any:
        if self._public_output is _UNMATERIALIZED:
            object.__setattr__(self, "_public_output", self.outcome.public_payload())
        return self._public_output

    @property
    def model_projection(self) -> tuple[Any, str]:
        if self._model_projection is None:
            output = project_tool_model_output(self.public_output, self.call.tool_def)
            object.__setattr__(
                self, "_model_projection", (output, serialize_model_output(output))
            )
        return self._model_projection


class ToolSchedulerV2:
    def __init__(
        self,
        *,
        tool_runtime_state: ToolRuntimeState,
        tool_result_store: FileToolResultStore | None = None,
        aggregate_result_budget_chars: int | None = None,
        max_concurrency: int = 4,
        discovery_snapshot: ToolExecutionSnapshot | None = None,
    ) -> None:
        self._tool_runtime_state = tool_runtime_state
        self._tool_result_store = tool_result_store
        self._aggregate_result_budget_chars = aggregate_result_budget_chars
        self._max_concurrency = max(1, max_concurrency)
        self._discovery_snapshot = discovery_snapshot

    def _record_discovery_grants(
        self, call: BufferedToolCall, outcome: ToolOutcome
    ) -> None:
        snapshot = self._discovery_snapshot
        name = call.wire_tool_name
        if (
            snapshot is None
            or name not in {"Skill", "tool_search"}
            or not outcome.succeeded
        ):
            return
        tool = snapshot.registry.get(name)
        if (
            tool is None
            or call.effective_tool_name != name
            or call.tool_ref != tool.tool_ref
        ):
            return
        payload = outcome.canonical_payload()
        if name == "tool_search":
            record_search_result(
                payload,
                registry=snapshot.registry,
                runtime_state=self._tool_runtime_state,
                provider_turn=call.provider_turn,
            )
        elif isinstance(payload, dict):
            skill_id, version = payload.get("active_skill_id"), payload.get("version")
            if (
                isinstance(skill_id, str)
                and skill_id in self._tool_runtime_state.active_skills
                and isinstance(version, str)
            ):
                record_skill_dependencies(
                    skill_id,
                    version=version,
                    snapshot=snapshot,
                    runtime_state=self._tool_runtime_state,
                    provider_turn=call.provider_turn,
                )

    @staticmethod
    def can_start_early_read(call: BufferedToolCall) -> bool:
        # Business read permission alone is insufficient: physical effects are
        # classified independently, and proposals retain their batch/ask gate.
        return bool(
            call.tool_def is not None
            and call.tool_def.execution_mode is ExecutionMode.READ
            and not call.tool_def.runtime.requires_committed_response
            and call.permission is not None
            and call.permission.decision in {"allow", "passthrough"}
            and not _is_proposal_call(call)
            and all(claim.access != "write" for claim in call.resource_claims)
        )

    def start_early_read(
        self,
        call: BufferedToolCall,
        *,
        semaphore: asyncio.Semaphore,
        preceding: tuple[tuple[BufferedToolCall, asyncio.Task[_RawToolExecution]], ...],
    ) -> asyncio.Task[_RawToolExecution]:
        if not self.can_start_early_read(call):
            raise ValueError(
                "Only admitted physical reads may start before response completion"
            )

        async def execute() -> _RawToolExecution:
            # Preserve resource ordering even while complete calls arrive one
            # at a time. No result/discovery/budget state is committed here.
            for prior_call, task in preceding:
                if _claims_conflict(prior_call, call):
                    await asyncio.shield(task)
            async with semaphore:
                token = set_active_tool_runtime_state(self._tool_runtime_state)
                try:
                    return await self._execute_call(call, cancel_on_interrupt=False)
                finally:
                    reset_active_tool_runtime_state(token)

        return asyncio.create_task(execute())

    async def execute_turn(
        self,
        calls: tuple[BufferedToolCall, ...],
        *,
        session_id: str | None,
        event_sink: SchedulerEventSink | None = None,
        max_concurrency: int | None = None,
        early_reads: Mapping[str, asyncio.Task[_RawToolExecution]] | None = None,
    ) -> ScheduledTurnResult:
        cv_token = set_active_tool_runtime_state(self._tool_runtime_state)
        try:
            return await self._execute_turn_body(
                calls,
                session_id=session_id,
                event_sink=event_sink,
                early_reads=early_reads or {},
                max_concurrency=(
                    self._max_concurrency
                    if max_concurrency is None
                    else min(self._max_concurrency, max(1, max_concurrency))
                ),
            )
        finally:
            reset_active_tool_runtime_state(cv_token)

    async def _execute_turn_body(
        self,
        calls: tuple[BufferedToolCall, ...],
        *,
        session_id: str | None,
        event_sink: SchedulerEventSink | None,
        max_concurrency: int,
        early_reads: Mapping[str, asyncio.Task[_RawToolExecution]],
    ) -> ScheduledTurnResult:
        pending_output_map: dict[str, dict[str, Any]] = {}
        pending_permission_requests: list[dict[str, Any]] = []
        deferred_calls: list[BufferedToolCall] = []
        ordered_events: list[SchedulerEvent] = []
        turn_result_chars = 0
        index = 0
        while index < len(calls):
            call = calls[index]
            if _should_sequence_proposal_after_ask(call, calls[index + 1 :]):
                _emit_scheduler_event(
                    ordered_events,
                    SchedulerToolStart(
                        call_id=call.call_id,
                        tool_name=call.effective_tool_name,
                        activity_title=call.activity_title,
                        arguments=dict(call.arguments),
                        tool_def=call.tool_def,
                        item_id=call.item_id,
                        output_index=call.output_index,
                        provider_turn=call.provider_turn,
                    ),
                    event_sink=event_sink,
                )
                turn_result_chars = self._record_raw_result(
                    _RawToolExecution(
                        call=call,
                        outcome=ToolOutcome.deferred(
                            tool_name=call.effective_tool_name,
                            reason="requires_clarification",
                            summary=(
                                f"{call.effective_tool_name} was deferred until the "
                                "requested clarification is answered."
                            ),
                        ),
                        duration_ms=0,
                    ),
                    ordered_events=ordered_events,
                    output_map=pending_output_map,
                    session_id=session_id,
                    current_turn_chars=turn_result_chars,
                    event_sink=event_sink,
                )
                index += 1
                continue
            permission = call.permission

            if permission is not None and permission.decision == "deny":
                denial_output = permission_payload(
                    tool_name=call.effective_tool_name,
                    decision=permission,
                )
                denial_outcome = ToolOutcome.permission_denied(
                    tool_name=call.effective_tool_name,
                    decision=permission,
                )
                _emit_scheduler_event(
                    ordered_events,
                    SchedulerPermissionResolved(
                        call_id=call.call_id,
                        tool_name=call.effective_tool_name,
                        decision="deny",
                        reason=permission.reason,
                        matched_rule=permission.rule_id,
                        tool_def=call.tool_def,
                        item_id=call.item_id,
                        output_index=call.output_index,
                        provider_turn=call.provider_turn,
                    ),
                    event_sink=event_sink,
                )
                _emit_scheduler_event(
                    ordered_events,
                    SchedulerToolResult(
                        call_id=call.call_id,
                        tool_name=call.effective_tool_name,
                        outcome=denial_outcome,
                        event_output=denial_output,
                        duration_ms=0,
                        tool_def=call.tool_def,
                        item_id=call.item_id,
                        output_index=call.output_index,
                        provider_turn=call.provider_turn,
                    ),
                    event_sink=event_sink,
                )
                logger.info(
                    "tool_invocation_completed",
                    **denial_outcome.telemetry_preview(duration_ms=0),
                )
                pending_output_map[call.call_id] = function_call_output(
                    call_id=call.call_id,
                    output=denial_output,
                )
                index += 1
                continue

            if permission is not None and permission.decision == "ask":
                try:
                    request_arguments = _normalize_permission_request_arguments(call)
                except Exception as exc:
                    _emit_scheduler_event(
                        ordered_events,
                        SchedulerToolStart(
                            call_id=call.call_id,
                            tool_name=call.effective_tool_name,
                            activity_title=call.activity_title,
                            arguments=dict(call.arguments),
                            tool_def=call.tool_def,
                            item_id=call.item_id,
                            output_index=call.output_index,
                            provider_turn=call.provider_turn,
                        ),
                        event_sink=event_sink,
                    )
                    if (
                        call.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME
                        and isinstance(exc, ClarificationInputError)
                    ):
                        failed_outcome = ToolOutcome.input_rejected(
                            tool_name=call.effective_tool_name,
                            summary=str(exc),
                            details={"retryable": True, "recovery": exc.recovery},
                        )
                    else:
                        raise ToolRuntimeFatalError(
                            f"{call.effective_tool_name} permission matcher violated "
                            "its owned contract"
                        ) from exc
                    turn_result_chars = self._record_raw_result(
                        _RawToolExecution(
                            call=call,
                            outcome=failed_outcome,
                            duration_ms=0,
                            exception=exc,
                        ),
                        ordered_events=ordered_events,
                        output_map=pending_output_map,
                        session_id=session_id,
                        current_turn_chars=turn_result_chars,
                        event_sink=event_sink,
                    )
                    index += 1
                    continue
                request = {
                    "call_id": call.call_id,
                    "tool_name": call.effective_tool_name,
                    "wire_tool_name": call.wire_tool_name,
                    "tool_ref": call.tool_ref,
                    "arguments": request_arguments,
                    "reason": permission.reason,
                    "matched_rule": permission.rule_id,
                }
                if call.item_id is not None:
                    request["item_id"] = call.item_id
                    request["provider_turn"] = call.provider_turn
                if call.output_index is not None:
                    request["output_index"] = call.output_index
                if call.raw_arguments is not None:
                    request["raw_arguments"] = call.raw_arguments
                pending_permission_requests.append(request)
                _emit_scheduler_event(
                    ordered_events,
                    SchedulerPermissionRequest(
                        call_id=call.call_id,
                        tool_name=call.effective_tool_name,
                        arguments=request_arguments,
                        reason=permission.reason,
                        matched_rule=permission.rule_id,
                        tool_def=call.tool_def,
                        item_id=call.item_id,
                        output_index=call.output_index,
                        provider_turn=call.provider_turn,
                    ),
                    event_sink=event_sink,
                )
                deferred_calls.extend(calls[index + 1 :])
                break

            group = [call]
            index += 1
            while index < len(calls):
                next_call = calls[index]
                next_permission = next_call.permission
                if next_permission is not None and next_permission.decision in {
                    "ask",
                    "deny",
                }:
                    break
                if any(_claims_conflict(next_call, grouped) for grouped in group):
                    break
                group.append(next_call)
                index += 1

            next_permission = calls[index].permission if index < len(calls) else None
            has_upcoming_ask = (
                next_permission is not None and next_permission.decision == "ask"
            )
            (
                group_events,
                group_outputs,
                turn_result_chars,
            ) = await self._execute_ready_group(
                tuple(group),
                session_id=session_id,
                current_turn_chars=turn_result_chars,
                has_permission_interrupt=has_upcoming_ask,
                early_reads=early_reads,
                event_sink=event_sink,
                max_concurrency=max_concurrency,
            )
            ordered_events.extend(group_events)
            pending_output_map.update(group_outputs)

        ordered_outputs: list[dict[str, Any]] = []
        for call in calls:
            prepared_output = pending_output_map.get(call.call_id)
            if prepared_output is not None:
                ordered_outputs.append(prepared_output)

        return ScheduledTurnResult(
            events=tuple(ordered_events),
            pending_tool_outputs=tuple(ordered_outputs),
            pending_permission_requests=tuple(pending_permission_requests),
            deferred_calls=tuple(deferred_calls),
            turn_result_chars=turn_result_chars,
        )

    async def _execute_ready_group(
        self,
        group: tuple[BufferedToolCall, ...],
        *,
        session_id: str | None,
        current_turn_chars: int,
        has_permission_interrupt: bool,
        event_sink: SchedulerEventSink | None,
        max_concurrency: int,
        early_reads: Mapping[str, asyncio.Task[_RawToolExecution]],
    ) -> tuple[list[SchedulerEvent], dict[str, dict[str, Any]], int]:
        ordered_events: list[SchedulerEvent] = []
        output_map: dict[str, dict[str, Any]] = {}
        execution_groups = {
            call.call_id: _execution_group_for_call(group, call) for call in group
        }

        if len(group) > 1:
            for call in group:
                permission = call.permission
                if permission is not None and permission.decision == "passthrough":
                    _emit_scheduler_event(
                        ordered_events,
                        SchedulerPermissionResolved(
                            call_id=call.call_id,
                            tool_name=call.effective_tool_name,
                            decision="passthrough",
                            reason=permission.reason,
                            matched_rule=permission.rule_id,
                            tool_def=call.tool_def,
                            item_id=call.item_id,
                            output_index=call.output_index,
                            provider_turn=call.provider_turn,
                        ),
                        event_sink=event_sink,
                    )
            raw_results_by_call_id: dict[str, _RawToolExecution] = {}
            async for raw_result in self._stream_parallel_group(
                group,
                has_permission_interrupt=has_permission_interrupt,
                early_reads=early_reads,
                execution_groups=execution_groups,
                ordered_events=ordered_events,
                session_id=session_id,
                event_sink=event_sink,
                max_concurrency=max_concurrency,
            ):
                raw_results_by_call_id[raw_result.call.call_id] = raw_result

            # UI lifecycle follows actual completion time. Provider outputs and
            # aggregate-result budgeting remain deterministic in the model's
            # original call order.
            for call in sorted(group, key=lambda candidate: candidate.index):
                raw_result = raw_results_by_call_id[call.call_id]
                current_turn_chars = self._prepare_raw_result_output(
                    raw_result,
                    output_map=output_map,
                    session_id=session_id,
                    current_turn_chars=current_turn_chars,
                )
            return ordered_events, output_map, current_turn_chars

        for call in group:
            permission = call.permission
            if permission is not None and permission.decision == "passthrough":
                _emit_scheduler_event(
                    ordered_events,
                    SchedulerPermissionResolved(
                        call_id=call.call_id,
                        tool_name=call.effective_tool_name,
                        decision="passthrough",
                        reason=permission.reason,
                        matched_rule=permission.rule_id,
                        tool_def=call.tool_def,
                        item_id=call.item_id,
                        output_index=call.output_index,
                        provider_turn=call.provider_turn,
                    ),
                    event_sink=event_sink,
                )
            _emit_scheduler_event(
                ordered_events,
                SchedulerToolStart(
                    call_id=call.call_id,
                    tool_name=call.effective_tool_name,
                    activity_title=call.activity_title,
                    arguments=dict(call.arguments),
                    execution_group=execution_groups[call.call_id],
                    tool_def=call.tool_def,
                    item_id=call.item_id,
                    output_index=call.output_index,
                    provider_turn=call.provider_turn,
                ),
                event_sink=event_sink,
            )
            raw_result = await self._execute_call(
                call,
                cancel_on_interrupt=(
                    has_permission_interrupt and _interrupt_behavior(call) == "cancel"
                ),
                execution_group=execution_groups[call.call_id],
                early_read=early_reads.get(call.call_id),
            )
            current_turn_chars = self._record_raw_result(
                raw_result,
                ordered_events=ordered_events,
                output_map=output_map,
                session_id=session_id,
                current_turn_chars=current_turn_chars,
                event_sink=event_sink,
            )

        return ordered_events, output_map, current_turn_chars

    def _record_raw_result(
        self,
        raw_result: _RawToolExecution,
        *,
        ordered_events: list[SchedulerEvent],
        output_map: dict[str, dict[str, Any]],
        session_id: str | None,
        current_turn_chars: int,
        event_sink: SchedulerEventSink | None,
    ) -> int:
        self._emit_raw_result_event(
            raw_result,
            ordered_events=ordered_events,
            session_id=session_id,
            event_sink=event_sink,
        )
        return self._prepare_raw_result_output(
            raw_result,
            output_map=output_map,
            session_id=session_id,
            current_turn_chars=current_turn_chars,
        )

    def _emit_raw_result_event(
        self,
        raw_result: _RawToolExecution,
        *,
        ordered_events: list[SchedulerEvent],
        session_id: str | None,
        event_sink: SchedulerEventSink | None,
    ) -> None:
        outcome = raw_result.outcome
        # One diagnostic per invocation, including handled failures that let the
        # model continue. Keep live exceptions here, outside durable tool data.
        public_output = copy.deepcopy(raw_result.public_output)
        report = _reportable_failure(outcome)
        log = logger.error if report else logger.info
        exc = raw_result.exception or outcome.diagnostic_exception
        with sentry_sdk.new_scope() as scope:
            if raw_result.diagnostic_span is not None:
                scope.span = raw_result.diagnostic_span
            log(
                "tool_invocation_completed",
                **outcome.telemetry_preview(duration_ms=raw_result.duration_ms),
                call_id=raw_result.call.call_id,
                session_id=session_id,
                tool_ref=raw_result.call.tool_ref,
                provider_turn=raw_result.call.provider_turn,
                stage=(
                    "input_validation"
                    if outcome.kind is ToolOutcomeKind.INPUT_REJECTED
                    else "permission_preparation"
                    if outcome.kind is ToolOutcomeKind.PREPARATION_FAILED
                    else "tool_execution"
                ),
                action=raw_result.call.arguments.get("action"),
                **_tool_code_location(raw_result.call.handler),
                exc_info=(type(exc), exc, exc.__traceback__) if exc else None,
            )
        self._record_discovery_grants(raw_result.call, outcome)

        summary = outcome.summary
        event_output = public_output
        results = (
            raw_result.call.tool_def.results
            if raw_result.call.tool_def is not None
            else None
        )
        persist_above_chars = (
            results.persist_above_chars if results is not None else None
        )
        if (
            persist_above_chars is not None
            and self._tool_result_store is not None
            and len(raw_result.model_projection[1]) > persist_above_chars
        ):
            live_prepared = prepare_tool_result(
                call_id=raw_result.call.call_id,
                tool_name=raw_result.call.effective_tool_name,
                output=public_output,
                tool_def=raw_result.call.tool_def,
                tool_result_store=self._tool_result_store,
                tool_runtime_state=self._tool_runtime_state,
                session_id=session_id,
                current_turn_chars=0,
                aggregate_budget_chars=None,
                summary=summary,
                model_projection=raw_result.model_projection,
                original_char_count=len(outcome.serialized_public_payload()),
            )
            event_output = live_prepared.event_output
        result_event = SchedulerToolResult(
            activity_title=raw_result.call.activity_title,
            call_id=raw_result.call.call_id,
            tool_name=raw_result.call.effective_tool_name,
            outcome=outcome,
            event_output=event_output,
            duration_ms=raw_result.duration_ms,
            execution_group=raw_result.execution_group,
            tool_def=raw_result.call.tool_def,
            item_id=raw_result.call.item_id,
            output_index=raw_result.call.output_index,
            provider_turn=raw_result.call.provider_turn,
        )
        _emit_scheduler_event(
            ordered_events,
            result_event,
            event_sink=event_sink,
        )

    def _prepare_raw_result_output(
        self,
        raw_result: _RawToolExecution,
        *,
        output_map: dict[str, dict[str, Any]],
        session_id: str | None,
        current_turn_chars: int,
    ) -> int:
        outcome = raw_result.outcome
        summary = outcome.summary
        prepared_output = prepare_tool_result(
            call_id=raw_result.call.call_id,
            tool_name=raw_result.call.effective_tool_name,
            output=raw_result.public_output,
            tool_def=raw_result.call.tool_def,
            tool_result_store=self._tool_result_store,
            tool_runtime_state=self._tool_runtime_state,
            session_id=session_id,
            current_turn_chars=current_turn_chars,
            aggregate_budget_chars=self._aggregate_result_budget_chars,
            summary=summary,
            model_projection=raw_result.model_projection,
            original_char_count=len(outcome.serialized_public_payload()),
        )
        next_turn_chars = current_turn_chars + prepared_output.model_char_count
        output_map[raw_result.call.call_id] = {
            "type": "function_call_output",
            "call_id": raw_result.call.call_id,
            "output": prepared_output.serialized_model_output,
        }
        return next_turn_chars

    async def _stream_parallel_group(
        self,
        group: tuple[BufferedToolCall, ...],
        *,
        has_permission_interrupt: bool,
        execution_groups: Mapping[str, SchedulerExecutionGroup | None],
        ordered_events: list[SchedulerEvent],
        session_id: str | None,
        event_sink: SchedulerEventSink | None,
        max_concurrency: int,
        early_reads: Mapping[str, asyncio.Task[_RawToolExecution]],
    ) -> AsyncIterator[_RawToolExecution]:
        semaphore = asyncio.Semaphore(max_concurrency)

        async def _run(call: BufferedToolCall) -> _RawToolExecution:
            async with semaphore:
                _emit_scheduler_event(
                    ordered_events,
                    SchedulerToolStart(
                        call_id=call.call_id,
                        tool_name=call.effective_tool_name,
                        activity_title=call.activity_title,
                        arguments=dict(call.arguments),
                        execution_group=execution_groups[call.call_id],
                        tool_def=call.tool_def,
                        item_id=call.item_id,
                        output_index=call.output_index,
                        provider_turn=call.provider_turn,
                    ),
                    event_sink=event_sink,
                )
                raw_result = await self._execute_call(
                    call,
                    cancel_on_interrupt=(
                        has_permission_interrupt
                        and _interrupt_behavior(call) == "cancel"
                    ),
                    execution_group=execution_groups[call.call_id],
                    early_read=early_reads.get(call.call_id),
                )
                # Publish completion before releasing the execution slot. This
                # keeps ``tool_start`` truthful and prevents a queued tool from
                # appearing to overlap a handler that has already finished but
                # whose result has not yet reached the runtime stream.
                self._emit_raw_result_event(
                    raw_result,
                    ordered_events=ordered_events,
                    session_id=session_id,
                    event_sink=event_sink,
                )
                return raw_result

        tasks = [asyncio.create_task(_run(call)) for call in group]
        try:
            for completed in asyncio.as_completed(tasks):
                yield await completed
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _execute_call(
        self,
        call: BufferedToolCall,
        *,
        cancel_on_interrupt: bool,
        execution_group: SchedulerExecutionGroup | None = None,
        early_read: asyncio.Task[_RawToolExecution] | None = None,
    ) -> _RawToolExecution:
        if early_read is not None:
            if cancel_on_interrupt and not early_read.done():
                early_read.cancel()
                await asyncio.gather(early_read, return_exceptions=True)
                return _RawToolExecution(
                    call=call,
                    outcome=ToolOutcome.cancelled(
                        tool_name=call.effective_tool_name,
                        execution_mode=ExecutionMode.READ,
                    ),
                    duration_ms=0,
                    execution_group=execution_group,
                )
            return replace(await early_read, execution_group=execution_group)
        token = _active_provider_turn.set(call.provider_turn)
        try:
            with (
                sentry_sdk.new_scope() as tool_scope,
                sentry_sdk.start_span(
                    op="gen_ai.execute_tool",
                    name=f"execute_tool {call.effective_tool_name}",
                ) as span,
            ):
                for key, value in {
                    "call_id": call.call_id,
                    "tool_name": call.effective_tool_name,
                }.items():
                    tool_scope.set_tag(key, value)
                    tool_scope.set_attribute(key, value)
                for key, value in {
                    **_tool_code_location(call.handler),
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.agent.name": "Vestry",
                    "gen_ai.tool.name": call.effective_tool_name,
                    "gen_ai.tool.call.id": call.call_id,
                    "call_id": call.call_id,
                    "tool_name": call.effective_tool_name,
                    "provider_turn": call.provider_turn,
                }.items():
                    if value is not None:
                        span.set_data(key, value)
                raw = await self._execute_call_body(
                    call,
                    cancel_on_interrupt=cancel_on_interrupt,
                    execution_group=execution_group,
                )
                span.set_data("tool.outcome", raw.outcome.kind.value)
                if raw.outcome.error_code:
                    span.set_data("error_code", raw.outcome.error_code)
                    span.set_data("error.type", raw.outcome.error_code)
                span.set_status(
                    "internal_error" if _reportable_failure(raw.outcome) else "ok"
                )
                return replace(raw, diagnostic_span=span)
        finally:
            _active_provider_turn.reset(token)

    async def _execute_call_body(
        self,
        call: BufferedToolCall,
        *,
        cancel_on_interrupt: bool,
        execution_group: SchedulerExecutionGroup | None = None,
    ) -> _RawToolExecution:
        started_at = time.perf_counter()
        effective_arguments = dict(call.arguments)
        operation_key = _operation_key(call)
        scope: Literal["operation", "tool"] = "operation"
        prior_error_code = self._tool_runtime_state.uncertain_tool_operations.get(
            operation_key
        )
        if prior_error_code is None:
            scope = "tool"
            prior_error_code = self._tool_runtime_state.nonretryable_failure_for(
                call.effective_tool_name
            )
        if prior_error_code is not None:
            return _RawToolExecution(
                call=call,
                outcome=ToolOutcome.nonretryable_retry_blocked(
                    tool_name=call.effective_tool_name,
                    prior_error_code=prior_error_code,
                    scope=scope,
                ),
                duration_ms=0,
                execution_group=execution_group,
            )

        exception: Exception | None = None
        deadline_seconds = _deadline_seconds(call)
        try:
            if cancel_on_interrupt:
                task = asyncio.create_task(
                    call.handler(effective_arguments, call_id=call.call_id)
                )
                for _ in range(2):
                    await asyncio.sleep(0)
                    if task.done():
                        break
                if not task.done():
                    task.cancel()
                raw_output = await task
            else:
                if deadline_seconds is not None:
                    raw_output = await asyncio.wait_for(
                        call.handler(effective_arguments, call_id=call.call_id),
                        timeout=deadline_seconds,
                    )
                else:
                    raw_output = await call.handler(
                        effective_arguments,
                        call_id=call.call_id,
                    )
        except asyncio.CancelledError:
            if not cancel_on_interrupt:
                raise
            outcome = ToolOutcome.cancelled(
                tool_name=call.effective_tool_name,
                execution_mode=_execution_mode(call),
            )
        except ToolRuntimeFatalError:
            raise
        except ToolDependencyUnavailableError as exc:
            exception = exc
            outcome = ToolOutcome.dependency_unavailable(
                tool_name=call.effective_tool_name,
                error_type=type(exc).__name__,
                error_code=exc.error_code,
                execution_mode=_execution_mode(call),
            )
        except TimeoutError as exc:
            exception = exc
            outcome = ToolOutcome.timed_out(
                tool_name=call.effective_tool_name,
                deadline_seconds=deadline_seconds,
                execution_mode=_execution_mode(call),
            )
        except Exception as exc:
            exception = exc
            from vestry.orchestrator.tool_runtime_handlers import _tool_failure_outcome

            outcome = _tool_failure_outcome(
                call.effective_tool_name,
                exc,
                execution_mode=_execution_mode(call),
                arguments=call.arguments,
            )
        else:
            try:
                outcome = ToolOutcome.from_handler_output(
                    tool_name=call.effective_tool_name,
                    output=raw_output,
                    execution_mode=_execution_mode(call),
                )
            except (TypeError, ValueError) as exc:
                exception = exc
                outcome = ToolOutcome.output_rejected(
                    tool_name=call.effective_tool_name,
                    stage="json_serialization",
                    cause_type=type(exc).__name__,
                    execution_mode=_execution_mode(call),
                )

        barrier_scope = outcome.retry_barrier_scope
        if barrier_scope is not None:
            assert outcome.error_code is not None
            if barrier_scope == "operation":
                self._tool_runtime_state.record_uncertain_operation(
                    operation_key, outcome.error_code
                )
            else:
                self._tool_runtime_state.record_nonretryable_tool_failure(
                    tool_name=call.effective_tool_name,
                    error_code=outcome.error_code,
                )
        duration_ms = int((time.perf_counter() - started_at) * 1000)
        return _RawToolExecution(
            call=call,
            outcome=outcome,
            duration_ms=duration_ms,
            execution_group=execution_group,
            exception=exception,
        )


def _execution_group_for_call(
    group: tuple[BufferedToolCall, ...],
    call: BufferedToolCall,
) -> SchedulerExecutionGroup | None:
    """Describe the user-visible execution batch."""

    if not group:
        raise ValueError("execution group cannot be empty")
    if len(group) <= 1:
        return None
    index = group.index(call)
    return SchedulerExecutionGroup(
        id=f"tool-group:{group[0].call_id}",
        mode="parallel",
        index=index,
        size=len(group),
    )


def _normalize_permission_request_arguments(call: BufferedToolCall) -> dict[str, Any]:
    if call.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME:
        return normalize_ask_user_question_arguments(
            call.arguments,
            request_id=call.call_id,
        )
    if call.tool_def is not None:
        prepare = call.tool_def.permissions.prepare_permission_matcher
        if prepare is not None:
            prepared = prepare(dict(call.arguments))
            if not isinstance(prepared, Mapping):
                raise TypeError("prepared permission arguments must be a mapping")
            return dict(prepared)
    return dict(call.arguments)


def _should_sequence_proposal_after_ask(
    call: BufferedToolCall,
    remaining_calls: tuple[BufferedToolCall, ...],
) -> bool:
    if not _is_proposal_call(call):
        return False
    return any(
        candidate.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME
        for candidate in remaining_calls
    )


def _is_proposal_call(call: BufferedToolCall) -> bool:
    return bool(
        call.tool_def is not None
        and call.tool_def.display.interaction_kind == "proposal"
    )


def _claims_conflict(left: BufferedToolCall, right: BufferedToolCall) -> bool:
    if (
        _execution_mode(left) is not ExecutionMode.READ
        and left.effective_tool_name == right.effective_tool_name
        and left.arguments == right.arguments
    ):
        # A second identical write must observe the first call's certainty.
        return True
    for left_claim in left.resource_claims:
        for right_claim in right.resource_claims:
            if left_claim.resource_type != right_claim.resource_type:
                continue
            ids_overlap = (
                left_claim.resource_id == "*"
                or right_claim.resource_id == "*"
                or left_claim.resource_id == right_claim.resource_id
            )
            if ids_overlap and (
                left_claim.access == "write" or right_claim.access == "write"
            ):
                return True
    return False


def _operation_key(call: BufferedToolCall) -> str:
    # MCP wire names incorporate the canonical capability and connection.
    # Exclude provider turn/call IDs: they change when the model retries.
    return f"{call.effective_tool_name}:{stable_payload_sha256(call.arguments)}"


def _interrupt_behavior(call: BufferedToolCall) -> Literal["cancel", "block"]:
    if call.interrupt_behavior is not None:
        return call.interrupt_behavior
    if call.tool_def is not None:
        return call.tool_def.semantics.interrupt_behavior
    return "block"


def _deadline_seconds(call: BufferedToolCall) -> float | None:
    if call.deadline_seconds is not None:
        return call.deadline_seconds
    if call.tool_def is not None:
        return call.tool_def.semantics.deadline_seconds
    return None


def _execution_mode(call: BufferedToolCall) -> ExecutionMode:
    return (
        call.tool_def.execution_mode
        if call.tool_def is not None
        else ExecutionMode.READ
    )


__all__ = [
    "BufferedToolCall",
    "ScheduledTurnResult",
    "SchedulerEvent",
    "SchedulerEventSink",
    "SchedulerExecutionGroup",
    "SchedulerPermissionRequest",
    "SchedulerPermissionResolved",
    "SchedulerToolResult",
    "SchedulerToolStart",
    "ToolSchedulerV2",
]
