from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from vestry.attribution.anchors import BLOCK_ANCHOR_SEPARATOR
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    merge_user_answers_into_arguments,
)
from vestry.orchestrator.tool_contract import ResourceClaim, ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_display import is_user_hidden_tool_call
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    resolve_effective_tool_call,
)
from vestry.orchestrator.tool_outcome import ToolOutcomeAdapter
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
    PermissionDecision,
    ToolPermissionContext,
    ToolPermissionResolution,
    ToolPolicyEngine,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    assemble_tool_pool,
)
from vestry.orchestrator.tool_result_store import FileToolResultStore
from vestry.orchestrator.tool_runtime_state import (
    DiscoveredCapability,
    ToolRuntimeState,
)
from vestry.orchestrator.tool_scheduler import (
    BufferedToolCall,
    ScheduledTurnResult,
    SchedulerEvent,
    SchedulerPermissionRequest,
    SchedulerPermissionResolved,
    SchedulerToolResult,
    SchedulerToolStart,
    ToolSchedulerV2,
)
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime.ordered_rollout import OrderedRollout
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry
from vestry.runtime.transcript_items import (
    ModelFunctionCallItem,
    ModelFunctionCallOutputItem,
    ModelResponseItem,
    ModelRolloutItem,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
    validate_response_item,
)

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]
logger = get_logger(__name__)


def _resource_claims_conflict(
    left: tuple[ResourceClaim, ...],
    right: tuple[ResourceClaim, ...],
) -> bool:
    return any(
        left_claim.resource_type == right_claim.resource_type
        and (
            left_claim.resource_id == "*"
            or right_claim.resource_id == "*"
            or left_claim.resource_id == right_claim.resource_id
        )
        and (left_claim.access == "write" or right_claim.access == "write")
        for left_claim in left
        for right_claim in right
    )


class _ResourceClaimLease:
    def __init__(
        self, coordinator: _ResourceClaimCoordinator, claims: tuple[ResourceClaim, ...]
    ) -> None:
        self._coordinator = coordinator
        self._claims = claims

    async def __aenter__(self) -> None:
        await self._coordinator.acquire(self._claims)

    async def __aexit__(self, *_args: object) -> None:
        await self._coordinator.release(self._claims)


class _ResourceClaimCoordinator:
    def __init__(self) -> None:
        self._condition = asyncio.Condition()
        self._active: list[tuple[ResourceClaim, ...]] = []

    def lease(self, claims: tuple[ResourceClaim, ...]) -> _ResourceClaimLease:
        return _ResourceClaimLease(self, claims)

    async def acquire(self, claims: tuple[ResourceClaim, ...]) -> None:
        async with self._condition:
            await self._condition.wait_for(
                lambda: not any(
                    _resource_claims_conflict(claims, active) for active in self._active
                )
            )
            self._active.append(claims)

    async def release(self, claims: tuple[ResourceClaim, ...]) -> None:
        async with self._condition:
            self._active.remove(claims)
            self._condition.notify_all()


_ONBOARDING_TRANSITION_RESULT_KIND_BY_TOOL = {
    "onboarding_stage_review": "onboarding_stage_review",
    "onboarding_complete": "onboarding_completion",
}

# A single onboarding answer can legitimately finish one stage and populate the
# next. Six calls was too small for that path and exposed an internal safety cap to
# users; 24 still bounds runaway tool loops while covering the full six-stage flow.
_ONBOARDING_MAX_TOOL_CALLS_PER_HUMAN_ANSWER = 24

_ONBOARDING_FOLLOWUP_TOOL_NAMES_BY_STEP = {
    "baseline": frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            "onboarding_state_read",
            "onboarding_baseline_draft_update",
            "onboarding_stage_review",
        }
    ),
    "profile": frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            "onboarding_state_read",
            "onboarding_profile_draft_update",
            "onboarding_stage_review",
        }
    ),
    "accounts": frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            "onboarding_state_read",
            "onboarding_accounts_draft_update",
            "onboarding_stage_review",
        }
    ),
    "categories": frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            "onboarding_state_read",
            "onboarding_categories_draft_update",
            "onboarding_stage_review",
        }
    ),
    "budget": frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            "onboarding_state_read",
            "onboarding_budget_draft_update",
            "onboarding_stage_review",
        }
    ),
    "review": frozenset(
        {
            ASK_USER_QUESTION_TOOL_NAME,
            "onboarding_state_read",
            "onboarding_complete",
        }
    ),
}


def _successful_text_only_transition_kind(
    event: SchedulerToolResult,
) -> Literal["onboarding", "proposal"] | None:
    expected_kind = _ONBOARDING_TRANSITION_RESULT_KIND_BY_TOOL.get(event.tool_name)
    if not isinstance(event.output, dict):
        return None
    if event.output.get("error") is True:
        return None
    if (
        event.tool_name == "onboarding_stage_review"
        and event.output.get("kind") == expected_kind
        and isinstance(event.output.get("state"), Mapping)
    ):
        # A real stage transition returns the fresh server-owned state. Keep the
        # provider loop live so it can consume facts the user already supplied for
        # the newly entered stage instead of forcing a synthetic "continue" turn.
        return None
    if expected_kind is not None and event.output.get("kind") == expected_kind:
        return "onboarding"
    if (
        event.tool_def is not None
        and event.tool_def.display.interaction_kind == "proposal"
    ):
        return "proposal"
    if isinstance(event.output.get("proposal_group"), dict):
        return "proposal"
    return None


def _onboarding_followup_tool_names(
    event: SchedulerToolResult,
) -> frozenset[str] | None:
    if event.tool_name != "onboarding_stage_review":
        return None
    if not isinstance(event.output, Mapping):
        return None
    if event.output.get("kind") != "onboarding_stage_review":
        return None
    state = event.output.get("state")
    if not isinstance(state, Mapping):
        return None
    current_step = state.get("current_step")
    if not isinstance(current_step, str):
        return None
    return _ONBOARDING_FOLLOWUP_TOOL_NAMES_BY_STEP.get(current_step)


def _glm_thinking_disabled_extra_body(
    extra_body: dict[str, Any] | None,
) -> dict[str, Any]:
    """Disable GLM reasoning for turns that need no deliberation.

    Used for the schema-free proposal acknowledgement and for opening turns the
    policy classified as direct conversational replies (greetings, thanks).
    Tools stay in the request, so a misclassified turn continues agentically.
    """

    next_extra_body = dict(extra_body or {})
    raw_options = next_extra_body.get("provider_options")
    options = dict(raw_options) if isinstance(raw_options, Mapping) else {}
    options["thinking"] = False
    options.pop("reasoning_effort", None)
    options.pop("clear_thinking", None)
    next_extra_body["provider_options"] = options
    return next_extra_body


def _glm_effort_extra_body(
    extra_body: dict[str, Any] | None,
    *,
    effort: Literal["medium", "high"],
) -> dict[str, Any]:
    next_extra_body = dict(extra_body or {})
    raw_options = next_extra_body.get("provider_options")
    options = dict(raw_options) if isinstance(raw_options, Mapping) else {}
    options["thinking"] = True
    options["reasoning_effort"] = effort
    next_extra_body["provider_options"] = options
    return next_extra_body


def _onboarding_tool_limit_output(call: BufferedToolCall) -> dict[str, Any]:
    return ToolOutcomeAdapter.function_call_output(
        call_id=call.call_id,
        output={
            "kind": "onboarding_tool_limit_reached",
            "status": "not_executed",
            "summary": "No further onboarding actions were executed in this turn.",
            "instruction": (
                "Give the user a concise progress update and ask them to continue "
                "in a new message. Do not mention internal tool-call limits, "
                "operation limits, or restrictions. Do not call any more tools "
                "in this turn."
            ),
        },
    )


@dataclass(frozen=True, slots=True)
class RuntimeReasoningDelta:
    text: str


@dataclass(frozen=True, slots=True)
class RuntimeReasoning:
    reasoning_tokens: int


@dataclass(frozen=True, slots=True)
class RuntimeToolExecutionGroup:
    id: str
    mode: Literal["parallel", "sequential"]
    index: int
    size: int


@dataclass(frozen=True, slots=True)
class RuntimeWorkUpdate:
    """Deterministic runtime status; deliberately not assistant commentary."""

    item_id: str
    provider_turn: int
    state: Literal["working"]
    label_key: Literal["working"]
    related_call_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RuntimeToolStart:
    call_id: str
    tool_name: str
    is_native: bool
    arguments: dict[str, Any] = field(default_factory=dict)
    execution_group: RuntimeToolExecutionGroup | None = None
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class RuntimeToolPermissionRequest:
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
class RuntimeToolPermissionResolved:
    call_id: str
    tool_name: str
    decision: str
    reason: str | None = None
    matched_rule: str | None = None
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)


@dataclass(frozen=True, slots=True)
class RuntimeToolEnd:
    call_id: str
    tool_name: str
    is_native: bool
    summary: str
    output: Any
    duration_ms: int
    evidence: list[dict[str, Any]] | None = None
    execution_group: RuntimeToolExecutionGroup | None = None
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class RuntimeTextDelta:
    text: str
    visibility: Literal["user", "transient"] = "user"


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessage:
    item_id: str
    phase: Literal["commentary"]
    text: str
    output_index: int = 0


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessageStart:
    item_id: str
    phase: Literal["commentary"]
    output_index: int


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessageDelta:
    item_id: str
    phase: Literal["commentary"]
    text: str
    output_index: int


