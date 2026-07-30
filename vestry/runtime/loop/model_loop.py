from __future__ import annotations

import asyncio
import hashlib
import json
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import httpx

from vestry.attribution.anchors import BLOCK_ANCHOR_SEPARATOR
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.references import MODEL_EVIDENCE_REFERENCE_RE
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
from vestry.orchestrator.stream_coalescing import coalesce_response_stream
from vestry.orchestrator.tool_contract import ResourceClaim, ToolDef, ToolDisplaySpec
from vestry.orchestrator.tool_display import is_user_hidden_tool_call
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    resolve_effective_tool_call,
    validated_discovery_grant,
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
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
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
from vestry.orchestrator.tools.attributed_answer import (
    SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME,
)
from vestry.runtime.durable_intent import (
    IntentFrontierCompaction,
    IntentFrontierState,
)
from vestry.runtime.loop.evidence_catalog import (
    ATTRIBUTION_CATALOG_DELTA_MAX_CHARS,
    ATTRIBUTION_CATALOG_DELTA_MAX_ITEMS,
    format_evidence_catalog,
    handle_required_evidence_ids,
)
from vestry.runtime.ordered_rollout import OrderedRollout
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry
from vestry.runtime.run_usage import run_usage_registry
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
FrontierCheckpointSink = Callable[[IntentFrontierState], Awaitable[None]]
FrontierGuard = Callable[[], Awaitable[None]]
FrontierCompactor = Callable[
    [IntentFrontierState], Awaitable[IntentFrontierCompaction | None]
]
logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ProviderRetryPolicy:
    """Retry transport failures until a provider turn is canonically sealed."""

    max_attempts: int = 3
    base_delay_seconds: float = 0.25
    max_delay_seconds: float = 4.0

    def is_retryable(self, exc: BaseException) -> bool:
        if isinstance(exc, asyncio.CancelledError):
            return False
        explicit = getattr(exc, "retryable", None)
        if explicit is False:
            return False
        status = getattr(exc, "status_code", None)
        if status is None:
            response = getattr(exc, "response", None)
            status = getattr(response, "status_code", None)
        retryable_statuses = {408, 409, 425, 429, 500, 502, 503, 504}
        text = str(exc).lower()
        retryable_transport = any(
            token in text
            for token in (
                "timeout",
                "timed out",
                "connection reset",
                "connection refused",
                "temporarily unavailable",
                "remote protocol",
                "rate limit",
                "api error 429",
                "api error 500",
                "api error 502",
                "api error 503",
                "api error 504",
            )
        )
        return bool(
            explicit is True
            or isinstance(exc, httpx.TransportError)
            or status in retryable_statuses
            or retryable_transport
        )

    def delay_seconds(self, attempt: int, exc: BaseException) -> float | None:
        error_max_attempts = getattr(exc, "max_attempts", self.max_attempts)
        effective_max_attempts = (
            min(self.max_attempts, error_max_attempts)
            if isinstance(error_max_attempts, int) and error_max_attempts > 0
            else self.max_attempts
        )
        if attempt >= effective_max_attempts or not self.is_retryable(exc):
            return None
        retry_after = getattr(exc, "retry_after_seconds", None)
        if isinstance(retry_after, int | float) and retry_after >= 0:
            return min(float(retry_after), self.max_delay_seconds)
        return min(
            self.base_delay_seconds * (2 ** max(0, attempt - 1)),
            self.max_delay_seconds,
        )


@dataclass(frozen=True, slots=True)
class LoopProgressPolicy:
    """High ceilings plus deterministic no-progress recovery for long intents."""

    max_provider_turns: int = 256
    max_repeated_frontiers: int = 3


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


def _tool_call_is_read_only(call: BufferedToolCall) -> bool:
    """Resolve online-execution safety from the canonical tool contract."""

    tool_def = call.tool_def
    if tool_def is None:
        return False
    try:
        return bool(tool_def.semantics.is_read_only(dict(call.arguments)))
    except Exception:
        # A broken safety declaration must never promote a write into the
        # speculative pre-completion execution path.
        return False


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
    window_id: str
    provider_turn: int
    chunk_seq: int
    text: str
    elapsed_ms: int


@dataclass(frozen=True, slots=True)
class RuntimeReasoningWindowStarted:
    window_id: str
    provider_turn: int
    requested_effort: str | None
    effective_effort: str | None


@dataclass(frozen=True, slots=True)
class RuntimeReasoningWindowCompleted:
    window_id: str
    provider_turn: int
    provider_response_id: str | None
    duration_ms: int
    reasoning_tokens: int
    finish_reason: str | None
    status: Literal["completed", "truncated", "error", "cancelled"]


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
class RuntimeAnswerDraftRetract:
    """Retract ambiguous GLM text that streamed live as answer draft.

    Emitted when a turn that already streamed optimistic candidate text goes
    on to call tools, proving the text was commentary. ``chars`` is the exact
    number of characters previously emitted via ``RuntimeTextDelta`` for this
    turn; the consumer must drop them from its answer draft buffer.
    """

    chars: int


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