@dataclass(frozen=True, slots=True)
class RuntimeSource:
    url: str
    title: str | None = None
    source_type: str = "web"


@dataclass(frozen=True, slots=True)
class RuntimeCompleted:
    response_id: str
    usage: dict[str, int]
    response_items: tuple[ModelRolloutItem, ...] = field(
        default_factory=tuple,
        compare=False,
        repr=False,
    )
    final_response_identity: dict[str, Any] | None = field(
        default=None,
        compare=False,
        repr=False,
    )


_LOOP_STATE_SCHEMA_VERSION = 3
_USAGE_KEYS = (
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "reasoning_tokens",
)


def _nonnegative_int(value: object, *, default: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return default
    return value


@dataclass(frozen=True, slots=True)
class ResponsesLoopState:
    """Provider-independent counters that must survive permission pauses."""

    emitted_source_urls: tuple[str, ...] = ()
    accumulated_usage: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(_USAGE_KEYS, 0)
    )
    executed_tool_call_count: int = 0
    turn_index: int = 0
    onboarding_text_only_closeout: bool = False
    proposal_text_only_closeout: bool = False
    resolved_max_tool_calls: int | None = None
    response_items: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_payload(cls, payload: object) -> ResponsesLoopState | None:
        if not isinstance(payload, Mapping):
            return None
        schema_version = payload.get("schema_version")
        if schema_version != _LOOP_STATE_SCHEMA_VERSION:
            return None
        raw_usage = payload.get("accumulated_usage")
        usage = {
            key: _nonnegative_int(
                raw_usage.get(key) if isinstance(raw_usage, Mapping) else None
            )
            for key in _USAGE_KEYS
        }
        raw_urls = payload.get("emitted_source_urls")
        urls = tuple(
            dict.fromkeys(
                url.strip()
                for url in (raw_urls if isinstance(raw_urls, (list, tuple)) else ())
                if isinstance(url, str) and url.strip()
            )
        )
        raw_response_items = payload.get("response_items")
        response_items = tuple(
            dict(item)
            for item in (
                raw_response_items
                if isinstance(raw_response_items, (list, tuple))
                else ()
            )
            if isinstance(item, Mapping)
        )
        raw_max = payload.get("resolved_max_tool_calls")
        resolved_max = (
            _nonnegative_int(raw_max)
            if isinstance(raw_max, int) and not isinstance(raw_max, bool)
            else None
        )
        return cls(
            emitted_source_urls=urls,
            accumulated_usage=usage,
            executed_tool_call_count=_nonnegative_int(
                payload.get("executed_tool_call_count")
            ),
            turn_index=_nonnegative_int(payload.get("turn_index")),
            onboarding_text_only_closeout=(
                payload.get("onboarding_text_only_closeout") is True
            ),
            proposal_text_only_closeout=(
                payload.get("proposal_text_only_closeout") is True
            ),
            resolved_max_tool_calls=resolved_max,
            response_items=response_items,
        )

    def to_payload(self) -> dict[str, Any]:
        return {
            "schema_version": _LOOP_STATE_SCHEMA_VERSION,
            "emitted_source_urls": list(self.emitted_source_urls),
            "emitted_source_count": len(self.emitted_source_urls),
            "accumulated_usage": {
                key: _nonnegative_int(self.accumulated_usage.get(key))
                for key in _USAGE_KEYS
            },
            "executed_tool_call_count": self.executed_tool_call_count,
            "turn_index": self.turn_index,
            "onboarding_text_only_closeout": self.onboarding_text_only_closeout,
            "proposal_text_only_closeout": self.proposal_text_only_closeout,
            "resolved_max_tool_calls": self.resolved_max_tool_calls,
            "response_items": [dict(item) for item in self.response_items],
        }


@dataclass(frozen=True, slots=True)
class _ScheduledTurnCompleted:
    result: ScheduledTurnResult


@dataclass(frozen=True, slots=True)
class _ScheduledTurnFailed:
    error: BaseException


def _merge_scheduled_turn_results(
    results: list[ScheduledTurnResult],
) -> ScheduledTurnResult:
    return ScheduledTurnResult(
        events=tuple(event for result in results for event in result.events),
        pending_tool_outputs=tuple(
            output for result in results for output in result.pending_tool_outputs
        ),
        pending_permission_requests=tuple(
            request
            for result in results
            for request in result.pending_permission_requests
        ),
        deferred_calls=tuple(
            call for result in results for call in result.deferred_calls
        ),
        turn_result_chars=sum(result.turn_result_chars for result in results),
    )


@dataclass(frozen=True, slots=True)
class _ScheduledTurnTransition:
    closeout_kinds: frozenset[Literal["onboarding", "proposal"]]
    proposal_only: bool
    server_owned_answer: str | None


def _scheduled_turn_transition(
    result: ScheduledTurnResult,
) -> _ScheduledTurnTransition:
    """Interpret one completed scheduler frontier exactly once.

    Online, sealed, and permission-resumed execution all produce the same
    ``ScheduledTurnResult``.  This function is the protocol boundary that maps
    that result to the next provider/runtime transition, so execution timing no
    longer changes completion semantics.
    """

    result_events = tuple(
        event for event in result.events if isinstance(event, SchedulerToolResult)
    )
    closeout_kinds = frozenset(
        kind
        for event in result_events
        if (kind := _successful_text_only_transition_kind(event)) is not None
    )
    server_owned_tokens = tuple(
        ToolOutcomeAdapter.server_owned_answer_token(
            tool_def=event.tool_def,
            output=event.output,
        )
        for event in result_events
    )
    server_owned_answer = None
    proposal_only = bool(result_events) and all(
        _successful_text_only_transition_kind(event) == "proposal"
        for event in result_events
    )
    if (
        proposal_only
        and not result.pending_permission_requests
        and not result.deferred_calls
        and all(token is not None for token in server_owned_tokens)
    ):
        # Block anchors compile only as standalone Markdown blocks, so each
        # token needs a blank line between it and the next.
        server_owned_answer = BLOCK_ANCHOR_SEPARATOR.join(
            dict.fromkeys(token for token in server_owned_tokens if token is not None)
        )
    return _ScheduledTurnTransition(
        closeout_kinds=closeout_kinds,
        proposal_only=proposal_only,
        server_owned_answer=server_owned_answer,
    )


RuntimeEvent = (
    RuntimeReasoningDelta
    | RuntimeReasoning
    | RuntimeWorkUpdate
    | RuntimeToolStart
    | RuntimeToolPermissionRequest
    | RuntimeToolPermissionResolved
    | RuntimeToolEnd
    | RuntimeAssistantMessageStart
    | RuntimeAssistantMessageDelta
    | RuntimeAssistantMessage
    | RuntimeTextDelta
    | RuntimeSource
    | RuntimeCompleted
)


def _runtime_event_from_scheduler(event: SchedulerEvent) -> RuntimeEvent:
    if isinstance(event, SchedulerPermissionResolved):
        return RuntimeToolPermissionResolved(
            call_id=event.call_id,
            tool_name=event.tool_name,
            decision=event.decision,
            reason=event.reason,
            matched_rule=event.matched_rule,
            tool_def=event.tool_def,
            item_id=event.item_id,
            output_index=event.output_index,
            provider_turn=event.provider_turn,
        )
    if isinstance(event, SchedulerPermissionRequest):
        return RuntimeToolPermissionRequest(
            call_id=event.call_id,
            tool_name=event.tool_name,
            arguments=event.arguments,
            reason=event.reason,
            matched_rule=event.matched_rule,
            tool_def=event.tool_def,
            item_id=event.item_id,
            output_index=event.output_index,
            provider_turn=event.provider_turn,
        )
    if isinstance(event, SchedulerToolStart):
        return RuntimeToolStart(
            call_id=event.call_id,
            tool_name=event.tool_name,
            is_native=False,
            arguments=dict(event.arguments),
            item_id=event.item_id,
            output_index=event.output_index,
            provider_turn=event.provider_turn,
            tool_def=event.tool_def,
            execution_group=(
                RuntimeToolExecutionGroup(
                    id=event.execution_group.id,
                    mode=event.execution_group.mode,
                    index=event.execution_group.index,
                    size=event.execution_group.size,
                )
                if event.execution_group is not None
                else None
            ),
        )
    return RuntimeToolEnd(
        call_id=event.call_id,
        tool_name=event.tool_name,
        is_native=False,
        summary=event.summary,
        output=event.output,
        duration_ms=event.duration_ms,
        evidence=event.evidence,
        item_id=event.item_id,
        output_index=event.output_index,
        provider_turn=event.provider_turn,
        tool_def=event.tool_def,
        execution_group=(
            RuntimeToolExecutionGroup(
                id=event.execution_group.id,
                mode=event.execution_group.mode,
                index=event.execution_group.index,
                size=event.execution_group.size,
            )
            if event.execution_group is not None
            else None
        ),
    )


def _parse_tool_arguments(arguments: str) -> dict[str, Any]:
    if not arguments.strip():
        return {}

    parsed = json.loads(arguments)
    if not isinstance(parsed, dict):
        raise ValueError("Function tool arguments must decode to a JSON object")
    return parsed