_LOOP_STATE_SCHEMA_VERSION = 8
_TERMINAL_AUTHORING_MAX_OUTPUT_TOKENS = 8_192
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
    """Provider-independent counters that survive any durable frontier."""

    emitted_source_urls: tuple[str, ...] = ()
    accumulated_usage: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(_USAGE_KEYS, 0)
    )
    executed_tool_call_count: int = 0
    turn_index: int = 0
    onboarding_text_only_closeout: bool = False
    proposal_text_only_closeout: bool = False
    compaction_count: int = 0
    resolved_max_tool_calls: int | None = None
    response_items: tuple[dict[str, Any], ...] = ()
    last_frontier_fingerprint: str | None = None
    repeated_frontier_count: int = 0
    catalog_seen_evidence_ids: tuple[str, ...] = ()
    catalog_delivered_risk_evidence_ids: tuple[str, ...] = ()
    terminal_submission_required: bool = False

    @classmethod
    def from_payload(cls, payload: object) -> ResponsesLoopState | None:
        if not isinstance(payload, Mapping):
            return None
        schema_version = payload.get("schema_version")
        if schema_version not in {3, 4, 5, 6, 7, _LOOP_STATE_SCHEMA_VERSION}:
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
        raw_catalog_seen_evidence_ids = payload.get("catalog_seen_evidence_ids")
        catalog_seen_evidence_ids = tuple(
            dict.fromkeys(
                evidence_id.strip()
                for evidence_id in (
                    raw_catalog_seen_evidence_ids
                    if isinstance(raw_catalog_seen_evidence_ids, (list, tuple))
                    else ()
                )
                if isinstance(evidence_id, str) and evidence_id.strip()
            )
        )
        raw_catalog_delivered_risk_evidence_ids = payload.get(
            "catalog_delivered_risk_evidence_ids"
        )
        catalog_delivered_risk_evidence_ids = tuple(
            dict.fromkeys(
                evidence_id.strip()
                for evidence_id in (
                    raw_catalog_delivered_risk_evidence_ids
                    if isinstance(
                        raw_catalog_delivered_risk_evidence_ids,
                        (list, tuple),
                    )
                    else ()
                )
                if isinstance(evidence_id, str) and evidence_id.strip()
            )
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
            compaction_count=_nonnegative_int(payload.get("compaction_count")),
            resolved_max_tool_calls=resolved_max,
            response_items=response_items,
            last_frontier_fingerprint=(
                str(payload["last_frontier_fingerprint"])
                if isinstance(payload.get("last_frontier_fingerprint"), str)
                else None
            ),
            repeated_frontier_count=_nonnegative_int(
                payload.get("repeated_frontier_count")
            ),
            catalog_seen_evidence_ids=catalog_seen_evidence_ids,
            catalog_delivered_risk_evidence_ids=(
                catalog_delivered_risk_evidence_ids
            ),
            terminal_submission_required=(
                payload.get("terminal_submission_required") is True
            ),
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
            "compaction_count": self.compaction_count,
            "resolved_max_tool_calls": self.resolved_max_tool_calls,
            "response_items": [dict(item) for item in self.response_items],
            "last_frontier_fingerprint": self.last_frontier_fingerprint,
            "repeated_frontier_count": self.repeated_frontier_count,
            "catalog_seen_evidence_ids": list(self.catalog_seen_evidence_ids),
            "catalog_delivered_risk_evidence_ids": list(
                self.catalog_delivered_risk_evidence_ids
            ),
            "terminal_submission_required": self.terminal_submission_required,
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
    attributed_answer = (
        ToolOutcomeAdapter.server_owned_attributed_answer(result_events[0].output)
        if len(result_events) == 1
        and result_events[0].tool_name == SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME
        else None
    )
    if (
        attributed_answer is not None
        and not result.pending_permission_requests
        and not result.deferred_calls
    ):
        server_owned_answer = attributed_answer
    elif (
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
    RuntimeReasoningWindowStarted
    | RuntimeReasoningDelta
    | RuntimeReasoningWindowCompleted
    | RuntimeWorkUpdate
    | RuntimeToolStart
    | RuntimeToolPermissionRequest
    | RuntimeToolPermissionResolved
    | RuntimeToolEnd
    | RuntimeAssistantMessageStart
    | RuntimeAssistantMessageDelta
    | RuntimeAssistantMessage
    | RuntimeTextDelta
    | RuntimeAnswerDraftRetract
    | RuntimeSource
    | RuntimeCompleted
)


_GLM_REASONING_EFFORT_ALIASES = {
    "minimal": "none",
    "low": "high",
    "medium": "high",
    "xhigh": "max",
}
_UNLABELED_CHAT_COMPLETIONS_PROVIDERS = frozenset({"glm", "deepseek", "qwen"})
_ERROR_FINISH_REASONS = frozenset(
    {
        "content_filter",
        "insufficient_system_resource",
        "sensitive",
        "network_error",
        "model_context_window_exceeded",
    }
)


def _terminal_authoring_tool(
    tools: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    """Return the provider schema that owns attributed publication."""

    for tool in tools or ():
        if tool.get("name") == SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME:
            return tool
        function = tool.get("function")
        if (
            isinstance(function, Mapping)
            and function.get("name") == SUBMIT_ATTRIBUTED_ANSWER_TOOL_NAME
        ):
            return tool
    return None


def _normalize_commentary_text(text: str) -> str:
    """Remove provider-owned boundary whitespace while preserving paragraphs."""

    return text.strip()


def _reasoning_window_efforts(
    *,
    provider: str | None,
    reasoning: Mapping[str, Any] | None,
    extra_body: Mapping[str, Any] | None,
) -> tuple[str | None, str | None] | None:
    """Return the selected/effective effort when this turn enables thinking."""

    if provider in _UNLABELED_CHAT_COMPLETIONS_PROVIDERS:
        raw_options = (extra_body or {}).get("provider_options")
        options = raw_options if isinstance(raw_options, Mapping) else {}
        if options.get("thinking") is not True:
            return None
        raw_effort = options.get("reasoning_effort")
        requested = raw_effort.strip().lower() if isinstance(raw_effort, str) else None
        effective = _GLM_REASONING_EFFORT_ALIASES.get(requested, requested)
        # GLM-5.2 defaults to max; DeepSeek V4 and Qwen default to high.
        effective = effective or ("max" if provider == "glm" else "high")
        return None if effective == "none" else (requested, effective)

    raw_effort = (reasoning or {}).get("effort")
    if not isinstance(raw_effort, str):
        return None
    requested = raw_effort.strip().lower()
    if requested in {"none", "minimal"}:
        return None
    return requested, requested


def _reasoning_finish_status(
    finish_reason: str | None,
) -> Literal["completed", "truncated", "error", "cancelled"]:
    if finish_reason == "length":
        return "truncated"
    if finish_reason in _ERROR_FINISH_REASONS:
        return "error"
    return "completed"


class ProviderGenerationError(RuntimeError):
    """A provider returned a terminal generation failure rather than an answer."""

    def __init__(self, finish_reason: str) -> None:
        self.finish_reason = finish_reason
        self.retryable = finish_reason == "insufficient_system_resource"
        super().__init__(f"Provider generation failed: {finish_reason}")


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
    for key in _USAGE_KEYS:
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


class ModelToolLoop:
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
        provider_retry_policy: ProviderRetryPolicy | None = None,
        progress_policy: LoopProgressPolicy | None = None,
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
        self._provider_retry_policy = provider_retry_policy or ProviderRetryPolicy()
        self._progress_policy = progress_policy or LoopProgressPolicy()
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
                self._capability_registry,
                self._resolved_request_ctx(),
            )
            resolved_tools = list(tool_pool.rendered_tools)
        return resolved_tools

    def _record_discovery_grants(
        self,
        call: BufferedToolCall,
        output: Any,
    ) -> None:
        search_def = self._capability_registry.get("tool_search")
        if (
            call.wire_tool_name != "tool_search"
            or call.effective_tool_name != "tool_search"
            or search_def is None
            or call.tool_ref != search_def.tool_ref
            or not isinstance(output, dict)
            or output.get("error") is True
        ):
            return
        raw_grants = output.get("discovery_grants")
        if not isinstance(raw_grants, list):
            return
        for raw_grant in raw_grants:
            if not isinstance(raw_grant, Mapping):
                continue
            grant = validated_discovery_grant(
                raw_grant=raw_grant,
                registry=self._capability_registry,
                discovered_at_turn=call.provider_turn,
            )
            if grant is None:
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
                request_ctx=self._resolved_request_ctx(),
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
                *,
                call_id: str,
                error: ToolInvocationResolutionError = exc,
            ) -> dict[str, Any]:
                del call_id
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
                "error_code": "tool_result_reference_missing",
                "summary": "Tool result fetch failed: missing reference_id.",
            }
        reference_id = reference_id.strip()
        if (
            reference_id.startswith("e_")
            or MODEL_EVIDENCE_REFERENCE_RE.fullmatch(reference_id)
        ):
            return {
                "error": True,
                "error_code": "evidence_ref_is_not_tool_result_reference",
                "summary": (
                    "Tool result fetch rejected an evidence ref. Evidence refs bind "
                    "answer facts and cannot be fetched. Use only a tr_... id from "
                    "a prior tool_result_reference payload; for "
                    "transaction pages, call ledger_transactions_query with "
                    "pagination.next_cursor."
                ),
                "reference_id": reference_id,
            }
        if not reference_id.startswith("tr_"):
            return {
                "error": True,
                "error_code": "invalid_tool_result_reference_kind",
                "summary": (
                    "Tool result fetch requires a tr_... reference id from a prior "
                    "tool_result_reference payload."
                ),
                "reference_id": reference_id,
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
        frontier_checkpoint_sink: FrontierCheckpointSink | None = None,
        frontier_guard: FrontierGuard | None = None,
        frontier_compactor: FrontierCompactor | None = None,
        fresh_chain_fallback_models: tuple[str, ...] = (),
        extra_body: dict[str, Any] | None = None,
        opening_route: Literal["agentic", "direct"] = "agentic",
    ) -> AsyncGenerator[RuntimeEvent, None]:
        current_input = input
        active_model = model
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
        if restored_loop_state is not None:
            catalog_seen_evidence_ids = set(
                restored_loop_state.catalog_seen_evidence_ids
            )
            catalog_delivered_risk_evidence_ids = set(
                restored_loop_state.catalog_delivered_risk_evidence_ids
            )
        elif self._attribution_snapshot_provider is not None:
            initial_attribution_snapshot = self._attribution_snapshot_provider()
            catalog_seen_evidence_ids = {
                item.evidence_id
                for item in initial_attribution_snapshot.evidence
            }
            catalog_delivered_risk_evidence_ids = set(
                handle_required_evidence_ids(initial_attribution_snapshot)
            )
        else:
            catalog_seen_evidence_ids = set()
            catalog_delivered_risk_evidence_ids = set()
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
        compaction_count = (
            restored_loop_state.compaction_count
            if restored_loop_state is not None
            else 0
        )
        last_frontier_fingerprint = (
            restored_loop_state.last_frontier_fingerprint
            if restored_loop_state is not None
            else None
        )
        repeated_frontier_count = (
            restored_loop_state.repeated_frontier_count
            if restored_loop_state is not None
            else 0
        )
        terminal_submission_required = bool(
            restored_loop_state is not None
            and restored_loop_state.terminal_submission_required
        )
        final_response_identity: dict[str, Any] | None = None
        force_final_synthesis = False

        def _loop_state_payload(*, next_turn_index: int) -> dict[str, Any]:
            return ResponsesLoopState(
                emitted_source_urls=tuple(sorted(emitted_source_urls)),
                accumulated_usage=dict(accumulated_usage),
                executed_tool_call_count=executed_tool_call_count,
                turn_index=next_turn_index,
                onboarding_text_only_closeout=onboarding_text_only_closeout,
                proposal_text_only_closeout=proposal_text_only_closeout,
                compaction_count=compaction_count,
                resolved_max_tool_calls=resolved_max_tool_calls,
                response_items=tuple(
                    item.model_dump(mode="json", exclude_none=True)
                    for item in rollout_response_items
                ),
                last_frontier_fingerprint=last_frontier_fingerprint,
                repeated_frontier_count=repeated_frontier_count,
                catalog_seen_evidence_ids=tuple(sorted(catalog_seen_evidence_ids)),
                catalog_delivered_risk_evidence_ids=tuple(
                    sorted(catalog_delivered_risk_evidence_ids)
                ),
                terminal_submission_required=terminal_submission_required,
            ).to_payload()

        def _reset_recorded_item_ids() -> None:
            recorded_message_item_ids.clear()
            recorded_call_ids.clear()
            recorded_output_call_ids.clear()
            for item in rollout_response_items:
                if isinstance(item, ModelResponseItem) and item.item_id is not None:
                    recorded_message_item_ids.add(item.item_id)
                elif isinstance(item, ModelFunctionCallItem):
                    recorded_call_ids.add(item.call_id)
                elif isinstance(item, ModelFunctionCallOutputItem):
                    recorded_output_call_ids.add(item.call_id)

        def _append_attribution_catalog_delta(
            target: list[dict[str, Any]],
            *,
            retained: list[dict[str, Any]] | None = None,
        ) -> None:
            if self._attribution_snapshot_provider is None:
                return
            snapshot = self._attribution_snapshot_provider()
            current_risk_ids = handle_required_evidence_ids(snapshot)
            undelivered_risk_ids = (
                current_risk_ids - catalog_delivered_risk_evidence_ids
            )
            unseen_ids = {
                item.evidence_id
                for item in snapshot.evidence
                if item.evidence_id not in catalog_seen_evidence_ids
            }
            delta_ids = tuple(
                item.evidence_id
                for item in snapshot.evidence
                if (
                    item.evidence_id in unseen_ids
                    or item.evidence_id in undelivered_risk_ids
                )
            )
            if not delta_ids:
                return
            catalog = format_evidence_catalog(
                snapshot,
                evidence_ids=delta_ids,
                max_items=ATTRIBUTION_CATALOG_DELTA_MAX_ITEMS,
                max_chars=ATTRIBUTION_CATALOG_DELTA_MAX_CHARS,
            )
            catalog_seen_evidence_ids.update(unseen_ids)
            catalog_delivered_risk_evidence_ids.update(undelivered_risk_ids)
            if not catalog:
                return
            # Continuation adapters preserve a user context item after tool
            # outputs; some providers do not accept a mid-conversation system
            # message. Keep the item explicitly scoped to the original intent.
            context_item = {
                "role": "user",
                "content": (
                    "Runtime evidence update from completed tools; the original "
                    "user request is unchanged.\n\n"
                    f"{catalog}"
                ),
            }
            target.append(context_item)
            if retained is not None:
                retained.append(context_item)

        if restored_loop_state is not None:
            if isinstance(current_input, list):
                resumed_input = [
                    dict(item) if isinstance(item, Mapping) else item
                    for item in current_input
                ]
            elif isinstance(current_input, Mapping):
                resumed_input = [dict(current_input)]
            else:
                resumed_input = [{"role": "user", "content": str(current_input)}]
            previous_length = len(resumed_input)
            _append_attribution_catalog_delta(resumed_input)
            if len(resumed_input) != previous_length:
                current_input = resumed_input

        async def _commit_frontier(
            *,
            next_input: list[dict[str, Any]],
            completed: ResponseCompleted,
            next_turn_index: int,
            allow_compaction: bool = True,
        ) -> tuple[
            list[dict[str, Any]],
            str | None,
            dict[str, Any] | None,
        ]:
            """Persist a complete tool frontier before the next provider call."""

            nonlocal compaction_count, rollout_response_items
            previous_response_id: str | None = completed.response_id
            continuation = (
                dict(completed.continuation_state)
                if isinstance(completed.continuation_state, Mapping)
                else None
            )
            state = IntentFrontierState(
                frontier_index=next_turn_index,
                provider_model=active_model,
                previous_response_id=completed.response_id,
                continuation_state=continuation,
                next_input=[dict(item) for item in next_input],
                loop_state=_loop_state_payload(next_turn_index=next_turn_index),
                response_items=tuple(
                    item.model_dump(mode="json", exclude_none=True)
                    for item in rollout_response_items
                ),
                provider_prompt_tokens=_nonnegative_int(
                    completed.usage.get("input_tokens"),
                    default=0,
                ),
            )
            if frontier_compactor is not None and allow_compaction:
                compacted = await frontier_compactor(state)
                if compacted is not None:
                    compaction_count += 1
                    rollout_response_items = [
                        validate_response_item(item)
                        for item in compacted.response_items
                    ]
                    _reset_recorded_item_ids()
                    next_input = [dict(item) for item in compacted.next_input]
                    previous_response_id = None
                    continuation = None
                    state = IntentFrontierState(
                        frontier_index=next_turn_index,
                        provider_model=active_model,
                        previous_response_id=None,
                        continuation_state=None,
                        next_input=next_input,
                        loop_state=_loop_state_payload(next_turn_index=next_turn_index),
                        response_items=tuple(compacted.response_items),
                        provider_prompt_tokens=None,
                        compacted=True,
                        compaction_checkpoint=compacted.checkpoint,
                    )
            if frontier_checkpoint_sink is not None:
                await frontier_checkpoint_sink(state)
            return next_input, previous_response_id, continuation

        while True:
            turn_attribution_context: list[dict[str, Any]] = []
            unstructured_terminal_attempt = False
            if turn_index >= self._progress_policy.max_provider_turns + 2:
                raise RuntimeError(
                    "Provider did not produce a terminal answer after the "
                    "long-intent final-synthesis grace turns"
                )
            if turn_index >= self._progress_policy.max_provider_turns:
                force_final_synthesis = True
            # Continuation transports already retain the initial instructions;
            # do not duplicate them when extending an existing response chain.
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
            terminal_tool_schema = _terminal_authoring_tool(resolved_tools)
            request_max_output_tokens = max_output_tokens
            if terminal_submission_required:
                if terminal_tool_schema is None:
                    raise RuntimeError(
                        "Attributed terminal publication is required but its "
                        "tool schema is unavailable"
                    )
                # Some thinking-mode providers do not support forcing a named
                # tool. Preserve the selected reasoning mode and make the
                # publication boundary the sole available action instead.
                resolved_tools = [terminal_tool_schema]
                resolved_tool_choice = "required"
                request_max_tool_calls = None
                resolved_parallel_tool_calls = False
                force_final_synthesis = False
                request_max_output_tokens = min(
                    max_output_tokens
                    if max_output_tokens is not None
                    else _TERMINAL_AUTHORING_MAX_OUTPUT_TOKENS,
                    _TERMINAL_AUTHORING_MAX_OUTPUT_TOKENS,
                )
            request_provider = self._request_ctx.provider or (
                (metadata or {}).get("provider")
            )

            def _mark_scheduler_latency(
                event: SchedulerEvent,
                *,
                provider: str = request_provider or "unknown",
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
                            "model": active_model,
                        },
                    )

            uses_unlabeled_chat_completions_routing = bool(
                request_provider in _UNLABELED_CHAT_COMPLETIONS_PROVIDERS
                and (
                    request_provider in {"deepseek", "qwen"}
                    or active_model.lower().startswith("glm-5.2")
                )
            )
            direct_opening = bool(
                opening_route == "direct"
                and restored_loop_state is None
                and turn_index == 0
            )
            stream_text_as_answer_candidate = bool(
                force_final_synthesis
                or not resolved_tools
                or not uses_unlabeled_chat_completions_routing
                or direct_opening
            )
            if force_final_synthesis or not resolved_tools:
                resolved_tools = None
                resolved_tool_choice = None
                request_max_tool_calls = None
                resolved_parallel_tool_calls = None
            provider_metadata = dict(metadata or {})
            provider_metadata["_vestry_attempt_owner"] = "model_loop"
            request_extra_body = extra_body
            if force_final_synthesis and request_provider == "deepseek":
                request_extra_body = dict(extra_body or {})
                raw_provider_options = request_extra_body.get("provider_options")
                provider_options = (
                    dict(raw_provider_options)
                    if isinstance(raw_provider_options, Mapping)
                    else {}
                )
                provider_options["thinking"] = False
                provider_options.pop("reasoning_effort", None)
                request_extra_body["provider_options"] = provider_options
            create_kwargs: dict[str, Any] = {
                "model": active_model,
                "input": current_input,
                "tools": resolved_tools,
                "include": include,
                "reasoning": reasoning,
                "instructions": turn_instructions,
                "temperature": temperature,
                "max_output_tokens": request_max_output_tokens,
                "tool_choice": resolved_tool_choice,
                "parallel_tool_calls": resolved_parallel_tool_calls,
                "max_tool_calls": request_max_tool_calls,
                "metadata": provider_metadata,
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
            reasoning_efforts = _reasoning_window_efforts(
                provider=request_provider,
                reasoning=reasoning,
                extra_body=request_extra_body,
            )
            reasoning_window_id = (
                f"{rollout_scope}:reasoning:{turn_index}:{uuid.uuid4().hex}"
            )
            reasoning_window_started = reasoning_efforts is not None
            reasoning_chunk_seq = 0
            reasoning_tokens = 0
            provider_started_at = time.perf_counter()
            if reasoning_efforts is not None:
                yield RuntimeReasoningWindowStarted(
                    window_id=reasoning_window_id,
                    provider_turn=turn_index,
                    requested_effort=reasoning_efforts[0],
                    effective_effort=reasoning_efforts[1],
                )
            latency_run_id = run_id_from_metadata(metadata)
            provider_attempt_run_id = latency_run_id or run_id_from_metadata(
                runtime_metadata
            )
            if latency_run_id is not None:
                run_latency_registry.mark(
                    latency_run_id,
                    "model_request_sent",
                    attributes={
                        "provider": request_provider or "unknown",
                        "model": active_model,
                    },
                )
            pending_tool_outputs: list[dict[str, Any]] = []
            pending_permission_requests: list[dict[str, Any]] = []
            buffered_tool_calls: list[BufferedToolCall] = []
            turn_result: ScheduledTurnResult | None = None
            completed_turn_results: list[ScheduledTurnResult] = []
            response_text_chunks: list[str] = []
            # GLM's Chat Completions transport does not label assistant phases,
            # so its text arrives as plain ResponseTextDelta. Until the stream
            # shape is known that text is ambiguous: a segment followed by a
            # tool call is work commentary, while text in a turn that never
            # calls a tool is the final answer. Segments therefore stay
            # buffered and resolve either when a tool call arrives (flushed as
            # one commentary message) or when the turn completes without one
            # (promoted to the answer draft below).
            unlabeled_commentary_segment = 0
            promoted_final_answer = False
            # Stream ambiguous GLM text optimistically from its first delta.
            # A later tool call disproves the answer bet and retracts the exact
            # span via RuntimeAnswerDraftRetract before it becomes commentary.
            ambiguous_streamed_chars = 0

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
            provider_request_kwargs = dict(create_kwargs)
            provider_turn_number = turn_index

            async def _pump_provider(
                event_queue: asyncio.Queue[tuple[str, Any]] = turn_queue,
                latency_run_id_for_turn: str | None = latency_run_id,
                request_provider_for_turn: str | None = request_provider,
                provider_model_for_turn: str = active_model,
                request_kwargs: dict[str, Any] = provider_request_kwargs,
                provider_turn_for_turn: int = provider_turn_number,
                attempt_run_id_for_turn: str | None = provider_attempt_run_id,
            ) -> None:
                nonlocal active_model
                attempt = 1
                retry_of_attempt_id: int | None = None
                provider_event_observed = False
                provider_tool_observed = False
                fallback_candidates = (
                    tuple(
                        candidate
                        for candidate in fresh_chain_fallback_models
                        if candidate and candidate != provider_model_for_turn
                    )
                    if request_kwargs.get("previous_response_id") is None
                    and request_kwargs.get("continuation_state") is None
                    else ()
                )
                candidate_models = (provider_model_for_turn, *fallback_candidates)
                candidate_index = 0
                try:
                    while True:
                        attempt_id: int | None = None
                        completed_receipt: ResponseCompleted | None = None
                        try:
                            candidate_model = candidate_models[candidate_index]
                            request_kwargs["model"] = candidate_model
                            if frontier_guard is not None:
                                await frontier_guard()
                            if attempt_run_id_for_turn is not None:
                                attempt_id = run_usage_registry.start_provider_attempt(
                                    attempt_run_id_for_turn,
                                    provider_model=candidate_model,
                                    retry_of_attempt_id=retry_of_attempt_id,
                                )
                            retry_of_attempt_id = None
                            provider_stream = await self._client.create(
                                **request_kwargs
                            )
                            async for provider_item in coalesce_response_stream(
                                provider_stream
                            ):
                                if isinstance(provider_item, ResponseToolCall):
                                    provider_tool_observed = True
                                if isinstance(provider_item, ResponseCompleted):
                                    completed_receipt = provider_item
                                if not provider_event_observed:
                                    provider_event_observed = True
                                    active_model = candidate_model
                                    if latency_run_id_for_turn is not None:
                                        run_latency_registry.mark(
                                            latency_run_id_for_turn,
                                            "first_provider_byte",
                                            attributes={
                                                "provider": (
                                                    request_provider_for_turn
                                                    or "unknown"
                                                ),
                                                "model": candidate_model,
                                                "provider_byte_source": (
                                                    "first_normalized_event"
                                                ),
                                            },
                                        )
                                await event_queue.put(("provider", provider_item))
                            if (
                                completed_receipt is not None
                                and _reasoning_finish_status(
                                    completed_receipt.finish_reason
                                )
                                == "error"
                            ):
                                raise ProviderGenerationError(
                                    completed_receipt.finish_reason or "unknown"
                                )
                            if attempt_id is not None:
                                run_usage_registry.finish_provider_attempt(
                                    attempt_run_id_for_turn or "",
                                    attempt_id,
                                    status=(
                                        "completed"
                                        if completed_receipt is not None
                                        else "failed"
                                    ),
                                    usage_reported=bool(
                                        completed_receipt is not None
                                        and completed_receipt.usage_reported
                                    ),
                                    usage=(
                                        completed_receipt.usage
                                        if completed_receipt is not None
                                        and completed_receipt.usage_reported
                                        else None
                                    ),
                                )
                            if completed_receipt is None:
                                raise RuntimeError(
                                    "Provider stream ended without a terminal "
                                    "ResponseCompleted receipt"
                                )
                            return
                        except BaseException as exc:
                            if attempt_id is not None:
                                run_usage_registry.finish_provider_attempt(
                                    attempt_run_id_for_turn or "",
                                    attempt_id,
                                    status=(
                                        "cancelled"
                                        if isinstance(exc, asyncio.CancelledError)
                                        else "failed"
                                    ),
                                    usage_reported=False,
                                    usage=None,
                                )
                            delay = (
                                None
                                if provider_tool_observed
                                else self._provider_retry_policy.delay_seconds(
                                    attempt,
                                    exc,
                                )
                            )
                            if delay is None:
                                if (
                                    not provider_event_observed
                                    and self._provider_retry_policy.is_retryable(exc)
                                    and candidate_index + 1 < len(candidate_models)
                                ):
                                    retry_of_attempt_id = attempt_id
                                    candidate_index += 1
                                    attempt = 1
                                    logger.warning(
                                        "responses_provider_model_fallback",
                                        provider=(
                                            request_provider_for_turn or "unknown"
                                        ),
                                        from_model=candidate_model,
                                        to_model=candidate_models[candidate_index],
                                        provider_turn=provider_turn_for_turn,
                                        error=str(exc),
                                    )
                                    continue
                                await event_queue.put(("provider_failed", exc))
                                return
                            logger.warning(
                                "responses_provider_retry",
                                provider=request_provider_for_turn or "unknown",
                                model=candidate_model,
                                provider_turn=provider_turn_for_turn,
                                attempt=attempt,
                                delay_seconds=delay,
                                error=str(exc),
                            )
                            if provider_event_observed:
                                await event_queue.put(
                                    (
                                        "provider_retry",
                                        {
                                            "attempt": attempt,
                                            "error": str(exc),
                                        },
                                    )
                                )
                            await asyncio.sleep(delay)
                            retry_of_attempt_id = attempt_id
                            attempt += 1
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
                        if frontier_guard is not None:
                            await frontier_guard()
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
                if queue_kind == "provider_retry":
                    streamed_candidate_chars = ambiguous_streamed_chars + sum(
                        len("".join(chunks)) for chunks in final_chunks_by_item.values()
                    )
                    if streamed_candidate_chars:
                        yield RuntimeAnswerDraftRetract(chars=streamed_candidate_chars)
                    response_text_chunks.clear()
                    ambiguous_streamed_chars = 0
                    final_chunks_by_item.clear()
                    final_completed_items.clear()
                    final_item_id = None
                    final_output_index = None
                    commentary_chunks_by_item.clear()
                    commentary_completed_items.clear()
                    commentary_snapshots.clear()
                    last_completed = None
                    if reasoning_window_started:
                        yield RuntimeReasoningWindowCompleted(
                            window_id=reasoning_window_id,
                            provider_turn=turn_index,
                            provider_response_id=None,
                            duration_ms=int(
                                (time.perf_counter() - provider_started_at) * 1000
                            ),
                            reasoning_tokens=reasoning_tokens,
                            finish_reason="provider_retry",
                            status="error",
                        )
                    reasoning_window_id = (
                        f"{rollout_scope}:reasoning:{turn_index}:{uuid.uuid4().hex}"
                    )
                    reasoning_window_started = reasoning_efforts is not None
                    reasoning_chunk_seq = 0
                    reasoning_tokens = 0
                    provider_started_at = time.perf_counter()
                    if reasoning_efforts is not None:
                        yield RuntimeReasoningWindowStarted(
                            window_id=reasoning_window_id,
                            provider_turn=turn_index,
                            requested_effort=reasoning_efforts[0],
                            effective_effort=reasoning_efforts[1],
                        )
                    continue
                if queue_kind == "provider_failed":
                    streamed_candidate_chars = ambiguous_streamed_chars + sum(
                        len("".join(chunks))
                        for chunks in final_chunks_by_item.values()
                    )
                    if streamed_candidate_chars:
                        yield RuntimeAnswerDraftRetract(chars=streamed_candidate_chars)
                    if reasoning_window_started:
                        cancelled = isinstance(queue_payload, asyncio.CancelledError)
                        yield RuntimeReasoningWindowCompleted(
                            window_id=reasoning_window_id,
                            provider_turn=turn_index,
                            provider_response_id=None,
                            duration_ms=int(
                                (time.perf_counter() - provider_started_at) * 1000
                            ),
                            reasoning_tokens=reasoning_tokens,
                            finish_reason=(None if cancelled else "provider_error"),
                            status="cancelled" if cancelled else "error",
                        )
                    raise queue_payload
                if queue_kind == "scheduler_failed":
                    call_id, error = queue_payload
                    online_tasks.pop(call_id, None)
                    if reasoning_window_started:
                        yield RuntimeReasoningWindowCompleted(
                            window_id=reasoning_window_id,
                            provider_turn=turn_index,
                            provider_response_id=None,
                            duration_ms=int(
                                (time.perf_counter() - provider_started_at) * 1000
                            ),
                            reasoning_tokens=reasoning_tokens,
                            finish_reason="tool_error",
                            status="error",
                        )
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
                        if item.text and stream_text_as_answer_candidate:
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
                        if stream_text_as_answer_candidate and final_text.startswith(
                            streamed_text
                        ):
                            suffix = final_text[len(streamed_text) :]
                            if suffix:
                                yield RuntimeTextDelta(text=suffix)
                        final_completed_items.add(item.item_id)
                        if stream_text_as_answer_candidate:
                            final_item_id = item.item_id
                            final_output_index = item.output_index
                    continue

                if isinstance(item, ResponseTextDelta):
                    response_text_chunks.append(item.text)
                    if (
                        item.text
                        and request_provider in _UNLABELED_CHAT_COMPLETIONS_PROVIDERS
                    ):
                        if stream_text_as_answer_candidate:
                            ambiguous_streamed_chars += len(item.text)
                            yield RuntimeTextDelta(text=item.text)
                        elif not buffered_tool_calls:
                            pending_text = "".join(response_text_chunks)
                            suffix = pending_text[ambiguous_streamed_chars:]
                            if suffix:
                                ambiguous_streamed_chars = len(pending_text)
                                yield RuntimeTextDelta(text=suffix)
                    continue

                if isinstance(item, ResponseReasoningDelta):
                    if not reasoning_window_started:
                        reasoning_window_started = True
                        yield RuntimeReasoningWindowStarted(
                            window_id=reasoning_window_id,
                            provider_turn=turn_index,
                            requested_effort=None,
                            effective_effort=None,
                        )
                    yield RuntimeReasoningDelta(
                        window_id=reasoning_window_id,
                        provider_turn=turn_index,
                        chunk_seq=reasoning_chunk_seq,
                        text=item.text,
                        elapsed_ms=int(
                            (time.perf_counter() - provider_started_at) * 1000
                        ),
                    )
                    reasoning_chunk_seq += 1
                    continue

                if isinstance(item, ResponseReasoningUpdate):
                    reasoning_tokens = max(
                        reasoning_tokens,
                        item.reasoning_tokens,
                    )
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
                                "model": active_model,
                            },
                        )
                    buffered_tool_calls.append(call)
                    if ambiguous_streamed_chars > 0:
                        # The text streamed live under the optimistic answer
                        # bet, but the turn kept working: retract it from the
                        # answer draft. It re-enters below as commentary.
                        yield RuntimeAnswerDraftRetract(chars=ambiguous_streamed_chars)
                        ambiguous_streamed_chars = 0
                    commentary_text = _normalize_commentary_text(
                        "".join(response_text_chunks)
                    )
                    if commentary_text:
                        response_text_chunks.clear()
                        ordered_rollout.note_commentary(
                            provider_turn=turn_index,
                            text=commentary_text,
                        )
                        commentary_item_id = _unlabeled_commentary_item_id(
                            unlabeled_commentary_segment
                        )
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
                        if not (
                            stream_text_as_answer_candidate
                            and request_provider
                            in _UNLABELED_CHAT_COMPLETIONS_PROVIDERS
                        ):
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
                        or not _tool_call_is_read_only(call)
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
                    usage_run_id = run_id_from_metadata(
                        metadata
                    ) or run_id_from_metadata(runtime_metadata)
                    if usage_run_id is not None:
                        run_usage_registry.record(
                            usage_run_id,
                            accumulated_usage,
                            provider_model=active_model,
                        )
            provider_elapsed_ms = int(
                (time.perf_counter() - provider_started_at) * 1000
            )

            if last_completed is None:
                raise RuntimeError(
                    "Responses stream completed without terminal "
                    "ResponseCompleted event"
                )

            if reasoning_window_started:
                finish_status = _reasoning_finish_status(last_completed.finish_reason)
                yield RuntimeReasoningWindowCompleted(
                    window_id=reasoning_window_id,
                    provider_turn=turn_index,
                    provider_response_id=last_completed.response_id,
                    duration_ms=provider_elapsed_ms,
                    reasoning_tokens=max(
                        reasoning_tokens,
                        _nonnegative_int(last_completed.usage.get("reasoning_tokens")),
                    ),
                    finish_reason=last_completed.finish_reason,
                    status=finish_status,
                )
                if finish_status == "error":
                    raise RuntimeError(
                        "Provider generation failed: "
                        f"{last_completed.finish_reason or 'unknown'}"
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
                commentary_text = _normalize_commentary_text(
                    "".join(response_text_chunks)
                )
                if commentary_text:
                    ordered_rollout.note_commentary(
                        provider_turn=turn_index,
                        text=commentary_text,
                    )
                    run_item_scope = (
                        metadata.get("run_id")
                        if metadata is not None and metadata.get("run_id")
                        else last_completed.response_id
                    )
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
                    if not (
                        stream_text_as_answer_candidate
                        and request_provider in _UNLABELED_CHAT_COMPLETIONS_PROVIDERS
                    ):
                        yield RuntimeAssistantMessage(
                            item_id=commentary_item_id,
                            phase="commentary",
                            text=commentary_text,
                            output_index=commentary_output_index,
                        )
            else:
                turn_text = "".join(response_text_chunks)
                if (
                    stream_text_as_answer_candidate
                    and request_provider not in _UNLABELED_CHAT_COMPLETIONS_PROVIDERS
                ):
                    for text in response_text_chunks:
                        yield RuntimeTextDelta(text=text)
                snapshot_has_evidence = bool(
                    self._attribution_snapshot_provider is not None
                    and self._attribution_snapshot_provider().evidence
                )
                requires_terminal_publication = bool(
                    turn_text.strip()
                    and terminal_tool_schema is not None
                    and (terminal_submission_required or snapshot_has_evidence)
                )
                if requires_terminal_publication:
                    terminal_submission_required = True
                    unstructured_terminal_attempt = True
                    streamed_chars = (
                        len(turn_text)
                        if stream_text_as_answer_candidate
                        else ambiguous_streamed_chars
                    )
                    if streamed_chars > 0:
                        yield RuntimeAnswerDraftRetract(chars=streamed_chars)
                    ambiguous_streamed_chars = 0
                    final_item_id = None
                    final_output_index = None
                elif not stream_text_as_answer_candidate and turn_text.strip():
                    # The model stopped calling tools, and by the loop contract
                    # that choice ends the run. Promote this turn's text instead
                    # of regenerating the same answer in another provider turn.
                    # Any prefix already streamed optimistically is skipped so
                    # the draft never duplicates.
                    promoted_final_answer = True
                    remainder = turn_text[ambiguous_streamed_chars:]
                    if remainder:
                        yield RuntimeTextDelta(text=remainder)
                if (
                    stream_text_as_answer_candidate or promoted_final_answer
                ) and turn_text.strip():
                    final_item_id = (
                        f"{rollout_scope}:{last_completed.response_id}:"
                        f"assistant:final:{turn_index}"
                    )
                    final_output_index = 0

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
                model=active_model,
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
                        model=active_model,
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
                    if frontier_guard is not None:
                        await frontier_guard()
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
                prepared_output_items = _ordered_tool_outputs(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                )
                prepared_output_items.extend(
                    dict(item) for item in turn_attribution_context
                )
                _append_attribution_catalog_delta(
                    prepared_output_items,
                    retained=turn_attribution_context,
                )
                prepared_outputs = tuple(prepared_output_items)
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

                # A durable permission continuation resumes by making the
                # *next* provider request, not by replaying this response.
                loop_state = _loop_state_payload(next_turn_index=turn_index + 1)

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
                            provider_model=active_model,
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
                                self._attribution_snapshot_provider().model_dump(
                                    mode="json"
                                )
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
            if unstructured_terminal_attempt:
                next_turn_index = turn_index + 1
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=[
                        {
                            "role": "user",
                            "content": (
                                "The draft was not published because this run "
                                "contains canonical evidence. Call "
                                "submit_attributed_answer now with ordered answer "
                                "blocks and current-run {{vN}} placeholders. "
                                "Do not return prose outside that tool."
                            ),
                        }
                    ],
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                    allow_compaction=False,
                )
                turn_index = next_turn_index
                continue
            force_progress_closeout = False
            if buffered_tool_calls and pending_tool_outputs:
                frontier_fingerprint = hashlib.sha256(
                    json.dumps(
                        {
                            "calls": [
                                {
                                    "tool": call.effective_tool_name,
                                    "arguments": call.arguments,
                                }
                                for call in buffered_tool_calls
                            ],
                            "outputs": pending_tool_outputs,
                        },
                        ensure_ascii=False,
                        sort_keys=True,
                        separators=(",", ":"),
                        default=str,
                    ).encode("utf-8")
                ).hexdigest()
                if frontier_fingerprint == last_frontier_fingerprint:
                    repeated_frontier_count += 1
                else:
                    last_frontier_fingerprint = frontier_fingerprint
                    repeated_frontier_count = 1
                force_progress_closeout = (
                    repeated_frontier_count
                    >= self._progress_policy.max_repeated_frontiers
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
                # Even though no further provider turn is needed, commit the
                # completed tool frontier before exposing the server-owned
                # terminal answer. A process exit in the narrow publish window
                # can then resume without executing those tools again.
                await _commit_frontier(
                    next_input=_ordered_tool_outputs(
                        pending_tool_outputs,
                        calls=buffered_tool_calls,
                    ),
                    completed=last_completed,
                    next_turn_index=turn_index + 1,
                    allow_compaction=False,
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
                next_input = _ordered_tool_outputs(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                )
                next_input.extend(
                    dict(item) for item in turn_attribution_context
                )
                _append_attribution_catalog_delta(
                    next_input,
                    retained=turn_attribution_context,
                )
                if force_progress_closeout:
                    next_input.append(
                        {
                            "role": "user",
                            "content": (
                                (
                                    "The terminal submission repeated without "
                                    "becoming valid. Revise only the rejected "
                                    "answer blocks and call "
                                    "submit_attributed_answer again; prose cannot "
                                    "be published."
                                )
                                if terminal_submission_required
                                else (
                                    "The last tool frontier repeated without new "
                                    "state. Stop calling tools and deliver the best "
                                    "supported answer now. Mark unresolved points "
                                    "with confidence."
                                )
                            ),
                        }
                    )
                next_turn_index = turn_index + 1
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=next_input,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                )
                if force_progress_closeout and not terminal_submission_required:
                    force_final_synthesis = True
                turn_index = next_turn_index
                continue

            if pending_tool_outputs:
                pending_frontier = [dict(item) for item in pending_tool_outputs]
                pending_frontier.extend(
                    dict(item) for item in turn_attribution_context
                )
                _append_attribution_catalog_delta(
                    pending_frontier,
                    retained=turn_attribution_context,
                )
                next_turn_index = turn_index + 1
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=pending_frontier,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                )
                turn_index = next_turn_index
                continue

            if not stream_text_as_answer_candidate and not promoted_final_answer:
                # A terminal publication boundary may never degrade to prose.
                # Otherwise preserve the existing text-only recovery for a
                # turn that produced neither tool calls nor text.
                next_input = [
                    {
                        "role": "user",
                        "content": (
                            (
                                "Call submit_attributed_answer with the complete "
                                "ordered answer blocks and current-run {{vN}} "
                                "placeholders. Do not return prose outside that "
                                "tool."
                            )
                            if terminal_submission_required
                            else (
                                "Now produce the final user-facing answer from the "
                                "evidence already gathered. Do not call tools."
                            )
                        ),
                    }
                ]
                next_turn_index = turn_index + 1
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=next_input,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                )
                if not terminal_submission_required:
                    force_final_synthesis = True
                turn_index = next_turn_index
                continue

            yield RuntimeCompleted(
                response_id=last_completed.response_id,
                usage=accumulated_usage,
                response_items=tuple(rollout_response_items),
                final_response_identity=final_response_identity,
            )
            return