def _add_token_usage(
    totals: dict[str, int],
    usage: dict[str, int] | None,
) -> None:
    if not usage:
        return
    for key in ("input_tokens", "output_tokens", "reasoning_tokens"):
        totals[key] = totals.get(key, 0) + int(usage.get(key, 0) or 0)


def _find_buffered_call(
    calls: list[BufferedToolCall],
    *,
    call_id: str,
) -> BufferedToolCall:
    for call in calls:
        if call.call_id == call_id:
            return call
    raise KeyError(f"Buffered tool call {call_id!r} was not found")


def _ordered_tool_outputs(
    outputs: list[dict[str, Any]],
    *,
    calls: list[BufferedToolCall],
) -> list[dict[str, Any]]:
    """Deduplicate outputs and project them in provider call order."""

    call_order = {call.call_id: call.index for call in calls}
    latest_by_call_id: dict[str, dict[str, Any]] = {}
    unknown_order: dict[str, int] = {}
    for output in outputs:
        call_id = str(output.get("call_id", ""))
        if not call_id:
            continue
        if call_id not in latest_by_call_id:
            unknown_order[call_id] = len(unknown_order)
        latest_by_call_id[call_id] = dict(output)
    return [
        latest_by_call_id[call_id]
        for call_id in sorted(
            latest_by_call_id,
            key=lambda candidate: (
                call_order.get(candidate, len(call_order)),
                unknown_order[candidate],
            ),
        )
    ]


def _tool_output_response_items(
    outputs: list[dict[str, Any]],
    *,
    calls: list[BufferedToolCall],
    run_id: str,
    response_id: str,
) -> list[ModelFunctionCallOutputItem]:
    """Pair model-visible outputs with their canonical provider call identity."""

    call_by_id = {call.call_id: call for call in calls}
    items: list[ModelFunctionCallOutputItem] = []
    for output in _ordered_tool_outputs(outputs, calls=calls):
        call_id = str(output.get("call_id", ""))
        call = call_by_id.get(call_id)
        model_output = output.get("output")
        if call is None or not isinstance(model_output, str) or not model_output:
            continue
        items.append(
            response_item_from_function_call_output(
                call_id=call_id,
                output=model_output,
                run_id=run_id,
                response_id=response_id,
                item_id=f"{call.item_id or call_id}:output",
                output_index=call.output_index,
                provider_turn=call.provider_turn,
            )
        )
    return items


def _call_with_resolution(
    call: BufferedToolCall,
    *,
    resolution: ToolPermissionResolution,
    request_arguments: dict[str, Any] | None = None,
) -> BufferedToolCall:
    base_arguments = (
        dict(request_arguments)
        if request_arguments is not None
        else dict(call.arguments)
    )
    if call.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME:
        arguments = merge_user_answers_into_arguments(
            base_arguments,
            resolution.answers or {},
        )
    elif resolution.answers:
        raise ValueError("answers may only be set when resolving ask_user_question")
    else:
        arguments = dict(call.arguments)
    return replace(call, arguments=arguments, permission=None)


class ResponsesAgentLoop:
    def __init__(
        self,
        *,
        client: Any,
        custom_tool_handlers: dict[str, ToolHandler] | None = None,
        tool_registry: ResponseToolRegistry | None = None,
        tool_policy_engine: ToolPolicyEngine | None = None,
        tool_permission_store: InMemoryToolPermissionStore | None = None,
        tool_result_store: FileToolResultStore | None = None,
        tool_runtime_state: ToolRuntimeState | None = None,
        aggregate_result_budget_chars: int | None = 60_000,
        scheduler_max_concurrency: int = 4,
        attribution_snapshot_provider: Callable[[], AttributionRunSnapshot]
        | None = None,
    ) -> None:
        self._client = client
        self._tool_registry = tool_registry
        self._custom_tool_handlers = custom_tool_handlers or (
            tool_registry.custom_tool_handlers if tool_registry is not None else {}
        )
        registered_defs = list(
            tool_registry.tool_defs if tool_registry is not None else ()
        )
        registered_names = {tool_def.name for tool_def in registered_defs}
        for name, handler in self._custom_tool_handlers.items():
            if name in registered_names:
                continue
            registered_defs.append(
                ToolDef(
                    name=name,
                    input_schema={"type": "object", "additionalProperties": True},
                    handler=handler,
                    description_builder=f"Runtime capability {name}.",
                    display=ToolDisplaySpec(capability_kind="command"),
                )
            )
        self._tool_defs_by_name: dict[str, Any] = {}
        for tool_def in registered_defs:
            self._tool_defs_by_name[tool_def.name] = tool_def
            for alias in tool_def.semantics.aliases:
                self._tool_defs_by_name[alias] = tool_def
        self._capability_registry = ToolRegistry(tool_defs=tuple(registered_defs))
        self._tool_policy_engine = (
            tool_policy_engine or build_default_tool_policy_engine()
        )
        self._request_ctx = (
            tool_registry.request_ctx or ToolPoolRequest()
            if tool_registry is not None
            else ToolPoolRequest()
        )
        self._tool_permission_store = tool_permission_store
        self._tool_result_store = tool_result_store
        self._tool_runtime_state = tool_runtime_state or ToolRuntimeState()
        self._aggregate_result_budget_chars = aggregate_result_budget_chars
        self._scheduler_max_concurrency = max(1, scheduler_max_concurrency)
        self._attribution_snapshot_provider = attribution_snapshot_provider
        self._tool_scheduler = ToolSchedulerV2(
            tool_runtime_state=self._tool_runtime_state,
            tool_result_store=self._tool_result_store,
            aggregate_result_budget_chars=self._aggregate_result_budget_chars,
            max_concurrency=self._scheduler_max_concurrency,
            record_discovery_grants=self._record_discovery_grants,
        )

    def _resolved_request_ctx(self) -> ToolPoolRequest:
        return ToolPoolRequest(
            provider=self._request_ctx.provider,
            model=self._request_ctx.model,
            route=self._request_ctx.route,
            mode=self._request_ctx.mode,
            enabled_tool_names=self._request_ctx.enabled_tool_names,
            disabled_tool_names=self._request_ctx.disabled_tool_names,
            allow_native_tools=self._request_ctx.allow_native_tools,
            automation_id=self._request_ctx.automation_id,
            automation_user_id=self._request_ctx.automation_user_id,
            automation_grants=self._request_ctx.automation_grants,
        )

    def _resolved_tools(
        self,
        fallback_tools: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]] | None:
        if self._tool_registry is None or not self._tool_registry.tool_defs:
            resolved_tools = (
                list(fallback_tools) if fallback_tools is not None else None
            )
        else:
            tool_pool = assemble_tool_pool(
                ToolRegistry(tool_defs=self._tool_registry.tool_defs),
                self._resolved_request_ctx(),
            )
            resolved_tools = list(tool_pool.rendered_tools)
        return resolved_tools

    def _record_discovery_grants(self, output: Any, provider_turn: int) -> None:
        if not isinstance(output, dict):
            return
        raw_grants = output.get("discovery_grants")
        if not isinstance(raw_grants, list):
            return
        for raw_grant in raw_grants:
            if not isinstance(raw_grant, dict):
                continue
            try:
                grant = DiscoveredCapability(
                    tool_ref=str(raw_grant["tool_ref"]),
                    schema_digest=str(raw_grant["schema_digest"]),
                    catalog_revision=str(raw_grant["catalog_revision"]),
                    discovered_at_turn=provider_turn,
                    source=str(raw_grant["source"]),
                )
            except (KeyError, TypeError, ValueError):
                continue
            self._tool_runtime_state.grant_capability(grant)

    def _refresh_onboarding_tool_scope(self, event: SchedulerToolResult) -> None:
        enabled_tool_names = _onboarding_followup_tool_names(event)
        if enabled_tool_names is None:
            return
        self._request_ctx = replace(
            self._request_ctx,
            enabled_tool_names=enabled_tool_names,
        )

    def _resolve_handler(
        self,
        *,
        tool_name: str,
        metadata: dict[str, str] | None,
    ) -> ToolHandler:
        if tool_name == "tool_result_fetch":

            async def _fetch_handler(
                arguments: dict[str, Any],
                *,
                call_id: str,
            ) -> dict[str, Any]:
                del call_id
                return await self._execute_tool_result_fetch(
                    arguments,
                    metadata=metadata,
                )

            return _fetch_handler

        handler = self._custom_tool_handlers.get(tool_name)
        if handler is None:
            raise KeyError(f"No handler registered for tool {tool_name!r}")
        return handler

    def _buffer_tool_call(
        self,
        item: ResponseToolCall,
        *,
        metadata: dict[str, str] | None,
        index: int,
        provider_turn: int,
    ) -> BufferedToolCall:
        wire_arguments = _parse_tool_arguments(item.arguments)
        try:
            effective_call = resolve_effective_tool_call(
                call_id=item.call_id,
                wire_tool_name=item.tool_name,
                wire_arguments=wire_arguments,
                registry=self._capability_registry,
                runtime_state=self._tool_runtime_state,
                provider=self._request_ctx.provider,
            )
        except ToolInvocationResolutionError as exc:
            raw_ref = wire_arguments.get("tool_ref")
            target = (
                self._capability_registry.resolve_ref(raw_ref)
                if isinstance(raw_ref, str)
                else None
            )
            target_name = target.name if target is not None else item.tool_name
            target_ref = (
                target.tool_ref if target is not None else f"{target_name}@unresolved"
            )
            target_arguments = wire_arguments.get("arguments")
            normalized_arguments = (
                dict(target_arguments)
                if isinstance(target_arguments, dict)
                else dict(wire_arguments)
            )

            async def _resolution_error_handler(
                _arguments: dict[str, Any],
                error: ToolInvocationResolutionError = exc,
            ) -> dict[str, Any]:
                return error.to_output()

            item_scope = (
                metadata.get("run_id")
                if metadata is not None and metadata.get("run_id")
                else "runtime"
            )
            return BufferedToolCall(
                index=index,
                call_id=item.call_id,
                wire_tool_name=item.tool_name,
                effective_tool_name=target_name,
                tool_ref=target_ref,
                arguments=normalized_arguments,
                tool_def=target,
                handler=_resolution_error_handler,
                permission=None,
                item_id=item.item_id
                or f"{item_scope}:function-call:{provider_turn}:{index}",
                output_index=item.output_index
                if item.output_index is not None
                else index,
                provider_turn=provider_turn,
                raw_arguments=item.arguments,
            )
        tool_def = effective_call.tool_def
        arguments = dict(effective_call.arguments)
        handler = self._resolve_handler(
            tool_name=effective_call.effective_tool_name,
            metadata=metadata,
        )
        resolved_request_ctx = self._resolved_request_ctx()

        permission: PermissionDecision | None = None
        interrupt_behavior = "block"
        deadline_seconds: float | None = None

        if tool_def is not None:
            validator = tool_def.permissions.validate_input
            if validator is not None:
                arguments = validator(arguments)
            permission = self._tool_policy_engine.evaluate(
                ToolPermissionContext(
                    call_id=item.call_id,
                    tool_name=effective_call.effective_tool_name,
                    arguments=arguments,
                    tool_def=tool_def,
                    request_ctx=resolved_request_ctx,
                )
            )
            interrupt_behavior = tool_def.semantics.interrupt_behavior
            deadline_seconds = tool_def.semantics.deadline_seconds

        resource_claims = tool_def.resolve_resource_claims(arguments)
        logger.info(
            "tool_invocation_resolved",
            call_id=item.call_id,
            wire_tool_name=effective_call.wire_tool_name,
            effective_tool_name=effective_call.effective_tool_name,
            tool_ref=effective_call.tool_ref,
            provider=self._request_ctx.provider or "unknown",
            provider_turn=provider_turn,
            discovery_source=(
                effective_call.discovery_provenance.get("source")
                if effective_call.discovery_provenance is not None
                else "direct"
            ),
            resource_claim_count=len(resource_claims),
        )

        item_scope = (
            metadata.get("run_id")
            if metadata is not None and metadata.get("run_id")
            else "runtime"
        )
        item_id = item.item_id or (
            f"{item_scope}:function-call:{provider_turn}:{index}"
        )
        output_index = item.output_index if item.output_index is not None else index
        return BufferedToolCall(
            index=index,
            call_id=item.call_id,
            wire_tool_name=effective_call.wire_tool_name,
            effective_tool_name=effective_call.effective_tool_name,
            tool_ref=effective_call.tool_ref,
            arguments=arguments,
            tool_def=tool_def,
            handler=handler,
            permission=permission,
            resource_claims=resource_claims,
            interrupt_behavior=interrupt_behavior,
            deadline_seconds=deadline_seconds,
            item_id=item_id,
            output_index=output_index,
            provider_turn=provider_turn,
            raw_arguments=item.arguments,
        )

    async def _execute_tool_result_fetch(
        self,
        arguments: dict[str, Any],
        *,
        metadata: dict[str, str] | None,
    ) -> dict[str, Any]:
        reference_id = arguments.get("reference_id")
        if not isinstance(reference_id, str) or not reference_id.strip():
            return {
                "error": True,
                "summary": "Tool result fetch failed: missing reference_id.",
            }
        view = arguments.get("view", "preview")
        if view not in {"preview", "full", "path"}:
            return {
                "error": True,
                "summary": "Tool result fetch failed: unsupported view.",
                "reference_id": reference_id,
            }
        select_path = arguments.get("select_path")
        if select_path is not None and not isinstance(select_path, str):
            return {
                "error": True,
                "summary": "Tool result fetch failed: select_path must be a string.",
                "reference_id": reference_id,
            }
        session_id = metadata.get("session_id") if metadata is not None else None
        if (
            self._tool_result_store is None
            or not isinstance(session_id, str)
            or not session_id
        ):
            return {
                "error": True,
                "summary": "Tool result fetch is not available in this runtime.",
                "reference_id": reference_id,
            }
        try:
            return self._tool_result_store.fetch(
                session_id=session_id,
                reference_id=reference_id,
                view=view,
                select_path=select_path,
            )
        except Exception as exc:
            return {
                "error": True,
                "summary": (
                    f"Tool result fetch failed: {exc.__class__.__name__}: {exc}"
                ),
                "reference_id": reference_id,
            }

    async def _stream_scheduled_turn(
        self,
        calls: tuple[BufferedToolCall, ...],
        *,
        session_id: str | None,
    ) -> AsyncGenerator[SchedulerEvent | _ScheduledTurnCompleted, None]:
        """Yield scheduler lifecycle events while handlers are still running."""

        queue: asyncio.Queue[
            SchedulerEvent | _ScheduledTurnCompleted | _ScheduledTurnFailed
        ] = asyncio.Queue()

        async def _execute() -> None:
            def _publish_live_event(event: SchedulerEvent) -> None:
                # The permission request cannot be user-actionable until its
                # resumable state has been persisted below. Publishing it from
                # the live sink would allow a fast approval to race store.put.
                if isinstance(event, SchedulerPermissionRequest):
                    return
                queue.put_nowait(event)

            try:
                result = await self._tool_scheduler.execute_turn(
                    calls,
                    session_id=session_id,
                    event_sink=_publish_live_event,
                )
            except BaseException as exc:
                queue.put_nowait(_ScheduledTurnFailed(error=exc))
                return
            queue.put_nowait(_ScheduledTurnCompleted(result=result))

        task = asyncio.create_task(_execute())
        try:
            while True:
                event = await queue.get()
                if isinstance(event, _ScheduledTurnFailed):
                    raise event.error
                yield event
                if isinstance(event, _ScheduledTurnCompleted):
                    return
        finally:
            if not task.done():
                task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    async def run(
        self,
        *,
        model: str,
        input: Any,
        tools: list[dict[str, Any]] | None = None,
        include: list[str] | None = None,
        reasoning: dict[str, Any] | None = None,
        instructions: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int | None = None,
        tool_choice: Any | None = None,
        parallel_tool_calls: bool | None = None,
        max_tool_calls: int | None = None,
        metadata: dict[str, str] | None = None,
        runtime_metadata: Mapping[str, Any] | None = None,
        previous_response_id: str | None = None,
        continuation_state: dict[str, Any] | None = None,
        resume_state: Mapping[str, Any] | None = None,
        extra_body: dict[str, Any] | None = None,
        initial_turn_effort: Literal["medium", "high"] = "medium",
    ) -> AsyncGenerator[RuntimeEvent, None]:
        current_input = input
        rollout_scope = (
            metadata.get("run_id")
            if metadata is not None and metadata.get("run_id")
            else "runtime"
        )
        ordered_rollout = OrderedRollout(run_id=rollout_scope)
        current_previous_response_id = previous_response_id
        current_continuation_state = (
            dict(continuation_state) if continuation_state is not None else None
        )
        restored_loop_state = ResponsesLoopState.from_payload(resume_state)
        rollout_response_items = [
            validate_response_item(item)
            for item in (
                restored_loop_state.response_items
                if restored_loop_state is not None
                else ()
            )
        ]
        recorded_message_item_ids = {
            item.item_id
            for item in rollout_response_items
            if isinstance(item, ModelResponseItem) and item.item_id is not None
        }
        recorded_call_ids = {
            item.call_id
            for item in rollout_response_items
            if isinstance(item, ModelFunctionCallItem)
        }
        recorded_output_call_ids = {
            item.call_id
            for item in rollout_response_items
            if isinstance(item, ModelFunctionCallOutputItem)
        }

        def record_tool_output_items(
            outputs: list[dict[str, Any]],
            *,
            calls: list[BufferedToolCall],
            response_id: str,
        ) -> None:
            for response_item in _tool_output_response_items(
                outputs,
                calls=calls,
                run_id=rollout_scope,
                response_id=response_id,
            ):
                if response_item.call_id in recorded_output_call_ids:
                    continue
                rollout_response_items.append(response_item)
                recorded_output_call_ids.add(response_item.call_id)

        emitted_source_urls = set(
            restored_loop_state.emitted_source_urls
            if restored_loop_state is not None
            else ()
        )
        accumulated_usage = (
            dict(restored_loop_state.accumulated_usage)
            if restored_loop_state is not None
            else dict.fromkeys(_USAGE_KEYS, 0)
        )
        resolved_max_tool_calls = (
            restored_loop_state.resolved_max_tool_calls
            if restored_loop_state is not None
            else max_tool_calls
        )
        turn_runtime_metadata = dict(runtime_metadata or metadata or {})
        if (
            resolved_max_tool_calls is None
            and turn_runtime_metadata.get("current_route") == "/onboarding"
        ):
            resolved_max_tool_calls = _ONBOARDING_MAX_TOOL_CALLS_PER_HUMAN_ANSWER
        executed_tool_call_count = (
            restored_loop_state.executed_tool_call_count
            if restored_loop_state is not None
            else 0
        )
        turn_index = (
            restored_loop_state.turn_index if restored_loop_state is not None else 0
        )
        onboarding_text_only_closeout = bool(
            restored_loop_state is not None
            and restored_loop_state.onboarding_text_only_closeout
        )
        proposal_text_only_closeout = bool(
            restored_loop_state is not None
            and restored_loop_state.proposal_text_only_closeout
        )
        final_response_identity: dict[str, Any] | None = None
        force_final_synthesis = False

        while True:
            # Bootstrap sentinel: emitted before each provider call so
            # downstream consumers can detect a new turn boundary.
            # reasoning_tokens=0 signals no actual reasoning content yet;
            # the synthesis node suppresses these before writing to the stream.
            yield RuntimeReasoning(reasoning_tokens=0)

            # xAI rejects instructions + previous_response_id together;
            # on follow-up turns the instructions are already embedded in
            # the response chain via previous_response_id.
            turn_instructions = (
                instructions if current_previous_response_id is None else None
            )

            text_only_closeout = (
                onboarding_text_only_closeout or proposal_text_only_closeout
            )
            resolved_tools = None if text_only_closeout else self._resolved_tools(tools)
            resolved_tool_choice = None if text_only_closeout else tool_choice
            request_max_tool_calls = (
                None if text_only_closeout else resolved_max_tool_calls
            )
            resolved_parallel_tool_calls = (
                None
                if text_only_closeout
                else (
                    parallel_tool_calls
                    if parallel_tool_calls is not None
                    else (True if resolved_tools else None)
                )
            )
            request_extra_body = extra_body
            request_provider = self._request_ctx.provider or (
                (metadata or {}).get("provider")
            )

            def _mark_scheduler_latency(
                event: SchedulerEvent,
                *,
                provider: str = request_provider or "unknown",
                provider_model: str = model,
            ) -> None:
                if not isinstance(event, SchedulerToolStart):
                    return
                latency_run_id = run_id_from_metadata(metadata)
                if latency_run_id is not None:
                    run_latency_registry.mark(
                        latency_run_id,
                        "tool_start",
                        attributes={
                            "provider": provider,
                            "model": provider_model,
                        },
                    )

            uses_tiered_glm_effort = bool(
                request_provider == "glm" and model.lower().startswith("glm-5.2")
            )
            direct_high_opening = bool(
                initial_turn_effort == "high"
                and restored_loop_state is None
                and turn_index == 0
            )
            request_is_final = bool(
                force_final_synthesis
                or not resolved_tools
                or not uses_tiered_glm_effort
                or direct_high_opening
            )
            if force_final_synthesis or not resolved_tools:
                resolved_tools = None
                resolved_tool_choice = None
                request_max_tool_calls = None
                resolved_parallel_tool_calls = None
            if proposal_text_only_closeout and request_provider == "glm":
                request_extra_body = _glm_thinking_disabled_extra_body(extra_body)
            elif uses_tiered_glm_effort and direct_high_opening:
                # The opening policy classified this as a direct conversational
                # reply (greeting/thanks/small talk). Deep thinking on such a
                # turn only adds tens of seconds of latency for no analytical
                # gain, so reasoning is disabled while tools remain available
                # in case the classification was wrong.
                request_extra_body = _glm_thinking_disabled_extra_body(extra_body)
            elif uses_tiered_glm_effort:
                request_extra_body = _glm_effort_extra_body(
                    extra_body,
                    effort="high" if request_is_final else "medium",
                )
            create_kwargs: dict[str, Any] = {
                "model": model,
                "input": current_input,
                "tools": resolved_tools,
                "include": include,
                "reasoning": reasoning,
                "instructions": turn_instructions,
                "temperature": temperature,
                "max_output_tokens": max_output_tokens,
                "tool_choice": resolved_tool_choice,
                "parallel_tool_calls": resolved_parallel_tool_calls,
                "max_tool_calls": request_max_tool_calls,
                "metadata": metadata,
                "previous_response_id": current_previous_response_id,
                "extra_body": request_extra_body,
                "stream": True,
            }
            if current_continuation_state is not None:
                create_kwargs["continuation_state"] = current_continuation_state
            tool_schema_count = len(resolved_tools or ())
            tool_schema_chars = len(
                json.dumps(
                    resolved_tools or (),
                    ensure_ascii=False,
                    separators=(",", ":"),
                    default=str,
                )
            )
            provider_started_at = time.perf_counter()
            stream = await self._client.create(
                **create_kwargs,
            )
            current_continuation_state = None

            pending_tool_outputs: list[dict[str, Any]] = []
            pending_permission_requests: list[dict[str, Any]] = []
            buffered_tool_calls: list[BufferedToolCall] = []
            turn_result: ScheduledTurnResult | None = None
            completed_turn_results: list[ScheduledTurnResult] = []
            response_text_chunks: list[str] = []
            # GLM's Chat Completions transport does not label assistant phases,
            # so its text arrives as plain ResponseTextDelta. On a non-final
            # tiered turn that text is, by construction, work commentary (the
            # final answer only ships from the forced final turn), so it can
            # stream live instead of being withheld until the next tool call.
            streams_unlabeled_commentary = bool(
                request_provider == "glm" and not request_is_final
            )
            unlabeled_commentary_segment = 0
            unlabeled_commentary_open = False

            def _unlabeled_commentary_item_id(
                segment: int = 0,
                *,
                scope: str = rollout_scope,
                provider_turn: int = turn_index,
            ) -> str:
                base = f"{scope}:assistant:commentary:{provider_turn}"
                return base if segment == 0 else f"{base}:{segment}"

            commentary_chunks_by_item: dict[str, list[str]] = {}
            commentary_output_index_by_item: dict[str, int] = {}
            commentary_started_items: set[str] = set()
            commentary_completed_items: set[str] = set()
            commentary_snapshots: dict[str, tuple[int, str]] = {}
            final_chunks_by_item: dict[str, list[str]] = {}
            final_completed_items: set[str] = set()
            final_item_id: str | None = None
            final_output_index: int | None = None
            last_completed: ResponseCompleted | None = None
            online_results: dict[str, ScheduledTurnResult] = {}
            online_call_ids: set[str] = set()
            permission_barrier_seen = False
            sealed_calls: list[BufferedToolCall] = []
            online_work_update_emitted = False
            turn_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
            online_tasks: dict[str, asyncio.Task[None]] = {}
            online_slots = asyncio.Semaphore(self._scheduler_max_concurrency)
            resource_coordinator = _ResourceClaimCoordinator()

            async def _pump_provider(
                provider_stream: Any = stream,
                event_queue: asyncio.Queue[tuple[str, Any]] = turn_queue,
            ) -> None:
                try:
                    async for provider_item in provider_stream:
                        await event_queue.put(("provider", provider_item))
                except BaseException as exc:
                    await event_queue.put(("provider_failed", exc))
                finally:
                    await event_queue.put(("provider_done", None))

            async def _pump_tool(
                call: BufferedToolCall,
                event_queue: asyncio.Queue[tuple[str, Any]] = turn_queue,
                slots: asyncio.Semaphore = online_slots,
                coordinator: _ResourceClaimCoordinator = resource_coordinator,
            ) -> None:
                try:
                    async with slots, coordinator.lease(call.resource_claims):
                        async for scheduler_item in self._stream_scheduled_turn(
                            (call,),
                            session_id=turn_runtime_metadata.get("session_id"),
                        ):
                            await event_queue.put(
                                ("scheduler", (call.call_id, scheduler_item))
                            )
                except BaseException as exc:
                    await event_queue.put(("scheduler_failed", (call.call_id, exc)))

            async def _interleaved_turn_items(
                event_queue: asyncio.Queue[tuple[str, Any]] = turn_queue,
                task_map: dict[str, asyncio.Task[None]] = online_tasks,
            ) -> AsyncGenerator[tuple[str, Any], None]:
                provider_task = asyncio.create_task(_pump_provider())
                provider_done = False
                try:
                    while not provider_done or task_map:
                        queue_kind, queue_payload = await event_queue.get()
                        if queue_kind == "provider_done":
                            provider_done = True
                            continue
                        yield queue_kind, queue_payload
                finally:
                    if not provider_task.done():
                        provider_task.cancel()
                    for task in task_map.values():
                        if not task.done():
                            task.cancel()
                    with suppress(asyncio.CancelledError):
                        await provider_task
                    for task in task_map.values():
                        with suppress(asyncio.CancelledError):
                            await task

            async for queue_kind, queue_payload in _interleaved_turn_items():
                if queue_kind == "provider_failed":
                    raise queue_payload
                if queue_kind == "scheduler_failed":
                    call_id, error = queue_payload
                    online_tasks.pop(call_id, None)
                    raise error
                if queue_kind == "scheduler":
                    call_id, scheduler_item = queue_payload
                    if isinstance(scheduler_item, _ScheduledTurnCompleted):
                        online_results[call_id] = scheduler_item.result
                        online_tasks.pop(call_id, None)
                        continue
                    _mark_scheduler_latency(scheduler_item)
                    yield _runtime_event_from_scheduler(scheduler_item)
                    continue

                item = queue_payload
                if isinstance(item, ResponseAssistantMessageStart):
                    if item.phase == "commentary":
                        commentary_chunks_by_item.setdefault(item.item_id, [])
                        commentary_output_index_by_item.setdefault(
                            item.item_id,
                            item.output_index,
                        )
                        if item.item_id not in commentary_started_items:
                            commentary_started_items.add(item.item_id)
                            yield RuntimeAssistantMessageStart(
                                item_id=item.item_id,
                                phase="commentary",
                                output_index=item.output_index,
                            )
                    else:
                        final_chunks_by_item.setdefault(item.item_id, [])
                        final_item_id = item.item_id
                        final_output_index = item.output_index
                    continue

                if isinstance(item, ResponseAssistantMessageDelta):
                    if item.phase == "commentary":
                        ordered_rollout.note_commentary(
                            provider_turn=turn_index,
                            text=item.text,
                        )
                        chunks = commentary_chunks_by_item.setdefault(item.item_id, [])
                        output_index = commentary_output_index_by_item.setdefault(
                            item.item_id,
                            item.output_index,
                        )
                        if item.item_id not in commentary_started_items:
                            commentary_started_items.add(item.item_id)
                            yield RuntimeAssistantMessageStart(
                                item_id=item.item_id,
                                phase="commentary",
                                output_index=output_index,
                            )
                        chunks.append(item.text)
                        yield RuntimeAssistantMessageDelta(
                            item_id=item.item_id,
                            phase="commentary",
                            text=item.text,
                            output_index=output_index,
                        )
                    else:
                        final_chunks_by_item.setdefault(item.item_id, []).append(
                            item.text
                        )
                        if item.text and request_is_final:
                            yield RuntimeTextDelta(text=item.text)
                        final_item_id = item.item_id
                        final_output_index = item.output_index
                    continue

                if isinstance(item, ResponseAssistantMessageDone):
                    if item.phase == "commentary":
                        ordered_rollout.note_commentary(
                            provider_turn=turn_index,
                            text=item.text,
                        )
                        chunks = commentary_chunks_by_item.setdefault(item.item_id, [])
                        output_index = commentary_output_index_by_item.setdefault(
                            item.item_id,
                            item.output_index,
                        )
                        if item.item_id not in commentary_started_items:
                            commentary_started_items.add(item.item_id)
                            yield RuntimeAssistantMessageStart(
                                item_id=item.item_id,
                                phase="commentary",
                                output_index=output_index,
                            )
                        streamed_text = "".join(chunks)
                        authoritative_text = item.text or streamed_text
                        if not streamed_text and authoritative_text:
                            chunks.append(authoritative_text)
                            yield RuntimeAssistantMessageDelta(
                                item_id=item.item_id,
                                phase="commentary",
                                text=authoritative_text,
                                output_index=output_index,
                            )
                        elif authoritative_text.startswith(streamed_text):
                            suffix = authoritative_text[len(streamed_text) :]
                            if suffix:
                                chunks.append(suffix)
                                yield RuntimeAssistantMessageDelta(
                                    item_id=item.item_id,
                                    phase="commentary",
                                    text=suffix,
                                    output_index=output_index,
                                )
                        commentary_completed_items.add(item.item_id)
                        commentary_snapshots[item.item_id] = (
                            output_index,
                            authoritative_text,
                        )
                        yield RuntimeAssistantMessage(
                            item_id=item.item_id,
                            phase="commentary",
                            text=authoritative_text,
                            output_index=output_index,
                        )
                    else:
                        chunks = final_chunks_by_item.setdefault(item.item_id, [])
                        streamed_text = "".join(chunks)
                        final_text = item.text or streamed_text
                        if request_is_final and final_text.startswith(streamed_text):
                            suffix = final_text[len(streamed_text) :]
                            if suffix:
                                yield RuntimeTextDelta(text=suffix)
                        final_completed_items.add(item.item_id)
                        if request_is_final:
                            final_item_id = item.item_id
                            final_output_index = item.output_index
                    continue

                if isinstance(item, ResponseTextDelta):
                    response_text_chunks.append(item.text)
                    if item.text and request_is_final and request_provider == "glm":
                        yield RuntimeTextDelta(text=item.text)
                    elif item.text and streams_unlabeled_commentary:
                        streamed_item_id = _unlabeled_commentary_item_id(
                            unlabeled_commentary_segment
                        )
                        if not unlabeled_commentary_open:
                            unlabeled_commentary_open = True
                            yield RuntimeAssistantMessageStart(
                                item_id=streamed_item_id,
                                phase="commentary",
                                output_index=0,
                            )
                        yield RuntimeAssistantMessageDelta(
                            item_id=streamed_item_id,
                            phase="commentary",
                            text=item.text,
                            output_index=0,
                        )
                    continue

                if isinstance(item, ResponseReasoningDelta):
                    yield RuntimeReasoningDelta(text=item.text)
                    continue

                if isinstance(item, ResponseReasoningUpdate):
                    yield RuntimeReasoning(reasoning_tokens=item.reasoning_tokens)
                    continue

                if isinstance(item, ResponseToolCall):
                    call = self._buffer_tool_call(
                        item,
                        metadata=metadata,
                        index=len(buffered_tool_calls),
                        provider_turn=turn_index,
                    )
                    latency_run_id = run_id_from_metadata(metadata)
                    if latency_run_id is not None:
                        run_latency_registry.mark(
                            latency_run_id,
                            "first_complete_tool_call",
                            attributes={
                                "provider": request_provider or "unknown",
                                "model": model,
                            },
                        )
                    buffered_tool_calls.append(call)
                    commentary_text = "".join(response_text_chunks)
                    if commentary_text.strip():
                        response_text_chunks.clear()
                        ordered_rollout.note_commentary(
                            provider_turn=turn_index,
                            text=commentary_text,
                        )
                        commentary_item_id = _unlabeled_commentary_item_id(
                            unlabeled_commentary_segment
                        )
                        if unlabeled_commentary_open:
                            unlabeled_commentary_open = False
                            unlabeled_commentary_segment += 1
                        commentary_output_index = max(
                            0,
                            (call.output_index if call.output_index is not None else 1)
                            - 1,
                        )
                        commentary_snapshots[commentary_item_id] = (
                            commentary_output_index,
                            commentary_text,
                        )
                        # GLM final turns stream this text live as answer
                        # deltas; re-emitting it as commentary would render it
                        # twice. Every other case closes the commentary item.
                        if not (request_is_final and request_provider == "glm"):
                            yield RuntimeAssistantMessage(
                                item_id=commentary_item_id,
                                phase="commentary",
                                text=commentary_text,
                                output_index=commentary_output_index,
                            )
                    if (
                        not online_work_update_emitted
                        and not commentary_snapshots
                        and not is_user_hidden_tool_call(
                            tool_name=call.effective_tool_name,
                            arguments=call.arguments,
                        )
                    ):
                        work_update = ordered_rollout.begin_visible_tool_batch(
                            provider_turn=turn_index,
                            call_ids=(call.call_id,),
                        )
                        if work_update is not None:
                            online_work_update_emitted = True
                            yield RuntimeWorkUpdate(
                                item_id=work_update.item_id,
                                provider_turn=work_update.provider_turn,
                                state=work_update.state,
                                label_key=work_update.label_key,
                                related_call_ids=work_update.related_call_ids,
                            )
                    requires_sealed_batch = bool(
                        (
                            call.permission is not None
                            and call.permission.decision == "ask"
                        )
                        or (
                            call.tool_def is not None
                            and call.tool_def.display.interaction_kind == "proposal"
                        )
                    )
                    if permission_barrier_seen or requires_sealed_batch:
                        permission_barrier_seen = True
                        sealed_calls.append(call)
                        continue
                    if (
                        resolved_max_tool_calls is not None
                        and executed_tool_call_count + 1 > resolved_max_tool_calls
                    ):
                        if not (
                            metadata is not None
                            and metadata.get("current_route") == "/onboarding"
                        ):
                            raise RuntimeError("Tool call limit exceeded")
                    else:
                        executed_tool_call_count += 1
                        online_call_ids.add(call.call_id)
                        online_tasks[call.call_id] = asyncio.create_task(
                            _pump_tool(call)
                        )
                    continue

                if isinstance(item, ResponseCompleted):
                    last_completed = item
                    _add_token_usage(accumulated_usage, item.usage)
            provider_elapsed_ms = int(
                (time.perf_counter() - provider_started_at) * 1000
            )

            if last_completed is None:
                raise RuntimeError(
                    "Responses stream completed without terminal "
                    "ResponseCompleted event"
                )

            for item_id, chunks in commentary_chunks_by_item.items():
                if item_id in commentary_completed_items:
                    continue
                text = "".join(chunks)
                commentary_snapshots[item_id] = (
                    commentary_output_index_by_item.get(item_id, 0),
                    text,
                )
                yield RuntimeAssistantMessage(
                    item_id=item_id,
                    phase="commentary",
                    text=text,
                    output_index=commentary_output_index_by_item.get(item_id, 0),
                )
            for item_id, chunks in final_chunks_by_item.items():
                if item_id in final_completed_items:
                    continue
                _ = chunks

            if buffered_tool_calls:
                commentary_text = "".join(response_text_chunks)
                if commentary_text.strip():
                    ordered_rollout.note_commentary(
                        provider_turn=turn_index,
                        text=commentary_text,
                    )
                    run_item_scope = (
                        metadata.get("run_id")
                        if metadata is not None and metadata.get("run_id")
                        else last_completed.response_id
                    )
                    if unlabeled_commentary_open:
                        # Close the item the live GLM commentary deltas used so
                        # the UI row completes instead of dangling open.
                        commentary_item_id = _unlabeled_commentary_item_id(
                            unlabeled_commentary_segment
                        )
                        unlabeled_commentary_open = False
                        unlabeled_commentary_segment += 1
                    else:
                        commentary_item_id = (
                            f"{run_item_scope}:{last_completed.response_id}:"
                            f"assistant:commentary:{turn_index}"
                        )
                    commentary_output_index = (
                        min(
                            (
                                call.output_index
                                for call in buffered_tool_calls
                                if call.output_index is not None
                            ),
                            default=1,
                        )
                        - 1
                    )
                    commentary_output_index = max(0, commentary_output_index)
                    commentary_snapshots[commentary_item_id] = (
                        commentary_output_index,
                        commentary_text,
                    )
                    if not (request_is_final and request_provider == "glm"):
                        yield RuntimeAssistantMessage(
                            item_id=commentary_item_id,
                            phase="commentary",
                            text=commentary_text,
                            output_index=commentary_output_index,
                        )
            else:
                if request_is_final and request_provider != "glm":
                    for text in response_text_chunks:
                        yield RuntimeTextDelta(text=text)
                if request_is_final and "".join(response_text_chunks).strip():
                    final_item_id = (
                        f"{rollout_scope}:{last_completed.response_id}:"
                        f"assistant:final:{turn_index}"
                    )
                    final_output_index = 0
                elif unlabeled_commentary_open:
                    # Non-final GLM turn that produced only text (no tool
                    # calls): the model narrated work without acting. Close the
                    # streamed commentary item and keep the text in the rollout
                    # so the forced final turn still sees it.
                    commentary_text = "".join(response_text_chunks)
                    commentary_item_id = _unlabeled_commentary_item_id(
                        unlabeled_commentary_segment
                    )
                    unlabeled_commentary_open = False
                    unlabeled_commentary_segment += 1
                    if commentary_text.strip():
                        ordered_rollout.note_commentary(
                            provider_turn=turn_index,
                            text=commentary_text,
                        )
                        commentary_snapshots[commentary_item_id] = (
                            0,
                            commentary_text,
                        )
                        yield RuntimeAssistantMessage(
                            item_id=commentary_item_id,
                            phase="commentary",
                            text=commentary_text,
                            output_index=0,
                        )

            if final_item_id is not None:
                final_response_identity = {
                    "response_id": last_completed.response_id,
                    "item_id": final_item_id,
                    "output_index": final_output_index or 0,
                    "provider_turn": turn_index,
                }

            provider_output_items: list[
                tuple[int, int, ModelResponseItem | ModelFunctionCallItem]
            ] = []
            for position, (item_id, snapshot) in enumerate(
                commentary_snapshots.items()
            ):
                output_index, text = snapshot
                if not text.strip() or item_id in recorded_message_item_ids:
                    continue
                provider_output_items.append(
                    (
                        output_index,
                        position,
                        response_item_from_message(
                            role="assistant",
                            content=text,
                            run_id=rollout_scope,
                            response_id=last_completed.response_id,
                            phase="commentary",
                            item_id=item_id,
                            output_index=output_index,
                            provider_turn=turn_index,
                        ),
                    )
                )
            commentary_count = len(provider_output_items)
            for position, call in enumerate(buffered_tool_calls):
                if call.call_id in recorded_call_ids:
                    continue
                provider_output_items.append(
                    (
                        call.output_index
                        if call.output_index is not None
                        else commentary_count + position,
                        commentary_count + position,
                        response_item_from_function_call(
                            call_id=call.call_id,
                            wire_tool_name=call.wire_tool_name,
                            effective_tool_name=call.effective_tool_name,
                            tool_ref=call.tool_ref,
                            arguments=(
                                call.raw_arguments
                                if call.raw_arguments is not None
                                else json.dumps(
                                    call.arguments,
                                    ensure_ascii=False,
                                    separators=(",", ":"),
                                )
                            ),
                            run_id=rollout_scope,
                            response_id=last_completed.response_id,
                            item_id=call.item_id,
                            output_index=call.output_index,
                            provider_turn=call.provider_turn,
                        ),
                    )
                )
            for _, _, response_item in sorted(
                provider_output_items,
                key=lambda candidate: (candidate[0], candidate[1]),
            ):
                rollout_response_items.append(response_item)
                if isinstance(response_item, ModelResponseItem):
                    if response_item.item_id is not None:
                        recorded_message_item_ids.add(response_item.item_id)
                else:
                    recorded_call_ids.add(response_item.call_id)

            for source in last_completed.sources:
                if source.url in emitted_source_urls:
                    continue
                emitted_source_urls.add(source.url)
                yield RuntimeSource(
                    url=source.url,
                    title=source.title,
                    source_type=source.source_type,
                )

            logger.info(
                "responses_provider_turn_completed",
                provider=request_provider or "unknown",
                model=model,
                provider_turn=turn_index,
                response_id=last_completed.response_id,
                duration_ms=provider_elapsed_ms,
                tool_schema_count=tool_schema_count,
                tool_schema_chars=tool_schema_chars,
                requested_tool_call_count=len(buffered_tool_calls),
                commentary_present=any(
                    text.strip() for _, text in commentary_snapshots.values()
                ),
                final_text_present=bool(
                    "".join(response_text_chunks).strip()
                    or any(
                        "".join(chunks).strip()
                        for chunks in final_chunks_by_item.values()
                    )
                ),
                schema_free_closeout=text_only_closeout,
                input_tokens=_nonnegative_int(last_completed.usage.get("input_tokens")),
                cached_input_tokens=_nonnegative_int(
                    last_completed.usage.get("cached_input_tokens")
                ),
                output_tokens=_nonnegative_int(
                    last_completed.usage.get("output_tokens")
                ),
                reasoning_tokens=_nonnegative_int(
                    last_completed.usage.get("reasoning_tokens")
                ),
            )

            if buffered_tool_calls:
                visible_call_ids = tuple(
                    call.call_id
                    for call in buffered_tool_calls
                    if not is_user_hidden_tool_call(
                        tool_name=call.effective_tool_name,
                        arguments=call.arguments,
                    )
                )
                work_update = ordered_rollout.begin_visible_tool_batch(
                    provider_turn=turn_index,
                    call_ids=visible_call_ids,
                )
                if work_update is not None:
                    logger.info(
                        "responses_work_update_fallback_emitted",
                        provider=request_provider or "unknown",
                        model=model,
                        provider_turn=turn_index,
                        visible_tool_call_count=len(visible_call_ids),
                    )
                    yield RuntimeWorkUpdate(
                        item_id=work_update.item_id,
                        provider_turn=work_update.provider_turn,
                        state=work_update.state,
                        label_key=work_update.label_key,
                        related_call_ids=work_update.related_call_ids,
                    )
                ordered_online_results = [
                    online_results[call.call_id]
                    for call in buffered_tool_calls
                    if call.call_id in online_results
                ]
                if ordered_online_results:
                    completed_turn_results.extend(ordered_online_results)
                    turn_result = _merge_scheduled_turn_results(ordered_online_results)
                    pending_tool_outputs.extend(turn_result.pending_tool_outputs)
                    pending_permission_requests.extend(
                        turn_result.pending_permission_requests
                    )

                unscheduled_calls = tuple(
                    call
                    for call in buffered_tool_calls
                    if call.call_id not in online_call_ids
                )
                if unscheduled_calls:
                    if (
                        resolved_max_tool_calls is not None
                        and executed_tool_call_count + len(unscheduled_calls)
                        > resolved_max_tool_calls
                    ):
                        pending_tool_outputs.extend(
                            _onboarding_tool_limit_output(call)
                            for call in unscheduled_calls
                        )
                        onboarding_text_only_closeout = True
                    else:
                        executed_tool_call_count += len(unscheduled_calls)
                        sealed_result: ScheduledTurnResult | None = None
                        async for scheduler_event in self._stream_scheduled_turn(
                            unscheduled_calls,
                            session_id=turn_runtime_metadata.get("session_id"),
                        ):
                            if isinstance(scheduler_event, _ScheduledTurnCompleted):
                                sealed_result = scheduler_event.result
                                continue
                            _mark_scheduler_latency(scheduler_event)
                            yield _runtime_event_from_scheduler(scheduler_event)
                        if sealed_result is None:
                            raise RuntimeError(
                                "Tool scheduler stream completed without a result"
                            )
                        pending_tool_outputs.extend(sealed_result.pending_tool_outputs)
                        pending_permission_requests.extend(
                            sealed_result.pending_permission_requests
                        )
                        completed_turn_results.append(sealed_result)
                        turn_result = _merge_scheduled_turn_results(
                            [
                                *ordered_online_results,
                                sealed_result,
                            ]
                        )

            if turn_result is not None:
                transition = _scheduled_turn_transition(turn_result)
                for event in turn_result.events:
                    if isinstance(event, SchedulerToolResult):
                        self._refresh_onboarding_tool_scope(event)
                onboarding_text_only_closeout = (
                    onboarding_text_only_closeout
                    or "onboarding" in transition.closeout_kinds
                )
                proposal_text_only_closeout = (
                    proposal_text_only_closeout or transition.proposal_only
                )

            active_turn_result = turn_result
            while pending_permission_requests:
                session_id = turn_runtime_metadata.get("session_id")
                actor = turn_runtime_metadata.get("actor")
                provider = turn_runtime_metadata.get("provider")
                original_query = turn_runtime_metadata.get("original_query")
                if not (
                    self._tool_permission_store is not None
                    and isinstance(session_id, str)
                    and session_id.strip()
                    and isinstance(actor, str)
                    and actor.strip()
                    and isinstance(provider, str)
                    and provider.strip()
                ):
                    raise RuntimeError("Tool permission suspension is not configured")

                deferred_calls = (
                    active_turn_result.deferred_calls
                    if active_turn_result is not None
                    else ()
                )
                record_tool_output_items(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                    response_id=last_completed.response_id,
                )
                prepared_outputs = tuple(
                    _ordered_tool_outputs(
                        pending_tool_outputs,
                        calls=buffered_tool_calls,
                    )
                )
                pending_runtime_metadata = dict(turn_runtime_metadata)
                if self._request_ctx.automation_id is not None:
                    pending_runtime_metadata["automation_id"] = (
                        self._request_ctx.automation_id
                    )
                    pending_runtime_metadata["automation_enabled_tool_names"] = sorted(
                        self._request_ctx.enabled_tool_names
                    )
                    pending_runtime_metadata["automation_grants"] = [
                        dict(grant) for grant in self._request_ctx.automation_grants
                    ]

                loop_state = ResponsesLoopState(
                    emitted_source_urls=tuple(sorted(emitted_source_urls)),
                    accumulated_usage=dict(accumulated_usage),
                    executed_tool_call_count=executed_tool_call_count,
                    # A durable permission continuation resumes by making the
                    # *next* provider request, not by replaying this response.
                    turn_index=turn_index + 1,
                    onboarding_text_only_closeout=onboarding_text_only_closeout,
                    proposal_text_only_closeout=proposal_text_only_closeout,
                    resolved_max_tool_calls=resolved_max_tool_calls,
                    response_items=tuple(
                        item.model_dump(mode="json", exclude_none=True)
                        for item in rollout_response_items
                    ),
                ).to_payload()

                for pending_permission in pending_permission_requests:
                    snapshot_call = _find_buffered_call(
                        buffered_tool_calls,
                        call_id=str(pending_permission["call_id"]),
                    )
                    self._tool_permission_store.put(
                        PendingToolPermission(
                            session_id=session_id,
                            actor=actor,
                            call_id=str(pending_permission["call_id"]),
                            wire_tool_name=snapshot_call.wire_tool_name,
                            effective_tool_name=snapshot_call.effective_tool_name,
                            tool_ref=snapshot_call.tool_ref,
                            arguments=dict(pending_permission["arguments"]),
                            previous_response_id=last_completed.response_id,
                            provider=provider,
                            provider_model=model,
                            continuation_state=last_completed.continuation_state,
                            prepared_outputs=prepared_outputs,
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
                                for call in deferred_calls
                            ),
                            attribution_snapshot=(
                                self._attribution_snapshot_provider()
                                .model_dump(mode="json")
                                if self._attribution_snapshot_provider is not None
                                else None
                            ),
                            original_query=(
                                original_query
                                if isinstance(original_query, str)
                                else None
                            ),
                            run_id=(metadata or {}).get("run_id"),
                            runtime_metadata=pending_runtime_metadata or None,
                            loop_state=loop_state,
                            item_id=snapshot_call.item_id,
                            output_index=snapshot_call.output_index,
                            provider_turn=snapshot_call.provider_turn,
                            raw_arguments=snapshot_call.raw_arguments,
                        )
                    )
                for event in (
                    active_turn_result.events if active_turn_result is not None else ()
                ):
                    if isinstance(event, SchedulerPermissionRequest):
                        yield _runtime_event_from_scheduler(event)

                pending_permission = pending_permission_requests[0]
                call_id = str(pending_permission["call_id"])
                resolution = await self._tool_permission_store.wait_for_resolution(
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
                pending_call = _find_buffered_call(
                    buffered_tool_calls,
                    call_id=call_id,
                )
                resolved_reason = (
                    "User approved the action."
                    if resolution.approved
                    else "User denied the action."
                )
                yield RuntimeToolPermissionResolved(
                    call_id=pending_call.call_id,
                    tool_name=pending_call.effective_tool_name,
                    decision="allow" if resolution.approved else "deny",
                    reason=resolved_reason,
                    matched_rule="user-decision",
                    tool_def=pending_call.tool_def,
                    item_id=pending_call.item_id,
                    output_index=pending_call.output_index,
                    provider_turn=pending_call.provider_turn,
                )

                calls_to_resume: tuple[BufferedToolCall, ...]
                if resolution.approved:
                    calls_to_resume = (
                        _call_with_resolution(
                            pending_call,
                            resolution=resolution,
                            request_arguments=dict(pending_permission["arguments"]),
                        ),
                        *deferred_calls,
                    )
                else:
                    denial = PermissionDecision.deny(
                        reason=resolved_reason,
                        rule_id="user-decision",
                    )
                    pending_tool_outputs.append(
                        ToolOutcomeAdapter.function_call_output(
                            call_id=pending_call.call_id,
                            output=ToolOutcomeAdapter.permission_payload(
                                tool_name=pending_call.effective_tool_name,
                                decision=denial,
                            ),
                        )
                    )
                    calls_to_resume = deferred_calls

                active_turn_result = None
                pending_permission_requests = []
                if calls_to_resume:
                    async for scheduler_event in self._stream_scheduled_turn(
                        calls_to_resume,
                        session_id=session_id,
                    ):
                        if isinstance(scheduler_event, _ScheduledTurnCompleted):
                            active_turn_result = scheduler_event.result
                            continue
                        _mark_scheduler_latency(scheduler_event)
                        yield _runtime_event_from_scheduler(scheduler_event)
                    if active_turn_result is None:
                        raise RuntimeError(
                            "Tool scheduler stream completed without a result"
                        )
                    pending_tool_outputs.extend(active_turn_result.pending_tool_outputs)
                    pending_permission_requests.extend(
                        active_turn_result.pending_permission_requests
                    )
                    completed_turn_results.append(active_turn_result)
                    transition = _scheduled_turn_transition(active_turn_result)
                    for event in active_turn_result.events:
                        if isinstance(event, SchedulerToolResult):
                            self._refresh_onboarding_tool_scope(event)
                    onboarding_text_only_closeout = (
                        onboarding_text_only_closeout
                        or "onboarding" in transition.closeout_kinds
                    )
                    proposal_text_only_closeout = (
                        proposal_text_only_closeout or transition.proposal_only
                    )
                if (
                    resolution.approved
                    and pending_call.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME
                ):
                    executed_tool_call_count = len(deferred_calls)

            completed_transition = (
                _scheduled_turn_transition(
                    replace(
                        _merge_scheduled_turn_results(completed_turn_results),
                        # Earlier frontiers retain the permission/deferred
                        # snapshot that made them resumable.  At this point the
                        # live permission loop has resolved that frontier, so
                        # terminal semantics must use the current state rather
                        # than stale interruption metadata.
                        pending_permission_requests=tuple(pending_permission_requests),
                        deferred_calls=(),
                    )
                )
                if completed_turn_results
                else None
            )
            if (
                buffered_tool_calls
                and pending_tool_outputs
                and completed_transition is not None
                and completed_transition.server_owned_answer is not None
            ):
                record_tool_output_items(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                    response_id=last_completed.response_id,
                )
                yield RuntimeTextDelta(text=completed_transition.server_owned_answer)
                yield RuntimeCompleted(
                    response_id=last_completed.response_id,
                    usage=accumulated_usage,
                    response_items=tuple(rollout_response_items),
                    final_response_identity=None,
                )
                return

            if buffered_tool_calls and pending_tool_outputs:
                record_tool_output_items(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                    response_id=last_completed.response_id,
                )
                current_input = _ordered_tool_outputs(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                )
                current_previous_response_id = last_completed.response_id
                turn_index += 1
                continue

            if pending_tool_outputs:
                current_input = pending_tool_outputs
                current_previous_response_id = last_completed.response_id
                turn_index += 1
                continue

            if not request_is_final:
                # A tool-enabled medium turn cannot become the user-visible
                # answer retroactively. Continue the same provider transcript
                # with tools disabled and an explicit high-effort final turn.
                current_input = [
                    {
                        "role": "user",
                        "content": (
                            "Now produce the final user-facing answer from the "
                            "evidence already gathered. Do not call tools."
                        ),
                    }
                ]
                current_previous_response_id = last_completed.response_id
                force_final_synthesis = True
                turn_index += 1
                continue

            yield RuntimeCompleted(
                response_id=last_completed.response_id,
                usage=accumulated_usage,
                response_items=tuple(rollout_response_items),
                final_response_identity=final_response_identity,
            )
            return
