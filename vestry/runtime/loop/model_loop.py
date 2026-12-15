from __future__ import annotations

import asyncio
import copy
import json
import time
import uuid
from collections.abc import (
    AsyncGenerator,
    Awaitable,
    Callable,
    Collection,
    Iterable,
    Mapping,
    Sequence,
)
from contextlib import AsyncExitStack, aclosing, suppress
from dataclasses import dataclass, field, replace
from functools import wraps
from typing import Any, Literal, cast

import sentry_sdk
from pydantic import BaseModel, ValidationError
from sentry_sdk.tracing import Span

from vestry.attribution.contracts import AttributionRunSnapshot, SuggestedAction
from vestry.attribution.references import (
    is_model_evidence_reference,
)
from vestry.infrastructure.clients.provider_retry import ProviderRetryPolicy
from vestry.infrastructure.clients.responses_types import (
    ResponseAssistantMessageDelta,
    ResponseAssistantMessageDone,
    ResponseAssistantMessageStart,
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseToolCall,
    ResponseWebSearchAction,
    ResponseWebSearchActivity,
    ResponseWebSearchSource,
    UnexpectedAnswerToolCall,
)
from vestry.infrastructure.clients.responses_types import (
    response_finish_status as _reasoning_finish_status,
)
from vestry.infrastructure.clients.responses_types import (
    response_terminal_disposition as _response_terminal_disposition,
)
from vestry.logging import get_logger
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    merge_user_answers_into_arguments,
)
from vestry.orchestrator.stream_coalescing import coalesce_response_stream
from vestry.orchestrator.tool_contract import (
    ToolApprovalResolutionContext,
    ToolDef,
)
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    reconcile_discovery_grants,
    record_skill_dependencies,
    resolve_effective_tool_call,
)
from vestry.orchestrator.tool_outcome import (
    ToolOutcome,
    ToolOutcomeKind,
    ToolResponseAction,
    function_call_output,
    permission_payload,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
    PermissionDecision,
    ToolPermissionContext,
    ToolPermissionResolution,
    ToolPolicyEngine,
    build_default_tool_policy_engine,
    prepare_tool_permission,
)
from vestry.orchestrator.tool_pool import (
    ToolExecutionSnapshot,
    ToolRegistry,
    compile_tool_execution_snapshot,
    tool_pool_request_payload,
)
from vestry.orchestrator.tool_result_store import (
    DEFAULT_MODEL_TOOL_RESULT_CHARS,
    FileToolResultStore,
    UnknownToolResultReference,
    project_tool_model_output,
)
from vestry.orchestrator.tool_runtime_state import (
    FinancialMissionBinding,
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
from vestry.runtime.contracts import ToolActivityTitle
from vestry.runtime.durable_intent import (
    IntentFrontierCompaction,
    IntentFrontierState,
    stable_payload_sha256,
)
from vestry.runtime.loop.assistant_text import (
    AssistantTextProjection,
    decode_answer_json,
)
from vestry.runtime.loop.compaction import (
    estimate_provider_input_budget,
    estimate_provider_request_overhead,
    is_context_window_exceeded,
)
from vestry.runtime.loop.context_assembly import ContextBudget
from vestry.runtime.loop.evidence_catalog import (
    evidence_ids_referenced_by_provider_input,
)
from vestry.runtime.loop.models import ModelAnswer, PendingTurnInputSource
from vestry.runtime.loop.source_evidence import TurnEvidenceReview
from vestry.runtime.loop_state import (
    LOOP_USAGE_KEYS,
    CompactionPrefill,
    ResponsesLoopState,
)
from vestry.runtime.ordered_rollout import OrderedRollout
from vestry.runtime.plugin_mentions import selected_plugin_instructions
from vestry.runtime.provider_tool_projection import PreparedProviderTools
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.transcript_items import (
    ModelFunctionCallItem,
    ModelFunctionCallOutputItem,
    ModelReasoningItem,
    ModelResponseItem,
    ModelRolloutItem,
    ModelWebSearchCallItem,
    contextual_user_message,
    is_contextual_user_message,
    provider_input_from_response_items,
    provider_message_content_from_chat_input,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
    response_item_from_web_search_call,
    validate_response_item,
)

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]
LoopInputKind = Literal["request", "replayed_history", "compacted_history"]
FrontierCheckpointSink = Callable[[IntentFrontierState], Awaitable[None]]
FrontierGuard = Callable[[], Awaitable[None]]
FrontierCompactor = Callable[
    [IntentFrontierState], Awaitable[IntentFrontierCompaction | None]
]
logger = get_logger(__name__)


def _provider_input_items(value: Any) -> list[dict[str, Any]]:
    """Normalize one provider request into the loop's canonical item list."""

    if isinstance(value, list):
        if not all(isinstance(item, Mapping) for item in value):
            raise ValueError("provider input must contain only JSON objects")
        return [dict(item) for item in value]
    if isinstance(value, Mapping):
        return [dict(value)]
    return [{"role": "user", "content": str(value)}]


@dataclass(frozen=True, slots=True)
class LoopProgressPolicy:
    """Provider turn budget and bounded empty-response transport recovery."""

    max_provider_turns: int = 256
    max_empty_responses: int = 3
    max_citation_revisions: int = 2


@dataclass(frozen=True, slots=True)
class RuntimeReasoningDelta:
    window_id: str
    provider_turn: int
    chunk_seq: int
    text: str
    elapsed_ms: int
    summary_index: int | None = None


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
class RuntimeStreamError:
    message: str
    attempt: int
    retry_after_ms: int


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
class RuntimeWebSearchActivity:
    """Provider-native search projected onto Vestry's work-activity seam."""

    provider_item_id: str
    provider_turn: int
    status: Literal["started", "completed", "failed"]
    output_index: int | None
    action: ResponseWebSearchAction | None
    sources: tuple[ResponseWebSearchSource, ...]
    error: str | None = None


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
    activity_title: str | None = field(default=None, compare=False)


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
    answers: dict[str, str] | None = field(default=None, compare=False)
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
    outcome: ToolOutcome
    duration_ms: int
    execution_group: RuntimeToolExecutionGroup | None = None
    item_id: str | None = field(default=None, compare=False)
    output_index: int | None = field(default=None, compare=False)
    provider_turn: int = field(default=0, compare=False)
    tool_def: ToolDef | None = field(default=None, compare=False, repr=False)
    activity_title: str | None = field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class RuntimeTextDelta:
    text: str
    visibility: Literal["user", "transient"] = "user"


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessage:
    item_id: str
    phase: Literal["commentary", "final_answer"] | None
    text: str
    output_index: int = 0
    status: Literal["completed", "retracted"] = "completed"


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessageStart:
    item_id: str
    phase: Literal["commentary", "final_answer"] | None
    output_index: int


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessageDelta:
    item_id: str
    phase: Literal["commentary", "final_answer"] | None
    text: str
    output_index: int


@dataclass(slots=True)
class _AssistantItemState:
    """One assistant item; each append advances its projections exactly once."""

    item_id: str
    output_index: int
    phase: Literal["commentary", "final_answer"] | None
    published: bool = False
    completed: bool = False
    completion_published: bool = False
    pending_commentary: bool = False
    retracted: bool = False
    control_integrity_enabled: bool = False
    structured_answer: bool = False
    last_delta: str = ""
    _projection: AssistantTextProjection = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._projection = AssistantTextProjection(
            structured=self.structured_answer,
            control_integrity=self.control_integrity_enabled,
        )

    def append(self, text: str, *, final: bool = False) -> str:
        self.last_delta = self._projection.append(text, final=final)
        self.completed = final
        return self.last_delta

    @property
    def raw_text(self) -> str:
        return self._projection.raw_text

    @property
    def has_structured_answer(self) -> bool:
        return self._projection.format == "json"

    @property
    def authored_text(self) -> str:
        return self._projection.authored_text

    @property
    def text(self) -> str:
        return self._projection.text

    @property
    def has_visible_content(self) -> bool:
        return self._projection.has_visible_content and not self.control_artifact

    @property
    def control_artifact(self) -> bool:
        return self._projection.control_artifact



def _assistant_preview_retractions(
    items: Mapping[str, _AssistantItemState],
) -> tuple[RuntimeAssistantMessage, ...]:
    """Retract every unresolved or final preview owned by one attempt."""

    retractions: list[RuntimeAssistantMessage] = []
    for item in items.values():
        if not (
            item.published
            and not item.retracted
            and (item.phase != "commentary" or item.control_artifact)
        ):
            continue
        item.retracted = True
        retractions.append(
            RuntimeAssistantMessage(
                item_id=item.item_id,
                phase=item.phase,
                text=item.text,
                output_index=item.output_index,
                status="retracted",
            )
        )
    return tuple(retractions)


@dataclass(frozen=True, slots=True)
class RuntimeCompleted:
    response_id: str
    usage: dict[str, int]
    output: BaseModel | None = field(default=None, compare=False, repr=False)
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
    suggested_actions: tuple[SuggestedAction, ...] = ()


@dataclass(frozen=True, slots=True)
class RuntimeContextWindowUsage:
    """Provider-observed size of the active context after one response."""

    active_context_tokens: int
    provider_model: str


def _nonnegative_int(value: object, *, default: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return default
    return value


@dataclass(frozen=True, slots=True)
class _ScheduledTurnCompleted:
    result: ScheduledTurnResult


@dataclass(frozen=True, slots=True)
class _ScheduledTurnFailed:
    error: BaseException


RuntimeEvent = (
    RuntimeReasoningWindowStarted
    | RuntimeReasoningDelta
    | RuntimeReasoningWindowCompleted
    | RuntimeStreamError
    | RuntimeWorkUpdate
    | RuntimeWebSearchActivity
    | RuntimeToolStart
    | RuntimeToolPermissionRequest
    | RuntimeToolPermissionResolved
    | RuntimeToolEnd
    | RuntimeAssistantMessageStart
    | RuntimeAssistantMessageDelta
    | RuntimeAssistantMessage
    | RuntimeTextDelta
    | RuntimeContextWindowUsage
    | RuntimeCompleted
)


_GLM_REASONING_EFFORT_ALIASES = {
    "minimal": "none",
    "low": "high",
    "medium": "high",
    "xhigh": "max",
}
_PROVIDER_OPTIONS_REASONING_PROVIDERS = frozenset(
    {"glm", "deepseek", "qwen", "openai", "chatgpt"}
)


def _reasoning_window_efforts(
    *,
    provider: str | None,
    reasoning: Mapping[str, Any] | None,
    extra_body: Mapping[str, Any] | None,
) -> tuple[str | None, str | None] | None:
    """Return the selected/effective effort when this turn enables thinking."""

    if provider in _PROVIDER_OPTIONS_REASONING_PROVIDERS:
        raw_options = (extra_body or {}).get("provider_options")
        options = raw_options if isinstance(raw_options, Mapping) else {}
        if options.get("thinking") is not True:
            return None
        raw_effort = options.get("reasoning_effort")
        requested = raw_effort.strip().lower() if isinstance(raw_effort, str) else None
        effective = (
            _GLM_REASONING_EFFORT_ALIASES.get(requested, requested)
            if provider == "glm"
            else requested
        )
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


def _response_reasoning_finish_status(
    completed: ResponseCompleted,
) -> Literal["completed", "truncated", "error", "cancelled"]:
    """Project provider completion separately from answer commit authority."""

    finish_status = _reasoning_finish_status(completed.finish_reason)
    if finish_status == "error":
        return "error"
    if completed.terminal_status == "incomplete":
        return "truncated"
    return finish_status


def _advertised_wire_tool_types(
    snapshot: ToolExecutionSnapshot,
) -> frozenset[str]:
    """Return capability kinds from the immutable provider wire projection."""

    tool_types: set[str] = set()
    for declaration in snapshot.wire_tools:
        raw_type = declaration.get("type")
        if isinstance(raw_type, str):
            tool_types.add(raw_type)
        if declaration.get("functionDeclarations"):
            tool_types.add("function")
        if declaration.get("type") == "namespace":
            tool_types.update(
                tool.get("type")
                for tool in declaration.get("tools", ())
                if isinstance(tool.get("type"), str)
            )
        if "google_search" in declaration or "googleSearch" in declaration:
            tool_types.add("web_search")
    return frozenset(tool_types)


class ProviderGenerationError(RuntimeError):
    """A provider returned a terminal generation failure rather than an answer."""

    def __init__(
        self,
        finish_reason: str,
        *,
        terminal_status: Literal["error", "incomplete"] = "error",
    ) -> None:
        self.finish_reason = finish_reason
        # Repeating an exhausted output budget is not transient recovery.
        self.retryable = finish_reason == "insufficient_system_resource"
        outcome = "incomplete" if terminal_status == "incomplete" else "failed"
        super().__init__(f"Provider generation {outcome}: {finish_reason}")


def _runtime_event_from_scheduler(event: SchedulerEvent) -> RuntimeEvent:
    if isinstance(event, SchedulerPermissionResolved):
        return RuntimeToolPermissionResolved(
            call_id=event.call_id,
            tool_name=event.tool_name,
            decision=event.decision,
            answers=None,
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
            activity_title=event.activity_title,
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
        activity_title=event.activity_title,
        call_id=event.call_id,
        tool_name=event.tool_name,
        is_native=False,
        summary=event.summary,
        output=event.output,
        outcome=event.outcome,
        duration_ms=event.duration_ms,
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

    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError as exc:
        raise ToolInvocationResolutionError(
            "invalid_arguments_json",
            "Tool arguments are not valid JSON "
            f"at line {exc.lineno}, column {exc.colno}: {exc.msg}. "
            "Send one complete JSON object with the corrected arguments.",
            details={
                "validation_path": "$",
                "line": exc.lineno,
                "column": exc.colno,
                "position": exc.pos,
            },
        ) from exc
    if not isinstance(parsed, dict):
        raise ToolInvocationResolutionError(
            "invalid_arguments_envelope",
            "Function tool arguments must decode to a JSON object. "
            "Send the corrected arguments as an object.",
            details={"validation_path": "$"},
        )
    return parsed


def _add_token_usage(
    totals: dict[str, int],
    usage: dict[str, int] | None,
) -> None:
    if not usage:
        return
    for key in LOOP_USAGE_KEYS:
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


def _publication_fields(calls, results) -> tuple[str, ...]:
    """Only an exclusive, successful VQL publication can finish a numeric request."""
    if len(calls) != 1:
        return ()
    call = next(iter(calls))
    if (
        call.effective_tool_name != "vql_query"
        or call.arguments.get("final_answer") is not True
    ):
        return ()
    for batch in results:
        for event in batch.events:
            if (
                isinstance(event, SchedulerToolResult)
                and event.call_id == call.call_id
                and event.outcome.kind is ToolOutcomeKind.SUCCEEDED
            ):
                payload = event.outcome.canonical_payload()
                if not isinstance(payload, dict):
                    return ()
                fields = payload.get("published_fields")
                if (
                    isinstance(fields, list)
                    and fields
                    and all(isinstance(f, str) and f for f in fields)
                    and len(fields) == len(set(fields))
                ):
                    return tuple(fields)
    return ()


def _rejected_call_signatures(calls, turn_results) -> set[str]:
    """Fingerprint wholly rejected batches. Any productive sibling resets recovery."""
    by_id = {call.call_id: call for call in calls}
    signatures = set()
    rejected_ids = set()
    for result in turn_results:
        for event in result.events:
            if not isinstance(event, SchedulerToolResult):
                continue
            call = by_id.get(event.call_id)
            if call is None:
                return set()
            outcome = event.outcome
            diagnostic = outcome.summary
            if (
                outcome.kind is ToolOutcomeKind.HANDLER_FAILED
                and outcome.has_canonical_output
            ):
                output = event.event_output
                if not isinstance(output, Mapping) or any(
                    output.get(key)
                    for key in (
                        "results",
                        "ledger_results",
                        "evidence",
                        "_artifacts",
                        "committed",
                    )
                ):
                    return set()
                diagnostic = output.get("ledger_errors") or diagnostic
            elif (
                outcome.kind is not ToolOutcomeKind.BLOCKED
                and outcome.response_action is not ToolResponseAction.REPAIR_CALL
            ):
                return set()
            recovery = outcome.details.get("recovery", {})
            malformed = (
                isinstance(recovery, Mapping)
                and recovery.get("code") == "invalid_arguments_json"
            )
            arguments = call.raw_arguments if malformed else call.arguments
            signatures.add(
                stable_payload_sha256(
                    (
                        call.effective_tool_name,
                        arguments,
                        outcome.error_code,
                        diagnostic,
                    )
                )
            )
            rejected_ids.add(call.call_id)
    return signatures if rejected_ids == by_id.keys() else set()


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
    actor_id: str,
    session_id: str,
    request_arguments: dict[str, Any] | None = None,
) -> BufferedToolCall:
    base_arguments = (
        dict(request_arguments)
        if request_arguments is not None
        else dict(call.arguments)
    )
    resolve_approval = (
        call.tool_def.permissions.resolve_approval
        if call.tool_def is not None
        else None
    )
    if resolve_approval is not None:
        arguments = resolve_approval(
            dict(call.arguments),
            resolution.answers or {},
            ToolApprovalResolutionContext(
                actor_id=actor_id,
                session_id=session_id,
                call_id=call.call_id,
                tool_name=call.effective_tool_name,
            ),
        )
    elif call.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME:
        arguments = merge_user_answers_into_arguments(
            base_arguments,
            resolution.answers or {},
        )
    elif resolution.answers:
        raise ValueError("answers may only be set when resolving ask_user_question")
    else:
        arguments = dict(call.arguments)
    return replace(
        call,
        arguments=arguments,
        permission=None,
        resource_claims=(
            call.tool_def.resolve_resource_claims(arguments)
            if resolve_approval is not None and call.tool_def is not None
            else call.resource_claims
        ),
    )


def _run_owned_session(method):
    @wraps(method)
    async def run(self, *args, **kwargs):
        from vestry.infrastructure.clients.openai_responses import OpenAIResponsesClient

        owned_reads: set[asyncio.Task[Any]] = set()
        async with AsyncExitStack() as stack:
            loop = copy.copy(self)
            if isinstance(self._client, OpenAIResponsesClient):
                loop._client = await stack.enter_async_context(
                    self._client.turn_session()
                )
            try:
                async with aclosing(
                    method(loop, *args, _owned_read_tasks=owned_reads, **kwargs)
                ) as events:
                    async for event in events:
                        yield event
            finally:
                for task in owned_reads:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*owned_reads, return_exceptions=True)

    return run


class ModelToolLoop:
    def __init__(
        self,
        *,
        client: Any,
        tool_registry: ToolExecutionSnapshot | None = None,
        tool_policy_engine: ToolPolicyEngine | None = None,
        tool_permission_store: InMemoryToolPermissionStore | None = None,
        tool_result_store: FileToolResultStore | None = None,
        tool_runtime_state: ToolRuntimeState | None = None,
        aggregate_result_budget_chars: int | None = DEFAULT_MODEL_TOOL_RESULT_CHARS,
        scheduler_max_concurrency: int = 4,
        attribution_snapshot_provider: Callable[[], AttributionRunSnapshot]
        | None = None,
        initial_visible_evidence_ids: Collection[str] = (),
        evidence_review: TurnEvidenceReview | None = None,
        provider_retry_policy: ProviderRetryPolicy | None = None,
        progress_policy: LoopProgressPolicy | None = None,
        memory_external_context_recorder: Callable[[], Awaitable[None]] | None = None,
        prompt_usage_recorder: Callable[[], None] | None = None,
        on_context_window_exceeded: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._client = client
        self._evidence_review = evidence_review
        self._prompt_usage_recorder = prompt_usage_recorder
        self._on_context_window_exceeded = on_context_window_exceeded
        self._prepared_tools_key: tuple[str, ...] | None = None
        self._prepared_tools: PreparedProviderTools | None = None
        self._memory_external_context_recorder = memory_external_context_recorder
        self._execution_snapshot = tool_registry or compile_tool_execution_snapshot(
            ToolRegistry(tool_defs=())
        )
        self._tool_policy_engine = (
            tool_policy_engine or build_default_tool_policy_engine()
        )
        self._tool_permission_store = tool_permission_store
        self._tool_result_store = tool_result_store
        self._tool_runtime_state = tool_runtime_state or ToolRuntimeState()
        # Older suspended turns kept the active skill revision without its tool refs.
        if self._tool_runtime_state.active_skills:
            versions = {
                item.get("skill_id"): item.get("version")
                for item in self._tool_runtime_state.invoked_skills
            }
            for skill_id in self._tool_runtime_state.active_skills:
                if isinstance(version := versions.get(skill_id), str):
                    record_skill_dependencies(
                        skill_id,
                        version=version,
                        snapshot=self._execution_snapshot,
                        runtime_state=self._tool_runtime_state,
                        provider_turn=0,
                        restore=True,
                    )
        reconcile_discovery_grants(
            runtime_state=self._tool_runtime_state,
            registry=self._execution_snapshot.registry,
        )
        self._aggregate_result_budget_chars = aggregate_result_budget_chars
        self._scheduler_max_concurrency = max(1, scheduler_max_concurrency)
        self._attribution_snapshot_provider = attribution_snapshot_provider
        self._initial_visible_evidence_ids = frozenset(initial_visible_evidence_ids)
        self._provider_retry_policy = provider_retry_policy or ProviderRetryPolicy()
        self._progress_policy = progress_policy or LoopProgressPolicy()
        self._tool_scheduler = ToolSchedulerV2(
            tool_runtime_state=self._tool_runtime_state,
            tool_result_store=self._tool_result_store,
            aggregate_result_budget_chars=self._aggregate_result_budget_chars,
            max_concurrency=self._scheduler_max_concurrency,
            discovery_snapshot=self._execution_snapshot,
        )

    def _resolved_tools(self) -> PreparedProviderTools | None:
        discovered = tuple(self._tool_runtime_state.discovered_capabilities)
        if discovered != self._prepared_tools_key:
            prepared = self._execution_snapshot.prepared_provider_tools(discovered)
            if not prepared and self._execution_snapshot.wire_tools:
                raise RuntimeError(
                    "Tool snapshot has wire declarations without provider request tools"
                )
            self._prepared_tools = prepared or None
            self._prepared_tools_key = discovered
        return self._prepared_tools

    def request_overhead(
        self, *, text: Mapping[str, Any] | None = None, tool_choice: Any | None = None
    ) -> ContextBudget:
        return estimate_provider_request_overhead(
            self._resolved_tools(), text, tool_choice=tool_choice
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
            ) -> dict[str, Any] | ToolOutcome:
                del call_id
                return await self._execute_tool_result_fetch(
                    arguments,
                    metadata=metadata,
                )

            return _fetch_handler

        handler = self._execution_snapshot.get_handler(tool_name)
        if handler is None:
            raise KeyError(f"No handler registered for tool {tool_name!r}")
        return handler

    async def _buffer_tool_call(
        self,
        item: ResponseToolCall,
        *,
        metadata: dict[str, str] | None,
        index: int,
        provider_turn: int,
        advertised_names: frozenset[str],
    ) -> BufferedToolCall:
        wire_arguments: dict[str, Any] = {}
        try:
            wire_arguments = _parse_tool_arguments(item.arguments)
            effective_call = resolve_effective_tool_call(
                call_id=item.call_id,
                wire_tool_name=item.tool_name,
                advertised_names=advertised_names,
                wire_arguments=wire_arguments,
                snapshot=self._execution_snapshot,
                runtime_state=self._tool_runtime_state,
            )
        except ToolInvocationResolutionError as exc:
            target = self._execution_snapshot.registry.get(item.tool_name)
            target_name = target.name if target is not None else item.tool_name
            target_ref = (
                target.tool_ref if target is not None else f"{target_name}@unresolved"
            )
            normalized_arguments = dict(wire_arguments)
            if target is not None and target.display.model_activity_title:
                normalized_arguments.pop("activity_title", None)

            async def _resolution_error_handler(
                _arguments: dict[str, Any],
                *,
                call_id: str,
                error: ToolInvocationResolutionError = exc,
            ) -> ToolOutcome:
                del call_id
                return error.outcome(target_name)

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
                activity_title=ToolActivityTitle.from_wire(item.arguments) if target and target.display.model_activity_title else None,
            )
        tool_def = effective_call.tool_def
        arguments = dict(effective_call.arguments)
        handler = self._resolve_handler(
            tool_name=effective_call.effective_tool_name,
            metadata=metadata,
        )
        permission: PermissionDecision | None = None
        interrupt_behavior = "block"
        deadline_seconds: float | None = None

        if tool_def is not None:
            permission, handler = await prepare_tool_permission(
                self._tool_policy_engine,
                ToolPermissionContext(
                    call_id=item.call_id,
                    tool_name=effective_call.effective_tool_name,
                    arguments=arguments,
                    tool_def=tool_def,
                    request_ctx=self._execution_snapshot.request,
                    actor_id=(metadata or {}).get("actor")
                    or (metadata or {}).get("user_id"),
                    session_id=(metadata or {}).get("session_id"),
                ),
                handler,
            )
            interrupt_behavior = tool_def.semantics.interrupt_behavior
            deadline_seconds = tool_def.semantics.deadline_seconds

        try:
            resource_claims = (
                tool_def.resolve_resource_claims(arguments)
                if permission is not None
                else ()
            )
        except Exception as exc:
            # A failure while shaping the model's call is model input, not a
            # runtime invariant: publish it back as a tool error the model can
            # correct instead of letting it escape and abort the run.
            claims_error = ToolInvocationResolutionError(
                "resource_claims_resolution_failed",
                f"{effective_call.effective_tool_name} rejected this call "
                f"while resolving its resource claims: {exc}",
            )

            async def _claims_error_handler(
                _arguments: dict[str, Any],
                *,
                call_id: str,
                error: ToolInvocationResolutionError = claims_error,
            ) -> ToolOutcome:
                del call_id
                return error.outcome(effective_call.effective_tool_name)

            claims_item_scope = (
                metadata.get("run_id")
                if metadata is not None and metadata.get("run_id")
                else "runtime"
            )
            return BufferedToolCall(
                index=index,
                call_id=item.call_id,
                wire_tool_name=effective_call.wire_tool_name,
                effective_tool_name=effective_call.effective_tool_name,
                tool_ref=effective_call.tool_ref,
                arguments=arguments,
                tool_def=tool_def,
                handler=_claims_error_handler,
                permission=None,
                item_id=item.item_id
                or f"{claims_item_scope}:function-call:{provider_turn}:{index}",
                output_index=item.output_index
                if item.output_index is not None
                else index,
                provider_turn=provider_turn,
                raw_arguments=item.arguments,
                activity_title=effective_call.activity_title,
            )
        logger.info(
            "tool_invocation_resolved",
            call_id=item.call_id,
            wire_tool_name=effective_call.wire_tool_name,
            effective_tool_name=effective_call.effective_tool_name,
            tool_ref=effective_call.tool_ref,
            provider=self._execution_snapshot.request.provider or "unknown",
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
            activity_title=effective_call.activity_title,
        )

    async def _execute_tool_result_fetch(
        self,
        arguments: dict[str, Any],
        *,
        metadata: dict[str, str] | None,
    ) -> dict[str, Any] | ToolOutcome:
        reference_id = arguments.get("reference_id")
        if not isinstance(reference_id, str) or not reference_id.strip():
            return {
                "error": True,
                "error_code": "tool_result_reference_missing",
                "summary": "Tool result fetch failed: missing reference_id.",
            }
        reference_id = reference_id.strip()
        if reference_id.startswith("e_") or is_model_evidence_reference(reference_id):
            return {
                "error": True,
                "error_code": "evidence_ref_is_not_tool_result_reference",
                "summary": (
                    "Tool result fetch rejected an evidence ref. Evidence refs bind "
                    "answer facts and cannot be fetched. Use only a tr_... id from "
                    "a prior tool_result_reference payload; for "
                    "financial data, use VQL result references or a new scoped query."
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
        fetchable_tools = {
            tool.name
            for tool in self._execution_snapshot.registry.tool_defs
            if tool.catalog.namespace != "ledger"
            and tool.results.fetch_tool_name == "tool_result_fetch"
            and not tool.results.never_persist
        }
        try:
            return self._tool_result_store.fetch(
                session_id=session_id,
                reference_id=reference_id,
                view=arguments.get("view"),
                select_path=arguments.get("select_path"),
                offset=arguments.get("offset"),
                fetchable_tools=fetchable_tools,
            )
        except UnknownToolResultReference as exc:
            prior_refs = [
                {"reference_id": ref.reference_id, "tool_name": ref.tool_name}
                for ref in self._tool_runtime_state.tool_result_refs
                if ref.session_id == session_id
                and ref.reference_id != reference_id
                and ref.fetch_tool_name == "tool_result_fetch"
                and ref.tool_name in fetchable_tools
            ]
            return ToolOutcome.repairable_handler_failure(
                tool_name="tool_result_fetch",
                error_type=type(exc).__name__,
                error_code="tool_result_reference_unavailable",
                summary=(
                    "This result reference is unavailable. Copy the exact ID from the "
                    "matching prior tool receipt. If the source was a read and its "
                    "receipt is unavailable, repeat that read."
                ),
                details={
                    "reference_id": reference_id,
                    "recent_references": prior_refs[-8:],
                },
            )
        except (ValueError, PermissionError) as exc:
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
        max_concurrency: int | None = None,
        early_reads: Mapping[str, asyncio.Task[Any]] | None = None,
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
                    max_concurrency=max_concurrency,
                    early_reads=early_reads,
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

    @_run_owned_session
    async def run(
        self,
        *,
        model: str,
        input: Any,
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
        input_kind: LoopInputKind = "request",
        resume_frontier_index: int | None = None,
        recovering_admission: bool = False,
        restored_tool_results: Sequence[SchedulerToolResult] = (),
        frontier_checkpoint_sink: FrontierCheckpointSink | None = None,
        frontier_guard: FrontierGuard | None = None,
        frontier_compactor: FrontierCompactor | None = None,
        text: dict[str, Any] | None = None,
        planning_gate_binding: (
            Callable[[], FinancialMissionBinding | None] | None
        ) = None,
        block_final_until_planning_complete: bool = False,
        fresh_chain_fallback_models: tuple[str, ...] = (),
        extra_body: dict[str, Any] | None = None,
        pending_input_source: PendingTurnInputSource | None = None,
        provider_input_projector: (
            Callable[[list[dict[str, Any]]], Awaitable[list[dict[str, Any]]]] | None
        ) = None,
        _owned_read_tasks: set[asyncio.Task[Any]],
    ) -> AsyncGenerator[RuntimeEvent, None]:
        if block_final_until_planning_complete and planning_gate_binding is None:
            raise ValueError(
                "block_final_until_planning_complete needs a "
                "planning_gate_binding provider"
            )
        current_input = input

        active_model = model
        rollout_scope = (
            metadata.get("run_id")
            if metadata is not None and metadata.get("run_id")
            else "runtime"
        )
        ordered_rollout = OrderedRollout(
            run_id=rollout_scope,
        )
        current_previous_response_id = previous_response_id
        current_continuation_state = (
            dict(continuation_state) if continuation_state is not None else None
        )
        restored_loop_state = ResponsesLoopState.from_payload(resume_state)
        first_compaction_window_id = (
            restored_loop_state.first_compaction_window_id
            if restored_loop_state is not None
            else None
        )
        current_compaction_window_id = (
            restored_loop_state.current_compaction_window_id
            if restored_loop_state is not None
            else None
        )
        visible_evidence_ids = set(
            restored_loop_state.visible_evidence_ids
            if restored_loop_state is not None
            else self._initial_visible_evidence_ids
        )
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
        recorded_web_search_item_ids = {
            item.item_id
            for item in rollout_response_items
            if isinstance(item, ModelWebSearchCallItem)
        }

        recorded_reasoning_item_ids = {
            item.item_id
            for item in rollout_response_items
            if isinstance(item, ModelReasoningItem)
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

        accumulated_usage = (
            dict(restored_loop_state.accumulated_usage)
            if restored_loop_state is not None
            else dict.fromkeys(LOOP_USAGE_KEYS, 0)
        )
        resolved_max_tool_calls = (
            restored_loop_state.resolved_max_tool_calls
            if restored_loop_state is not None
            else max_tool_calls
        )
        turn_runtime_metadata = dict(runtime_metadata or metadata or {})
        executed_tool_call_count = (
            restored_loop_state.executed_tool_call_count
            if restored_loop_state is not None
            else 0
        )
        turn_index = (
            restored_loop_state.turn_index if restored_loop_state is not None else 0
        )
        # A restored context replacement is a new durable revision even when it
        # does not perform a provider turn. Keep the CAS cursor independent.
        frontier_index = (
            resume_frontier_index if resume_frontier_index is not None else 0
        )
        compaction_count = (
            restored_loop_state.compaction_count
            if restored_loop_state is not None
            else 0
        )
        compaction_prefill = (
            restored_loop_state.compaction_prefill
            if restored_loop_state is not None
            else None
        )
        if restored_loop_state is not None:
            compaction_initial_input = tuple(
                dict(item) for item in restored_loop_state.compaction_initial_input
            )
        else:
            initial_input = _provider_input_items(current_input)
            if instructions:
                initial_input.insert(
                    0,
                    {"role": "system", "content": instructions},
                )
            compaction_initial_input = tuple(initial_input)
        empty_response_count = (
            restored_loop_state.empty_response_count if restored_loop_state else 0
        )
        rejected_call_signatures = set(
            restored_loop_state.rejected_call_signatures if restored_loop_state else ()
        )
        editing_answer = False
        citation_revision = restored_loop_state.citation_revision if restored_loop_state else None
        citation_revision_count = restored_loop_state.citation_revision_count if restored_loop_state else 0
        consumed_input_ordinal = (
            restored_loop_state.consumed_input_ordinal
            if restored_loop_state is not None
            else 0
        )
        final_response_identity: dict[str, Any] | None = None

        def plugin_hints(items: Iterable[Mapping[str, Any]]) -> list[ModelResponseItem]:
            return [
                response_item_from_message(
                    role="developer", content=hint, run_id=rollout_scope
                )
                for hint in selected_plugin_instructions(
                    items,
                    snapshot=self._execution_snapshot,
                    actor=turn_runtime_metadata.get("actor"),
                )
            ]

        evidence_review = (
            self._evidence_review
            if isinstance(self._evidence_review, TurnEvidenceReview) else None
        )
        if evidence_review and restored_loop_state:
            evidence_review.request_evidence_offset = (
                restored_loop_state.request_evidence_offset
            )

        published_fields = (
            restored_loop_state.published_fields if restored_loop_state else ()
        )

        def can_publish_metrics() -> bool:
            return (
                evidence_review is not None
                and self._execution_snapshot.request.mode in (None, "chat")
                and self._execution_snapshot.request.automation_id is None
                and not citation_revision
                and not (
                    block_final_until_planning_complete
                    and planning_gate_binding() is None
                )
            )

        async def _drain_pending_turn_input(
            *,
            provider_turn: int,
        ) -> list[ModelResponseItem]:
            nonlocal empty_response_count, published_fields
            nonlocal consumed_input_ordinal, citation_revision_count, citation_revision
            if pending_input_source is None:
                return []
            accepted = await pending_input_source()
            accepted_items: list[ModelResponseItem] = []
            for pending in accepted:
                content = provider_message_content_from_chat_input(
                    pending.input, fallback_text=""
                )
                if not content:
                    raise ValueError(
                        "accepted steer input has no provider-visible content"
                    )
                accepted_items.append(
                    response_item_from_message(
                        role="user",
                        content=content,
                        run_id=rollout_scope,
                        client_user_message_id=pending.client_user_message_id,
                        item_id=pending.item_id,
                        provider_turn=provider_turn,
                    )
                )
                accepted_items.extend(plugin_hints(pending.input))
                if pending.ordinal is not None:
                    consumed_input_ordinal = max(
                        consumed_input_ordinal or 0, pending.ordinal
                    )
            if accepted_items:
                published_fields = ()
                if evidence_review:
                    evidence_review.request_evidence_offset = (
                        evidence_review.run.evidence_count
                    )
                citation_revision_count = 0
                citation_revision = None
                empty_response_count = 0
                rejected_call_signatures.clear()
            return accepted_items

        def _loop_state_payload(*, next_turn_index: int) -> ResponsesLoopState:
            return ResponsesLoopState.create(
                accumulated_usage=dict(accumulated_usage),
                executed_tool_call_count=executed_tool_call_count,
                turn_index=next_turn_index,
                compaction_count=compaction_count,
                first_compaction_window_id=first_compaction_window_id,
                current_compaction_window_id=current_compaction_window_id,
                compaction_initial_input=compaction_initial_input,
                compaction_prefill=compaction_prefill,
                resolved_max_tool_calls=resolved_max_tool_calls,
                response_items=tuple(rollout_response_items),
                empty_response_count=empty_response_count,
                published_fields=published_fields,
                request_evidence_offset=(
                    evidence_review.request_evidence_offset if evidence_review else 0
                ),
                citation_revision_count=citation_revision_count,
                citation_revision=citation_revision,
                rejected_call_signatures=tuple(sorted(rejected_call_signatures)),
                visible_evidence_ids=tuple(sorted(visible_evidence_ids)),
                consumed_input_ordinal=consumed_input_ordinal,
            )

        def _reset_recorded_item_ids() -> None:
            recorded_message_item_ids.clear()
            recorded_call_ids.clear()
            recorded_output_call_ids.clear()
            recorded_web_search_item_ids.clear()
            recorded_reasoning_item_ids.clear()
            for item in rollout_response_items:
                if isinstance(item, ModelResponseItem) and item.item_id is not None:
                    recorded_message_item_ids.add(item.item_id)
                elif isinstance(item, ModelFunctionCallItem):
                    recorded_call_ids.add(item.call_id)
                elif isinstance(item, ModelFunctionCallOutputItem):
                    recorded_output_call_ids.add(item.call_id)
                elif isinstance(item, ModelWebSearchCallItem):
                    recorded_web_search_item_ids.add(item.item_id)
                elif isinstance(item, ModelReasoningItem):
                    recorded_reasoning_item_ids.add(item.item_id)

        def _record_visible_evidence(provider_input: Collection[object]) -> None:
            if self._attribution_snapshot_provider is not None:
                visible_evidence_ids.update(
                    evidence_ids_referenced_by_provider_input(
                        self._attribution_snapshot_provider(), provider_input
                    )
                )

        _record_visible_evidence(
            current_input if isinstance(current_input, list) else [current_input]
        )

        # Track the admitted prefix and the suffix recorded with user identities.
        input_count = len(current_input) if isinstance(current_input, list) else 1
        current_input_ownership = (
            input_count if current_previous_response_id is None else 0,
            0,
        )
        initial_hint_input = []
        if restored_loop_state is None and current_previous_response_id is None:
            initial_items = turn_runtime_metadata.get("input_items") or (
                {
                    "type": "text",
                    "text": turn_runtime_metadata.get("original_query", ""),
                },
            )
            hints = plugin_hints(initial_items)
            if hints:
                rollout_response_items.extend(hints)
                initial_hint_input = provider_input_from_response_items(hints)
                current_input = [
                    *_provider_input_items(current_input),
                    *initial_hint_input,
                ]
                current_input_ownership = (input_count, len(hints))
        if compaction_prefill is None:
            compaction_prefill = CompactionPrefill(
                source="estimated",
                input_tokens=estimate_provider_input_budget(
                    (*compaction_initial_input, *initial_hint_input),
                    request_overhead=self.request_overhead(
                        text=text, tool_choice=tool_choice
                    ),
                ).estimated_tokens,
            )
        last_compacted_turn = turn_index if input_kind == "compacted_history" else None

        async def _commit_frontier(
            *,
            next_input: list[dict[str, Any]],
            completed: ResponseCompleted | None,
            next_turn_index: int,
            allow_compaction: bool = True,
            accepted_input: Sequence[ModelResponseItem] = (),
            accept_response: bool = True,
            resuming: bool = False,
            replayed_input_count: int = 0,
            rejection: Exception | None = None,
        ) -> tuple[
            list[dict[str, Any]],
            str | None,
            dict[str, Any] | None,
        ]:
            """Persist a complete tool frontier before the next provider call."""

            nonlocal compaction_count, compaction_initial_input
            nonlocal compaction_prefill, rollout_response_items
            nonlocal first_compaction_window_id, current_compaction_window_id
            nonlocal frontier_index, current_input_ownership, last_compacted_turn
            # A text editor response cannot replace the conversation that owns
            # the executed calls, even when a new user message arrives mid-edit.
            if editing_answer and completed is not None:
                accept_response = False
            # Commit each accepted message once with its original identity.
            # Its wire projection is only the pending suffix of this frontier.
            rollout_response_items.extend(accepted_input)
            next_input = [
                *next_input,
                *provider_input_from_response_items(
                    accepted_input,
                    provider=self._execution_snapshot.request.provider
                    or (metadata or {}).get("provider"),
                ),
            ]
            _record_visible_evidence(next_input)
            previous_response_id = (
                completed.response_id
                if accept_response and completed is not None
                else current_previous_response_id
            )
            continuation_source = (
                completed.continuation_state
                if accept_response and completed is not None
                else current_continuation_state
            )
            continuation = (
                dict(continuation_source)
                if isinstance(continuation_source, Mapping)
                else None
            )
            raw_reported_prompt_tokens = (
                completed.usage.get("input_tokens") if completed else None
            )
            has_reported_prompt_tokens = (
                completed is not None
                and completed.usage_reported
                and isinstance(raw_reported_prompt_tokens, int)
                and not isinstance(raw_reported_prompt_tokens, bool)
            )
            reported_prompt_tokens = _nonnegative_int(
                raw_reported_prompt_tokens,
                default=0,
            )
            reported_output_tokens = _nonnegative_int(
                completed.usage.get("output_tokens") if completed else None,
                default=0,
            )
            server_active_context_tokens = (
                completed.active_context_tokens
                if completed is not None
                and isinstance(completed.active_context_tokens, int)
                and not isinstance(completed.active_context_tokens, bool)
                else reported_prompt_tokens + reported_output_tokens
            )
            next_request_overhead = self.request_overhead(
                text=text, tool_choice=tool_choice
            )
            reported_active_context_tokens = (
                max(
                    0,
                    server_active_context_tokens
                    + next_request_overhead.estimated_tokens
                    - request_overhead.estimated_tokens,
                )
                + estimate_provider_input_budget(next_input).estimated_tokens
                if has_reported_prompt_tokens and accept_response
                else None
            )
            if has_reported_prompt_tokens and (
                compaction_prefill is None
                or compaction_prefill.source != "server_observed"
            ):
                # Codex's BodyAfterPrefix scope replaces the estimated window
                # prefill with the first server-observed request input.
                compaction_prefill = CompactionPrefill(
                    source="server_observed",
                    input_tokens=reported_prompt_tokens,
                )
            replayed_count, recorded_count = (
                current_input_ownership
                if rejection is not None
                else (replayed_input_count, len(accepted_input))
            )
            state = IntentFrontierState(
                frontier_index=frontier_index + 1,
                provider_model=active_model,
                previous_response_id=previous_response_id,
                continuation_state=continuation,
                next_input=[dict(item) for item in next_input],
                loop_state=_loop_state_payload(
                    next_turn_index=next_turn_index,
                ),
                tool_snapshot_id=self._execution_snapshot.snapshot_id,
                resume_contract_id=(self._execution_snapshot.resume_contract_id),
                tool_pool_request=tool_pool_request_payload(
                    self._execution_snapshot.request
                ),
                active_context_tokens=reported_active_context_tokens,
                recorded_next_input_count=recorded_count,
                replayed_next_input_count=replayed_count,
                provider_rejected=rejection is not None,
                request_overhead=next_request_overhead,
            )
            if frontier_compactor is not None and allow_compaction:
                compacted = await frontier_compactor(state)
                if compacted is not None:
                    last_compacted_turn = next_turn_index
                    compaction_count += 1
                    capsule = compacted.checkpoint.capsule
                    if capsule is not None:
                        first_compaction_window_id = capsule.first_window_id
                        current_compaction_window_id = capsule.window_id
                    rollout_response_items = [
                        validate_response_item(item)
                        for item in compacted.response_items
                    ]
                    _reset_recorded_item_ids()
                    next_input = [dict(item) for item in compacted.next_input]
                    previous_response_id = None
                    continuation = None
                    compaction_initial_input = ()
                    compaction_prefill = CompactionPrefill(
                        source="estimated",
                        input_tokens=compacted.prefill_input_tokens,
                    )
                    state = IntentFrontierState(
                        frontier_index=state.frontier_index,
                        provider_model=active_model,
                        previous_response_id=None,
                        continuation_state=None,
                        next_input=next_input,
                        loop_state=_loop_state_payload(
                            next_turn_index=next_turn_index,
                        ),
                        tool_snapshot_id=self._execution_snapshot.snapshot_id,
                        resume_contract_id=(
                            self._execution_snapshot.resume_contract_id
                        ),
                        tool_pool_request=tool_pool_request_payload(
                            self._execution_snapshot.request
                        ),
                        active_context_tokens=None,
                        compacted=True,
                        replayed_next_input_count=len(next_input),
                        compaction_checkpoint=compacted.checkpoint,
                        request_overhead=self.request_overhead(
                            text=text, tool_choice=tool_choice
                        ),
                    )
            if rejection is not None and not state.compacted:
                raise rejection
            current_input_ownership = (
                state.replayed_next_input_count,
                state.recorded_next_input_count,
            )
            if not resuming or state.compacted:
                if frontier_checkpoint_sink is not None:
                    await frontier_checkpoint_sink(state)
                frontier_index = state.frontier_index
            return next_input, previous_response_id, continuation

        async def _recover_no_provider_output(
            completed: ResponseCompleted | None, *, reject_response: bool = False
        ) -> None:
            nonlocal empty_response_count
            nonlocal \
                current_input, \
                current_previous_response_id, \
                current_continuation_state, \
                turn_index
            empty_response_count += 1
            rejected_call_signatures.clear()
            reject_response = reject_response or editing_answer
            # Retry from committed work. Replace the recovery instruction, even
            # if a previous attempt and a user steer share the pending input.
            source = "runtime_provider_output_recovery"
            pending = _provider_input_items(current_input) if reject_response else []
            next_input = [
                item for item in pending
                if not is_contextual_user_message(item, expected_source=source)
            ]
            next_input.append(
                contextual_user_message(
                    source=source,
                    content=(
                        "Return the requested edits."
                        if editing_answer else
                        "Use the existing receipts for completed work. Call a tool "
                        "only for an outstanding action. Otherwise submit the answer "
                        "in the required format, including any pending approvals."
                    ),
                )
            )
            steered_input = await _drain_pending_turn_input(
                provider_turn=turn_index + 1
            )
            (
                current_input,
                current_previous_response_id,
                current_continuation_state,
            ) = await _commit_frontier(
                next_input=next_input,
                completed=completed,
                next_turn_index=turn_index + 1,
                accepted_input=steered_input,
                accept_response=not reject_response,
                # The retry owns the same pending input as the previous request.
                # Compact only after it has an accepted response frontier.
                allow_compaction=not reject_response,
            )
            turn_index += 1

        replayed_input_count = input_count if input_kind != "request" else 0
        if self._evidence_review and restored_loop_state and recorded_web_search_item_ids:
            await self._evidence_review.admit(tuple(item.model_dump(mode="json", exclude_none=True)
                for item in rollout_response_items if isinstance(item, (ModelWebSearchCallItem, ModelResponseItem))))

        if restored_loop_state is not None:
            for event in restored_tool_results:
                if frontier_guard is not None:
                    await frontier_guard()
                yield _runtime_event_from_scheduler(event)
            compacted_receipts = [
                {
                    "tool_name": event.tool_name,
                    "output": project_tool_model_output(
                        event.outcome.canonical_payload(), event.tool_def
                    ),
                }
                for event in restored_tool_results
                if event.call_id not in recorded_output_call_ids
            ]
            if compacted_receipts:
                current_input = [
                    *_provider_input_items(current_input),
                    contextual_user_message(
                        source="runtime_completed_proposals",
                        content=(
                            "These proposals were already prepared in this run. "
                            "Their tool calls were removed from model history by "
                            "compaction. Continue from these recorded results:\n"
                            + json.dumps(compacted_receipts, ensure_ascii=False)
                        ),
                    ),
                ]

        if restored_loop_state is not None:
            if frontier_guard is not None:
                await frontier_guard()
            restored_input = await _drain_pending_turn_input(provider_turn=turn_index)
            if restored_input or compacted_receipts:
                last_compacted_turn = None
            # Re-admit the restored request through the same budget owner before
            # dispatch. The saved full replacement is distinct from a pending
            # continuation suffix; neither is reconstructed by text matching.
            (
                current_input,
                current_previous_response_id,
                current_continuation_state,
            ) = await _commit_frontier(
                completed=None,
                next_input=_provider_input_items(current_input),
                next_turn_index=turn_index,
                accepted_input=restored_input,
                accept_response=False,
                resuming=True,
                replayed_input_count=replayed_input_count,
                allow_compaction=self._tool_runtime_state.final_answer_markdown is None
                and not published_fields,
            )
        elif recovering_admission:
            # An admission checkpoint may precede the first saved frontier.
            # Its committed inbox inputs still precede the recovered first call.
            accepted = await _drain_pending_turn_input(provider_turn=turn_index)
            rollout_response_items.extend(accepted)
            current_input_ownership = (
                input_count,
                current_input_ownership[1] + len(accepted),
            )
            current_input = [
                *_provider_input_items(current_input),
                *provider_input_from_response_items(accepted),
            ]

        while True:
            final_body = self._tool_runtime_state.final_answer_markdown
            if published_fields:
                if (
                    not final_body
                    and current_previous_response_id
                    and can_publish_metrics()
                ):
                    final_body = (
                        evidence_review.selected_answer(published_fields) or None
                    )
                published_fields = ()
            stalled = (
                empty_response_count > 0
                and empty_response_count >= self._progress_policy.max_empty_responses
            )
            # A repeated invalid call gets one answer-only turn. An empty
            # response to that turn exhausts the existing recovery budget.
            exhausted_repairs = stalled and bool(rejected_call_signatures)
            if (stalled and not exhausted_repairs) or (
                turn_index >= self._progress_policy.max_provider_turns
            ):
                # A stalled citation editor cannot discard the draft it was editing.
                if not final_body and citation_revision:
                    final_body = citation_revision.draft
                    if evidence_review:
                        final_body = (await evidence_review.review(
                            final_body, {}, allow_revision=False,
                            visible_evidence_ids=visible_evidence_ids,
                        )).markdown
                if not final_body or not current_previous_response_id:
                    if stalled:
                        raise RuntimeError(
                            "Provider repeatedly returned no complete action or answer"
                        )
                    raise RuntimeError(
                        "Unable to complete this request within "
                        "the provider turn budget."
                    )
            context_items = current_input if isinstance(current_input, list) else _provider_input_items(current_input)
            review_index = next((
                i for i in reversed(range(len(context_items)))
                if is_contextual_user_message(context_items[i], expected_source="citation_review_draft")
            ), None) if citation_revision_count else None
            editing_answer = review_index is not None
            if editing_answer and citation_revision is None and final_body is None:
                # Suspended whole-draft reviews predate durable claim ranges.
                packet = context_items[review_index]["content"]
                original = json.loads(packet.rsplit("\n", 2)[-2])["draft"]
                review = await self._evidence_review.review(
                    original, {}, allow_revision=True, visible_evidence_ids=visible_evidence_ids
                ) if self._evidence_review else None
                if review and review.revision:
                    citation_revision = review.revision
                    current_input = list(context_items)
                    current_input[review_index] = contextual_user_message(
                        source="citation_review_draft", content=review.feedback
                    )
                elif review and review.action == "select_result":
                    current_input = list(context_items)
                    current_input[review_index] = contextual_user_message(
                        source="answer_completion", content=review.feedback
                    )
                    editing_answer = False
                else:
                    final_body = review.markdown if review else original
            if final_body is not None:
                if current_previous_response_id is None:
                    raise RuntimeError(
                        "Server-owned finalization requires a committed tool frontier"
                    )
                final_item_id = f"{rollout_scope}:assistant:{turn_index}:0"
                yield RuntimeAssistantMessageStart(
                    item_id=final_item_id,
                    phase="final_answer",
                    output_index=0,
                )
                yield RuntimeAssistantMessageDelta(
                    item_id=final_item_id,
                    phase="final_answer",
                    text=final_body,
                    output_index=0,
                )
                yield RuntimeTextDelta(text=final_body)
                yield RuntimeCompleted(
                    response_id=current_previous_response_id,
                    usage=accumulated_usage,
                    suggested_actions=(
                        citation_revision.suggested_actions if citation_revision else ()
                    ),
                    response_items=tuple(rollout_response_items),
                    final_response_identity={
                        "response_id": current_previous_response_id,
                        "item_id": final_item_id,
                        "output_index": 0,
                        "provider_turn": turn_index,
                        "phase": "final_answer",
                    },
                )
                return
            final_response_identity = None
            if (
                editing_answer
                and self._evidence_review
                and self._evidence_review.start_checking
            ):
                self._evidence_review.start_checking()
            # Continuation transports already retain the initial instructions;
            # do not duplicate them when extending an existing response chain.
            turn_instructions = (
                instructions if current_previous_response_id is None else None
            )

            resolved_tools = (
                None if exhausted_repairs or editing_answer else self._resolved_tools()
            )
            request_overhead = estimate_provider_request_overhead(
                resolved_tools, text, tool_choice=tool_choice
            )
            caller_disabled_tools = (
                isinstance(tool_choice, str) and tool_choice.strip().lower() == "none"
            )
            execution_allowed = bool(resolved_tools) and not caller_disabled_tools
            resolved_tool_choice = tool_choice if execution_allowed else "none"
            request_max_tool_calls = (
                resolved_max_tool_calls if execution_allowed else None
            )
            resolved_parallel_tool_calls = (
                (
                    parallel_tool_calls
                    if parallel_tool_calls is not None
                    else (True if resolved_tools else None)
                )
                if execution_allowed
                else None
            )
            tool_execution_max_concurrency = (
                1
                if resolved_parallel_tool_calls is False
                else self._scheduler_max_concurrency
            )
            request_max_output_tokens = max_output_tokens
            request_provider = self._execution_snapshot.request.provider or (
                (metadata or {}).get("provider")
            )
            terminal_control_integrity_enabled = (
                isinstance(request_provider, str)
                and request_provider.strip().lower() == "deepseek"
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

            expects_structured_answer = bool(
                not editing_answer and text and text.get("format", {}).get("name") == "vestry_answer"
            )
            unphased_stream_is_final = not execution_allowed and not expects_structured_answer
            advertised_tool_types = _advertised_wire_tool_types(
                self._execution_snapshot
            )
            advertised_function_or_custom = bool(
                advertised_tool_types.intersection({"function", "custom"})
            )
            advertised_native_web_search = bool(
                advertised_tool_types.intersection(
                    {"web_search", "deepseek_web_search"}
                )
            )
            provider_metadata = dict(metadata or {})
            request_extra_body = extra_body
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
            if text is not None:
                create_kwargs["text"] = text
            if current_continuation_state is not None:
                create_kwargs["continuation_state"] = current_continuation_state
            tool_schema_count = len(resolved_tools) if resolved_tools else 0
            tool_schema_bytes = resolved_tools.schema_bytes if resolved_tools else 0
            reasoning_efforts = _reasoning_window_efforts(
                provider=request_provider,
                reasoning=reasoning,
                extra_body=request_extra_body,
            )
            reasoning_window_id = (
                f"{rollout_scope}:reasoning:{turn_index}:{uuid.uuid4().hex}"
            )
            # Citation edits belong to the open verification activity.
            publish_reasoning = not editing_answer
            reasoning_window_started = (
                publish_reasoning and reasoning_efforts is not None
            )
            reasoning_chunk_seq = 0
            reasoning_tokens = 0
            provider_started_at = time.perf_counter()
            if publish_reasoning and reasoning_efforts is not None:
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
            early_reads: dict[str, asyncio.Task[Any]] = {}
            early_read_prefix_open = True
            early_read_slots = asyncio.Semaphore(tool_execution_max_concurrency)

            async def discard_early_reads(
                pending: dict[str, asyncio.Task[Any]] = early_reads,
            ) -> None:
                tasks = tuple(pending.values())
                for task in tasks:
                    if not task.done():
                        task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                _owned_read_tasks.difference_update(tasks)
                pending.clear()

            turn_result: ScheduledTurnResult | None = None
            completed_turn_results: list[ScheduledTurnResult] = []
            # One state object owns each provider assistant item. Explicit
            # phases are immutable once resolved. Phase-less text streams as
            # provisional until the actual turn shape is known (tool call =>
            # commentary, otherwise final). UI preview, verifier draft and final
            # identity are all projected from this same state.
            assistant_items: dict[str, _AssistantItemState] = {}
            selected_final_item: _AssistantItemState | None = None
            final_candidate_item_id: str | None = None
            active_web_searches: dict[str, ResponseWebSearchActivity] = {}
            native_search_spans: dict[str, Span] = {}
            terminal_web_searches: dict[str, ResponseWebSearchActivity] = {}
            last_completed: ResponseCompleted | None = None

            def _assistant_item(
                *,
                item_id: str,
                output_index: int,
                phase: Literal["commentary", "final_answer"] | None,
                _items: dict[str, _AssistantItemState] = assistant_items,
                _integrity_enabled: bool = terminal_control_integrity_enabled,
            ) -> _AssistantItemState:
                state = _items.get(item_id)
                if state is None:
                    state = _AssistantItemState(
                        item_id=item_id,
                        output_index=output_index,
                        phase=phase,
                        control_integrity_enabled=_integrity_enabled,
                        structured_answer=expects_structured_answer,
                    )
                    _items[item_id] = state
                    return state
                if state.output_index != output_index:
                    raise RuntimeError(
                        "Provider changed assistant-message output_index within "
                        "one item lifecycle"
                    )
                if phase is not None:
                    if state.phase is None:
                        if phase == "commentary":
                            # A provisional prose item may be sealed as commentary
                            # immediately before a sibling structured submission.
                            # Resolve it against the response's actual work boundary.
                            state.pending_commentary = True
                        else:
                            state.phase = phase
                    elif state.phase != phase:
                        raise RuntimeError(
                            "Provider changed assistant-message phase within one "
                            "item lifecycle"
                        )
                return state

            def _publish_assistant_item(
                state: _AssistantItemState,
                *,
                phase: Literal["commentary", "final_answer"] | None,
            ) -> tuple[
                RuntimeAssistantMessageStart | RuntimeAssistantMessageDelta,
                ...,
            ]:
                if state.phase is None:
                    state.phase = phase
                elif state.phase != phase:
                    raise RuntimeError(
                        "Assistant item cannot be reclassified after its phase "
                        "is resolved"
                    )
                if editing_answer or state.published or state.retracted or state.control_artifact:
                    return ()
                if phase is None and not state.has_visible_content:
                    return ()
                state.published = True
                events: list[
                    RuntimeAssistantMessageStart | RuntimeAssistantMessageDelta
                ] = [
                    RuntimeAssistantMessageStart(
                        item_id=state.item_id,
                        phase=phase,
                        output_index=state.output_index,
                    )
                ]
                # Once an unpublished item's phase is resolved, its buffered
                # prefix is already available. Publish it atomically rather
                # than replaying token boundaries (e.g. a bare Markdown '##')
                # as a burst of artificial stream updates. Subsequent live
                # deltas still pass through _append_assistant_delta unchanged.
                if state.text:
                    events.append(
                        RuntimeAssistantMessageDelta(
                            item_id=state.item_id,
                            phase=phase,
                            text=state.text,
                            output_index=state.output_index,
                        )
                    )
                return tuple(events)

            def _append_assistant_delta(
                state: _AssistantItemState,
                text: str,
                *,
                final: bool = False,
            ) -> RuntimeAssistantMessageDelta | None:
                if state.completed:
                    raise RuntimeError(
                        "Provider emitted assistant text after completing the item"
                    )
                text = state.append(text, final=final)
                if (
                    not state.published
                    or state.retracted
                    or state.control_artifact
                    or not text
                ):
                    return None
                return RuntimeAssistantMessageDelta(
                    item_id=state.item_id,
                    phase=state.phase,
                    text=text,
                    output_index=state.output_index,
                )

            def _reconcile_assistant_text(
                state: _AssistantItemState,
                authoritative_text: str,
            ) -> RuntimeAssistantMessageDelta | None:
                streamed_text = state.raw_text
                if not authoritative_text.startswith(streamed_text):
                    raise RuntimeError(
                        "Provider assistant-message completion diverged from its "
                        "streamed text"
                    )
                return _append_assistant_delta(
                    state,
                    authoritative_text[len(streamed_text) :],
                    final=True,
                )

            def _complete_commentary_item(
                state: _AssistantItemState,
            ) -> RuntimeAssistantMessage | None:
                if state.completion_published or not state.published or state.retracted:
                    return None
                if not state.completed:
                    state.append("", final=True)
                if state.phase != "commentary":
                    return None
                state.completion_published = True
                return RuntimeAssistantMessage(
                    item_id=state.item_id,
                    phase="commentary",
                    text=state.text,
                    output_index=state.output_index,
                )

            def _work_boundary(state: _AssistantItemState):
                """Resolve provisional text when executable work actually arrives."""
                if state.retracted or not state.raw_text.strip():
                    return
                if state.phase is None:
                    yield from _publish_assistant_item(state, phase="commentary")
                    ordered_rollout.note_commentary(provider_turn=turn_index, text=state.text)
                elif state.phase == "final_answer" and state.published:
                    state.retracted = True
                    yield RuntimeAssistantMessage(
                        item_id=state.item_id, output_index=state.output_index,
                        phase=state.phase, text=state.text, status="retracted",
                    )

            def _register_final_candidate(
                state: _AssistantItemState,
            ) -> str | None:
                nonlocal final_candidate_item_id
                if not state.has_visible_content:
                    return None
                if final_candidate_item_id is None:
                    final_candidate_item_id = state.item_id
                    return None
                if final_candidate_item_id == state.item_id:
                    return None
                return "Provider emitted multiple final assistant items in one turn"

            def _runtime_web_search(
                activity: ResponseWebSearchActivity,
                *,
                status: Literal["started", "completed", "failed"] | None = None,
                error: str | None = None,
                _provider_turn: int = turn_index,
                _native_spans: dict[str, Span] = native_search_spans,
            ) -> RuntimeWebSearchActivity:
                terminal_status = status or activity.status
                span = _native_spans.get(activity.item_id)
                if span is None:
                    span = sentry_sdk.start_span(
                        op="gen_ai.execute_tool", name="execute_tool web_search"
                    )
                    for key, value in {
                        "gen_ai.operation.name": "execute_tool",
                        "gen_ai.tool.name": "web_search",
                        "gen_ai.tool.call.id": activity.item_id,
                        "call_id": activity.item_id,
                        "provider_turn": _provider_turn,
                        "tool.source": "provider_native",
                        "gen_ai.agent.name": "Vestry",
                    }.items():
                        span.set_data(key, value)
                    _native_spans[activity.item_id] = span
                if terminal_status != "started":
                    failed = terminal_status == "failed"
                    span.set_status("internal_error" if failed else "ok")
                    span.set_data("tool.outcome", terminal_status)
                    if failed:
                        span.set_data("error.type", "native_web_search_failed")
                    with sentry_sdk.new_scope() as scope:
                        scope.span = span
                        log = logger.error if failed else logger.info
                        log(
                            "tool_invocation_completed",
                            tool_name="web_search",
                            call_id=activity.item_id,
                            provider_turn=_provider_turn,
                            stage="native_tool_execution",
                            kind=terminal_status,
                            error_code="native_web_search_failed" if failed else None,
                            error_message=(
                                error if error is not None else activity.error
                            ),
                        )
                    span.finish()
                    _native_spans.pop(activity.item_id, None)
                return RuntimeWebSearchActivity(
                    provider_item_id=activity.item_id,
                    provider_turn=_provider_turn,
                    status=status or activity.status,
                    output_index=activity.output_index,
                    action=activity.action,
                    sources=activity.sources,
                    error=error if error is not None else activity.error,
                )

            def _web_search_action_payload(
                activity: ResponseWebSearchActivity,
            ) -> dict[str, object]:
                action = activity.action
                payload: dict[str, object] = {
                    "type": action.kind if action is not None else "other"
                }
                if action is not None:
                    if action.query is not None:
                        payload["query"] = action.query
                    if action.queries:
                        payload["queries"] = list(action.queries)
                    if action.url is not None:
                        payload["url"] = action.url
                    if action.pattern is not None:
                        payload["pattern"] = action.pattern
                if activity.sources:
                    payload["sources"] = [
                        {
                            key: value
                            for key, value in (
                                ("url", source.url),
                                ("title", source.title),
                                ("snippet", source.snippet),
                                ("published_at", source.published_at),
                                ("source", source.source),
                            )
                            if value is not None
                        }
                        for source in activity.sources
                    ]
                return payload

            def _record_terminal_web_search_items(
                *,
                response_id: str,
                _terminal_searches: dict[
                    str, ResponseWebSearchActivity
                ] = terminal_web_searches,
                _provider_turn: int = turn_index,
            ) -> None:
                for activity in sorted(
                    _terminal_searches.values(),
                    key=lambda candidate: (
                        candidate.output_index is None,
                        candidate.output_index or 0,
                        candidate.item_id,
                    ),
                ):
                    if activity.item_id in recorded_web_search_item_ids:
                        continue
                    rollout_response_items.append(
                        response_item_from_web_search_call(
                            item_id=activity.item_id,
                            status=(
                                "completed"
                                if activity.status == "completed"
                                else "failed"
                            ),
                            action=_web_search_action_payload(activity),
                            **native_item_fields(
                                "web_search_call",
                                item_id=activity.item_id,
                                output_index=activity.output_index,
                            ),
                            run_id=rollout_scope,
                            response_id=response_id,
                            output_index=activity.output_index,
                            provider_turn=_provider_turn,
                        )
                    )
                    recorded_web_search_item_ids.add(activity.item_id)

            def _attempt_failure_cleanup(
                *,
                error: str,
                _assistant_items: dict[str, _AssistantItemState] = assistant_items,
                _active_web_searches: dict[
                    str, ResponseWebSearchActivity
                ] = active_web_searches,
            ) -> tuple[RuntimeAssistantMessage | RuntimeWebSearchActivity, ...]:
                events: list[RuntimeAssistantMessage | RuntimeWebSearchActivity] = [
                    *_assistant_preview_retractions(_assistant_items)
                ]
                events.extend(
                    _runtime_web_search(
                        activity,
                        status="failed",
                        error=error,
                    )
                    for activity in _active_web_searches.values()
                )
                _active_web_searches.clear()
                return tuple(events)

            turn_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
            provider_request_kwargs = dict(create_kwargs)
            provider_request_kwargs["input"] = _provider_input_items(current_input)
            if editing_answer:
                # The frontier retains the original tool chain for conversation
                # recovery. Only the self-contained revision is sent to the editor.
                provider_request_kwargs["previous_response_id"] = None
                provider_request_kwargs.pop("continuation_state", None)
                provider_request_kwargs["text"] = citation_revision.response_format()
                provider_request_kwargs["instructions"] = (
                    "Edit citations inline in the original language. For binding_only "
                    "fields return the listed ref or an empty string to abstain. "
                    "For every other field return the full fragment. Keep supported "
                    "amounts and units by copying the matching cell's answer_token "
                    "verbatim. Leave unmatched text unchanged."
                )
            if provider_input_projector is not None:
                provider_request_kwargs["input"] = await provider_input_projector(
                    provider_request_kwargs["input"]
                )
                # Projection can introduce citations for images actually delivered to the model.
                image_text = [
                    part["text"]
                    for item in provider_request_kwargs["input"]
                    if isinstance(item.get("content"), list)
                    for part in item["content"]
                    if isinstance(part, Mapping) and part.get("type") == "input_text"
                ]
                if image_text:
                    _record_visible_evidence(image_text)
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
                        provider_span: Span | None = None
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
                            with (
                                sentry_sdk.new_scope(),
                                sentry_sdk.start_span(
                                    op="gen_ai.chat", name=f"chat {candidate_model}"
                                ) as provider_span,
                            ):
                                for key, value in {
                                    "gen_ai.operation.name": "chat",
                                    "gen_ai.agent.name": "Vestry",
                                    "gen_ai.response.streaming": True,
                                    "gen_ai.provider.name": (
                                        request_provider_for_turn or "unknown"
                                    ),
                                    "gen_ai.request.model": candidate_model,
                                    "provider_turn": provider_turn_for_turn,
                                    "retry_attempt": attempt,
                                }.items():
                                    provider_span.set_data(key, value)
                                provider_stream = await self._client.create(
                                    **request_kwargs
                                )
                                async with aclosing(
                                    coalesce_response_stream(provider_stream)
                                ) as provider_events:
                                    async for provider_item in provider_events:
                                        if isinstance(provider_item, ResponseCompleted):
                                            completed_receipt = provider_item
                                        if not provider_event_observed:
                                            if self._prompt_usage_recorder is not None:
                                                self._prompt_usage_recorder()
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
                                        await event_queue.put(
                                            ("provider", provider_item)
                                        )
                                if completed_receipt is not None:
                                    disposition = _response_terminal_disposition(
                                        completed_receipt
                                    )
                                    if disposition != "completed":
                                        raise ProviderGenerationError(
                                            completed_receipt.finish_reason
                                            or "unknown",
                                            terminal_status=disposition,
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
                                provider_span.set_status("ok")
                                provider_span.set_data(
                                    "gen_ai.response.id", completed_receipt.response_id
                                )
                                if completed_receipt.usage_reported:
                                    for source, target in {
                                        "input_tokens": "gen_ai.usage.input_tokens",
                                        "output_tokens": "gen_ai.usage.output_tokens",
                                        "cached_input_tokens": (
                                            "gen_ai.usage.cache_read.input_tokens"
                                        ),
                                        "reasoning_tokens": (
                                            "gen_ai.usage.reasoning.output_tokens"
                                        ),
                                    }.items():
                                        value = completed_receipt.usage.get(source)
                                        if value is not None:
                                            provider_span.set_data(target, value)
                            return
                        except BaseException as exc:
                            overflow = is_context_window_exceeded(exc)
                            if (
                                overflow
                                and self._on_context_window_exceeded is not None
                            ):
                                await self._on_context_window_exceeded(candidate_model)
                            error_message = str(exc) or type(exc).__name__
                            if provider_span is not None:
                                provider_span.set_data("error.type", type(exc).__name__)
                            if attempt_id is not None:
                                run_usage_registry.finish_provider_attempt(
                                    attempt_run_id_for_turn or "",
                                    attempt_id,
                                    status=(
                                        "cancelled"
                                        if isinstance(exc, asyncio.CancelledError)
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
                            # The scheduler admits only physical reads before
                            # response completion. Retries discard provisional
                            # calls; committed write receipts stay in the frontier.
                            delay = self._provider_retry_policy.delay_seconds(
                                attempt, exc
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
                                    logger.info(
                                        "responses_provider_model_fallback",
                                        run_id=latency_run_id_for_turn,
                                        provider=(
                                            request_provider_for_turn or "unknown"
                                        ),
                                        from_model=candidate_model,
                                        to_model=candidate_models[candidate_index],
                                        provider_turn=provider_turn_for_turn,
                                        error=error_message,
                                        error_type=type(exc).__name__,
                                    )
                                    continue
                                rejected = (
                                    not provider_event_observed
                                    and candidate_model == active_model
                                    and overflow
                                )
                                await event_queue.put(
                                    (
                                        "context_rejected"
                                        if rejected
                                        else "provider_failed",
                                        exc,
                                    )
                                )
                                return
                            logger.info(
                                "responses_provider_retry",
                                run_id=latency_run_id_for_turn,
                                provider=request_provider_for_turn or "unknown",
                                model=candidate_model,
                                provider_turn=provider_turn_for_turn,
                                attempt=attempt,
                                delay_seconds=delay,
                                error=error_message,
                                error_type=type(exc).__name__,
                            )
                            await event_queue.put(
                                (
                                    "provider_retry",
                                    {
                                        "attempt": attempt,
                                        "error": error_message,
                                        "delay_seconds": delay,
                                    },
                                )
                            )
                            retry_context = getattr(exc, "retry_context", None)
                            if isinstance(retry_context, str) and retry_context.strip():
                                request_kwargs["input"] = [
                                    *_provider_input_items(request_kwargs.get("input")),
                                    contextual_user_message(
                                        source="provider_retry",
                                        content=retry_context.strip(),
                                    ),
                                ]
                            await asyncio.sleep(delay)
                            retry_of_attempt_id = attempt_id
                            attempt += 1
                finally:
                    await event_queue.put(("provider_done", None))

            async def _watch_input(
                event_queue: asyncio.Queue[tuple[str, Any]] = turn_queue,
            ) -> None:
                wait_for_input = getattr(pending_input_source, "wait_for_input", None)
                if wait_for_input is not None:
                    await wait_for_input()
                    await event_queue.put(("input_pending", None))

            response_items_before_turn = len(rollout_response_items)
            provider_preempted = False
            request_rejection = None
            preempted_input: list[ModelResponseItem] = []
            input_watch_task = asyncio.create_task(_watch_input())
            provider_task = asyncio.create_task(_pump_provider())
            try:
                while True:
                    queue_kind, queue_payload = await turn_queue.get()
                    if queue_kind == "input_pending":
                        preempted_input = await _drain_pending_turn_input(
                            provider_turn=turn_index + 1,
                        )
                        if not preempted_input:
                            input_watch_task = asyncio.create_task(_watch_input())
                            continue
                        provider_preempted = True
                        break
                    if queue_kind == "provider_done":
                        break
                    if queue_kind in {
                        "provider_retry",
                        "provider_failed",
                        "context_rejected",
                    }:
                        error = (
                            str(queue_payload["error"])
                            if queue_kind == "provider_retry"
                            else str(queue_payload) or type(queue_payload).__name__
                        )
                        if queue_kind == "provider_retry" or isinstance(
                            queue_payload, asyncio.CancelledError
                        ):
                            for event in _attempt_failure_cleanup(error=error):
                                yield event
                        if reasoning_window_started:
                            cancelled = isinstance(
                                queue_payload, asyncio.CancelledError
                            )
                            finish_reason = (
                                "provider_retry"
                                if queue_kind == "provider_retry"
                                else "provider_error"
                            )
                            if cancelled:
                                finish_reason = None
                            if last_completed is not None:
                                finish_reason = last_completed.finish_reason
                            finish_status = (
                                _response_reasoning_finish_status(last_completed)
                                if last_completed
                                else "error"
                            )
                            yield RuntimeReasoningWindowCompleted(
                                window_id=reasoning_window_id,
                                provider_turn=turn_index,
                                provider_response_id=(
                                    last_completed.response_id
                                    if last_completed
                                    else None
                                ),
                                duration_ms=int(
                                    (time.perf_counter() - provider_started_at) * 1000
                                ),
                                reasoning_tokens=max(
                                    reasoning_tokens,
                                    _nonnegative_int(
                                        last_completed.usage.get("reasoning_tokens")
                                    )
                                    if last_completed
                                    else 0,
                                ),
                                finish_reason=finish_reason,
                                status="cancelled" if cancelled else finish_status,
                            )
                    if queue_kind == "provider_retry":
                        retry = cast(dict[str, Any], queue_payload)
                        yield RuntimeStreamError(
                            message=str(retry["error"]),
                            attempt=int(retry["attempt"]),
                            retry_after_ms=max(
                                0,
                                int(float(retry["delay_seconds"]) * 1000),
                            ),
                        )
                        assistant_items.clear()
                        await discard_early_reads()
                        buffered_tool_calls.clear()
                        early_read_prefix_open = True
                        active_web_searches.clear()
                        terminal_web_searches.clear()
                        selected_final_item = None
                        final_candidate_item_id = None
                        last_completed = None
                        reasoning_window_id = (
                            f"{rollout_scope}:reasoning:{turn_index}:{uuid.uuid4().hex}"
                        )
                        reasoning_window_started = (
                            publish_reasoning and reasoning_efforts is not None
                        )
                        reasoning_chunk_seq = 0
                        reasoning_tokens = 0
                        provider_started_at = time.perf_counter()
                        if publish_reasoning and reasoning_efforts is not None:
                            yield RuntimeReasoningWindowStarted(
                                window_id=reasoning_window_id,
                                provider_turn=turn_index,
                                requested_effort=reasoning_efforts[0],
                                effective_effort=reasoning_efforts[1],
                            )
                        continue
                    if queue_kind == "context_rejected":
                        if (
                            frontier_compactor is None
                            or last_compacted_turn == turn_index
                        ):
                            raise queue_payload
                        request_rejection = queue_payload
                        break
                    if queue_kind == "provider_failed":
                        raise queue_payload
                    item = queue_payload
                    if isinstance(item, ResponseWebSearchActivity):
                        if not execution_allowed or not advertised_native_web_search:
                            error = (
                                "Provider emitted native web search activity while "
                                "tool execution is disabled"
                                if not execution_allowed
                                else "Provider emitted native web search activity "
                                "without an advertised native web search capability"
                            )
                            for event in _attempt_failure_cleanup(error=error):
                                yield event
                            raise RuntimeError(error)
                        first_search_observation = (
                            item.item_id not in active_web_searches
                            and item.item_id not in terminal_web_searches
                        )
                        if first_search_observation:
                            if self._memory_external_context_recorder is not None:
                                await self._memory_external_context_recorder()
                            for state in assistant_items.values():
                                for event in _work_boundary(state):
                                    yield event
                                if state.completed:
                                    completed = _complete_commentary_item(state)
                                    if completed is not None:
                                        yield completed
                        if item.status == "started":
                            if first_search_observation:
                                active_web_searches[item.item_id] = item
                                yield _runtime_web_search(item)
                        else:
                            active_web_searches.pop(item.item_id, None)
                            if item.item_id not in terminal_web_searches:
                                terminal_web_searches[item.item_id] = item
                                yield _runtime_web_search(item)
                        continue

                    if isinstance(item, ResponseAssistantMessageStart):
                        state = _assistant_item(
                            item_id=item.item_id,
                            output_index=item.output_index,
                            phase=item.phase,
                        )
                        publish_phase = state.phase or (
                            "final_answer" if unphased_stream_is_final else None
                        )
                        # Final starts are provisional until the first accepted
                        # text delta. Delaying this one event prevents a rejected
                        # second-final/control-artifact candidate from leaving an
                        # orphan started item that would require an empty-text
                        # retraction downstream.
                        if publish_phase == "commentary":
                            for event in _publish_assistant_item(
                                state,
                                phase=publish_phase,
                            ):
                                yield event
                        continue

                    if isinstance(item, ResponseAssistantMessageDelta):
                        state = _assistant_item(
                            item_id=item.item_id,
                            output_index=item.output_index,
                            phase=item.phase,
                        )
                        publish_phase = state.phase or (
                            "final_answer" if unphased_stream_is_final else None
                        )
                        delta = _append_assistant_delta(state, item.text)
                        if state.control_artifact:
                            for event in _assistant_preview_retractions(
                                assistant_items
                            ):
                                yield event
                            state.retracted = True
                            continue
                        if publish_phase == "final_answer":
                            error = _register_final_candidate(
                                state,
                            )
                            if error is not None:
                                for event in _attempt_failure_cleanup(error=error):
                                    yield event
                                raise RuntimeError(error)
                        if state.phase == "commentary":
                            ordered_rollout.note_commentary(
                                provider_turn=turn_index,
                                text=state.last_delta,
                            )
                        if (
                            publish_phase == "commentary"
                            or state.published
                            or state.has_visible_content
                        ):
                            for event in _publish_assistant_item(
                                state,
                                phase=publish_phase,
                            ):
                                yield event
                        if delta is not None:
                            yield delta
                        continue

                    if isinstance(item, ResponseAssistantMessageDone):
                        state = _assistant_item(
                            item_id=item.item_id,
                            output_index=item.output_index,
                            phase=item.phase,
                        )
                        publish_phase = state.phase or (
                            "final_answer" if unphased_stream_is_final else None
                        )
                        if state.control_artifact:
                            continue
                        reconciled = _reconcile_assistant_text(
                            state, item.text or state.raw_text
                        )
                        if state.control_artifact:
                            for event in _assistant_preview_retractions(
                                assistant_items
                            ):
                                yield event
                            state.retracted = True
                            continue
                        if publish_phase == "final_answer":
                            error = _register_final_candidate(
                                state,
                            )
                            if error is not None:
                                for event in _attempt_failure_cleanup(error=error):
                                    yield event
                                raise RuntimeError(error)
                        if (
                            publish_phase == "commentary"
                            or state.published
                            or state.has_visible_content
                        ):
                            for event in _publish_assistant_item(
                                state,
                                phase=publish_phase,
                            ):
                                yield event
                        if reconciled is not None:
                            yield reconciled
                        state.completed = True
                        if state.phase == "commentary" and state.published:
                            ordered_rollout.note_commentary(
                                provider_turn=turn_index,
                                text=state.text,
                            )
                            state.completion_published = True
                            yield RuntimeAssistantMessage(
                                item_id=state.item_id,
                                phase="commentary",
                                text=state.text,
                                output_index=state.output_index,
                            )
                        continue

                    if isinstance(item, ResponseReasoningDelta):
                        if not publish_reasoning:
                            continue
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
                            summary_index=item.summary_index,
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
                        if not execution_allowed or not advertised_function_or_custom:
                            error = (
                                "Provider emitted a tool call while tool execution "
                                "is disabled"
                                if not execution_allowed
                                else "Provider emitted a tool call without an "
                                "advertised function or custom capability"
                            )
                            for event in _attempt_failure_cleanup(error=error):
                                yield event
                            raise RuntimeError(error)
                        if (
                            item.tool_name == "tool_search"
                            and self._memory_external_context_recorder is not None
                        ):
                            await self._memory_external_context_recorder()
                        for state in assistant_items.values():
                            for event in _work_boundary(state):
                                yield event
                        call = await self._buffer_tool_call(
                            item,
                            metadata=metadata,
                            index=len(buffered_tool_calls),
                            provider_turn=turn_index,
                            advertised_names=resolved_tools.function_names
                            if resolved_tools
                            else frozenset(),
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
                        if any(
                            prior.call_id == call.call_id
                            for prior in buffered_tool_calls
                        ):
                            raise RuntimeError(
                                "Provider emitted duplicate tool call identity"
                            )
                        if (
                            resolved_max_tool_calls is not None
                            and executed_tool_call_count + len(buffered_tool_calls) + 1
                            > resolved_max_tool_calls
                        ):
                            raise RuntimeError("Tool call limit exceeded")
                        if (
                            early_read_prefix_open
                            and not any(
                                state.control_artifact
                                for state in assistant_items.values()
                            )
                            and self._tool_scheduler.can_start_early_read(call)
                        ):
                            if frontier_guard is not None:
                                await frontier_guard()
                            task = self._tool_scheduler.start_early_read(
                                call,
                                semaphore=early_read_slots,
                                preceding=tuple(
                                    (prior, early_reads[prior.call_id])
                                    for prior in buffered_tool_calls
                                ),
                            )
                            early_reads[call.call_id] = task
                            _owned_read_tasks.add(task)
                        else:
                            # A permission/write/batch barrier preserves order for
                            # every later call, even if that later call is a read.
                            early_read_prefix_open = False
                        buffered_tool_calls.append(call)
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
            except UnexpectedAnswerToolCall as exc:
                for event in _attempt_failure_cleanup(error=str(exc)):
                    yield event
                if not editing_answer:
                    raise
                await _recover_no_provider_output(None, reject_response=True)
                continue
            except Exception as exc:
                # A malformed lifecycle can fail in the consumer after earlier
                # provisional text has already crossed the wire.
                for event in _attempt_failure_cleanup(error=str(exc)):
                    yield event
                raise
            finally:
                input_watch_task.cancel()
                if not provider_task.done():
                    provider_task.cancel()
                with suppress(asyncio.CancelledError):
                    await provider_task
                with suppress(asyncio.CancelledError):
                    await input_watch_task
            if request_rejection is not None:
                # The provider rejected admission before yielding any item. Rebuild
                # the accepted frontier, commit its replacement, then resample once.
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=_provider_input_items(current_input),
                    completed=None,
                    next_turn_index=turn_index,
                    accept_response=False,
                    rejection=request_rejection,
                )
                continue
            if provider_preempted:
                await discard_early_reads()
                for event in _attempt_failure_cleanup(
                    error="Continued with user input"
                ):
                    yield event
                if reasoning_window_started:
                    yield RuntimeReasoningWindowCompleted(
                        window_id=reasoning_window_id,
                        provider_turn=turn_index,
                        provider_response_id=(
                            last_completed.response_id if last_completed else None
                        ),
                        duration_ms=int(
                            (time.perf_counter() - provider_started_at) * 1000
                        ),
                        reasoning_tokens=reasoning_tokens,
                        finish_reason="user_input",
                        status="completed",
                    )
                # Sampling is provisional until its terminal receipt. Restore
                # the accepted frontier, retaining all prior tool results.
                rollout_response_items[:] = rollout_response_items[
                    :response_items_before_turn
                ]
                _reset_recorded_item_ids()
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=_provider_input_items(current_input),
                    completed=None,
                    next_turn_index=turn_index + 1,
                    accepted_input=preempted_input,
                    accept_response=False,
                    allow_compaction=False,
                )
                turn_index += 1
                continue
            provider_elapsed_ms = int(
                (time.perf_counter() - provider_started_at) * 1000
            )

            if last_completed is None:
                error = (
                    "Responses stream completed without terminal "
                    "ResponseCompleted event"
                )
                for event in _attempt_failure_cleanup(error=error):
                    yield event
                raise RuntimeError(error)

            reasoning_finish_status = _response_reasoning_finish_status(last_completed)

            if last_completed.usage_reported:
                reported_active_context_tokens = (
                    last_completed.active_context_tokens
                    if isinstance(last_completed.active_context_tokens, int)
                    and not isinstance(last_completed.active_context_tokens, bool)
                    else _nonnegative_int(last_completed.usage.get("input_tokens"))
                    + _nonnegative_int(last_completed.usage.get("output_tokens"))
                )
                yield RuntimeContextWindowUsage(
                    active_context_tokens=max(0, reported_active_context_tokens),
                    provider_model=active_model,
                )

            if reasoning_window_started:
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
                    status=reasoning_finish_status,
                )
            if active_web_searches:
                for activity in tuple(active_web_searches.values()):
                    failed_activity = ResponseWebSearchActivity(
                        item_id=activity.item_id,
                        status="failed",
                        output_index=activity.output_index,
                        action=activity.action,
                        sources=activity.sources,
                        error="Search lifecycle ended without a terminal status",
                    )
                    terminal_web_searches[activity.item_id] = failed_activity
                    yield _runtime_web_search(failed_activity)
                active_web_searches.clear()

            if any(state.control_artifact for state in assistant_items.values()):
                # Writes remain deferred. Discard provisional physical reads;
                # only accepted earlier frontiers belong in recovery input.
                await discard_early_reads()
                for event in _assistant_preview_retractions(assistant_items):
                    yield event
                await _recover_no_provider_output(last_completed, reject_response=True)
                continue

            for state in assistant_items.values():
                if state.phase == "commentary" or state.completed:
                    continue
                delta = _append_assistant_delta(state, "", final=True)
                if delta is not None:
                    yield delta

            # A typed final submission owns the terminal reply. Unphased sibling
            # prose has no independent work boundary and may be an earlier draft.
            submissions = last_completed.submitted_answer_item_ids
            submitted_answer = bool(submissions) if submissions is not None else any(
                state.has_visible_content and not state.retracted and (
                    state.phase == "final_answer"
                    or (state.phase is None and state.has_structured_answer)
                )
                for state in assistant_items.values()
            )
            for state in assistant_items.values():
                if buffered_tool_calls:
                    for event in _work_boundary(state):
                        yield event
                elif state.pending_commentary and not submitted_answer and not state.retracted:
                    for event in _publish_assistant_item(state, phase="commentary"):
                        yield event
                elif state.phase != "commentary" and not state.retracted and (
                    (submissions is not None and state.item_id not in submissions)
                    or (submitted_answer and state.phase is None and not state.has_structured_answer)
                ):
                    # Only a submitted answer has a public answer identity.
                    for event in _assistant_preview_retractions({state.item_id: state}):
                        yield event
                    continue
                elif state.phase is None and state.raw_text.strip() and not state.retracted:
                    for event in _publish_assistant_item(state, phase="final_answer"):
                        yield event
                if state.phase == "commentary":
                    ordered_rollout.note_commentary(provider_turn=turn_index, text=state.text)
                    completed = _complete_commentary_item(state)
                    if completed is not None:
                        yield completed
                elif state.phase == "final_answer" and not state.retracted and state.text.strip():
                    error = _register_final_candidate(state)
                    if error is not None:
                        for event in _attempt_failure_cleanup(error=error):
                            yield event
                        raise RuntimeError(error)
                    state.completed = True
                    selected_final_item = state

            native_output_by_id = {
                item["id"]: item
                for item in last_completed.provider_output
                if isinstance(item.get("id"), str)
            }
            native_output_by_call = {
                item["call_id"]: item
                for item in last_completed.provider_output
                if item.get("type") == "function_call"
                and isinstance(item.get("call_id"), str)
            }

            def native_item_fields(
                item_type: str,
                *,
                item_id: str | None = None,
                call_id: str | None = None,
                output_index: int | None = None,
                _by_id=native_output_by_id,
                _by_call=native_output_by_call,
                _output=last_completed.provider_output,
                _provider=request_provider,
            ) -> dict[str, Any]:
                native = (
                    _by_call.get(call_id)
                    if call_id is not None
                    else _by_id.get(item_id)
                )
                if (
                    native is None
                    and output_index is not None
                    and 0 <= output_index < len(_output)
                ):
                    native = _output[output_index]
                if native is None or native.get("type") != item_type or not _provider:
                    return {}
                return {"native_provider": _provider, "provider_item": dict(native)}

            if selected_final_item is not None:
                final_response_identity = {
                    "response_id": last_completed.response_id,
                    "item_id": selected_final_item.item_id,
                    "output_index": selected_final_item.output_index,
                    "provider_turn": turn_index,
                    "phase": "final_answer",
                    **native_item_fields(
                        "message",
                        item_id=selected_final_item.item_id,
                        output_index=selected_final_item.output_index,
                    ),
                }

            provider_output_items: list[
                tuple[
                    int,
                    int,
                    ModelResponseItem
                    | ModelFunctionCallItem
                    | ModelWebSearchCallItem
                    | ModelReasoningItem,
                ]
            ] = []
            for position, state in enumerate(assistant_items.values()):
                if (
                    state.phase != "commentary"
                    or not state.text.strip()
                    or state.item_id in recorded_message_item_ids
                ):
                    continue
                provider_output_items.append(
                    (
                        state.output_index,
                        position,
                        response_item_from_message(
                            role="assistant",
                            content=state.text,
                            run_id=rollout_scope,
                            response_id=last_completed.response_id,
                            phase="commentary",
                            **native_item_fields(
                                "message",
                                item_id=state.item_id,
                                output_index=state.output_index,
                            ),
                            item_id=state.item_id,
                            output_index=state.output_index,
                            provider_turn=turn_index,
                        ),
                    )
                )
            for position, activity in enumerate(terminal_web_searches.values()):
                if activity.item_id in recorded_web_search_item_ids:
                    continue
                provider_output_items.append(
                    (
                        activity.output_index
                        if activity.output_index is not None
                        else len(provider_output_items) + position,
                        len(provider_output_items) + position,
                        response_item_from_web_search_call(
                            item_id=activity.item_id,
                            status=(
                                "completed"
                                if activity.status == "completed"
                                else "failed"
                            ),
                            action=_web_search_action_payload(activity),
                            **native_item_fields(
                                "web_search_call",
                                item_id=activity.item_id,
                                output_index=activity.output_index,
                            ),
                            run_id=rollout_scope,
                            response_id=last_completed.response_id,
                            output_index=activity.output_index,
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
                            **native_item_fields(
                                "function_call",
                                call_id=call.call_id,
                                output_index=call.output_index,
                            ),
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
            if request_provider:
                for output_index, native_item in enumerate(
                    last_completed.provider_output
                ):
                    if native_item.get("type") != "reasoning":
                        continue
                    item_id = (
                        native_item.get("id")
                        or f"{last_completed.response_id}:reasoning:{output_index}"
                    )
                    if item_id in recorded_reasoning_item_ids:
                        continue
                    provider_output_items.append(
                        (
                            output_index,
                            len(provider_output_items),
                            ModelReasoningItem(
                                native_provider=request_provider,
                                provider_item=dict(native_item),
                                run_id=rollout_scope,
                                response_id=last_completed.response_id,
                                item_id=item_id,
                                output_index=output_index,
                                provider_turn=turn_index,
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
                elif isinstance(response_item, ModelFunctionCallItem):
                    recorded_call_ids.add(response_item.call_id)
                elif isinstance(response_item, ModelWebSearchCallItem):
                    recorded_web_search_item_ids.add(response_item.item_id)
                elif isinstance(response_item, ModelReasoningItem):
                    recorded_reasoning_item_ids.add(response_item.item_id)

            native_receipts = [
                item for _, _, item in provider_output_items if isinstance(item, ModelWebSearchCallItem)
            ]
            if self._evidence_review and terminal_web_searches:
                receipts = [item.model_dump(mode="json", exclude_none=True) for item in native_receipts]
                if final_response_identity:
                    receipts.append({"type": "message", "role": "assistant", "run_id": rollout_scope,
                                     **final_response_identity})
                await self._evidence_review.admit(tuple(receipts))

            logger.info(
                "responses_provider_turn_completed",
                provider=request_provider or "unknown",
                model=active_model,
                provider_turn=turn_index,
                response_id=last_completed.response_id,
                duration_ms=provider_elapsed_ms,
                tool_schema_count=tool_schema_count,
                tool_schema_bytes=tool_schema_bytes,
                requested_tool_call_count=len(buffered_tool_calls),
                commentary_present=any(
                    state.phase == "commentary" and state.text.strip()
                    for state in assistant_items.values()
                ),
                final_text_present=any(
                    state.phase == "final_answer" and state.text.strip()
                    for state in assistant_items.values()
                ),
                tool_execution_disabled=not execution_allowed,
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
                visible_call_ids = tuple(call.call_id for call in buffered_tool_calls)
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
                committed_calls = tuple(buffered_tool_calls)
                if committed_calls:
                    if frontier_guard is not None:
                        await frontier_guard()
                    if (
                        resolved_max_tool_calls is not None
                        and executed_tool_call_count + len(committed_calls)
                        > resolved_max_tool_calls
                    ):
                        raise RuntimeError("Tool call limit exceeded")
                    else:
                        executed_tool_call_count += len(committed_calls)
                        sealed_result: ScheduledTurnResult | None = None
                        async for scheduler_event in self._stream_scheduled_turn(
                            committed_calls,
                            session_id=turn_runtime_metadata.get("session_id"),
                            max_concurrency=tool_execution_max_concurrency,
                            early_reads=early_reads,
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
                        _owned_read_tasks.difference_update(early_reads.values())
                        early_reads.clear()
                        pending_tool_outputs.extend(sealed_result.pending_tool_outputs)
                        pending_permission_requests.extend(
                            sealed_result.pending_permission_requests
                        )
                        completed_turn_results.append(sealed_result)
                        turn_result = sealed_result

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
                _record_visible_evidence(prepared_output_items)
                prepared_outputs = tuple(prepared_output_items)
                pending_runtime_metadata = dict(turn_runtime_metadata)
                pending_runtime_metadata["tool_runtime_state"] = (
                    self._tool_runtime_state.to_dict()
                )
                request = self._execution_snapshot.request
                if request.automation_id is not None:
                    pending_runtime_metadata["automation_id"] = request.automation_id
                    pending_runtime_metadata["automation_enabled_tool_names"] = sorted(
                        request.enabled_tool_names
                    )
                    pending_runtime_metadata["automation_grants"] = [
                        dict(grant) for grant in request.automation_grants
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
                            tool_snapshot_id=self._execution_snapshot.snapshot_id,
                            tool_pool_request=tool_pool_request_payload(
                                self._execution_snapshot.request
                            ),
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
                            runtime_metadata={
                                **pending_runtime_metadata,
                                "pending_tool_contracts": {
                                    tool.tool_ref: tool.contract_digest
                                    for tool in self._execution_snapshot.tool_defs
                                    if tool.tool_ref
                                    in {
                                        call.tool_ref
                                        for call in (snapshot_call, *deferred_calls)
                                    }
                                },
                            },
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
                if (
                    not resolution.approved
                    and pending_call.tool_def is not None
                    and (discard := pending_call.tool_def.permissions.discard_approval)
                    is not None
                ):
                    discard(
                        dict(pending_call.arguments),
                        ToolApprovalResolutionContext(
                            actor_id=actor,
                            session_id=session_id,
                            call_id=pending_call.call_id,
                            tool_name=pending_call.effective_tool_name,
                        ),
                    )
                yield RuntimeToolPermissionResolved(
                    call_id=pending_call.call_id,
                    tool_name=pending_call.effective_tool_name,
                    decision="allow" if resolution.approved else "deny",
                    answers=resolution.answers,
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
                            actor_id=actor,
                            session_id=session_id,
                            request_arguments=dict(pending_permission["arguments"]),
                        ),
                        *deferred_calls,
                    )
                else:
                    denial = PermissionDecision.deny(
                        reason=resolved_reason,
                        rule_id="user-decision",
                    )
                    denial_output = permission_payload(
                        tool_name=pending_call.effective_tool_name,
                        decision=denial,
                    )
                    denial_outcome = ToolOutcome.permission_denied(
                        tool_name=pending_call.effective_tool_name,
                        decision=denial,
                    )
                    yield RuntimeToolEnd(
                        call_id=pending_call.call_id,
                        tool_name=pending_call.effective_tool_name,
                        is_native=False,
                        summary=denial_outcome.summary,
                        output=denial_output,
                        outcome=denial_outcome,
                        duration_ms=0,
                        item_id=pending_call.item_id,
                        output_index=pending_call.output_index,
                        provider_turn=pending_call.provider_turn,
                        tool_def=pending_call.tool_def,
                    )
                    pending_tool_outputs.append(
                        function_call_output(
                            call_id=pending_call.call_id,
                            output=denial_output,
                        )
                    )
                    calls_to_resume = deferred_calls

                active_turn_result = None
                pending_permission_requests = []
                if calls_to_resume:
                    async for scheduler_event in self._stream_scheduled_turn(
                        calls_to_resume,
                        session_id=session_id,
                        max_concurrency=tool_execution_max_concurrency,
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
                if (
                    resolution.approved
                    and pending_call.effective_tool_name == ASK_USER_QUESTION_TOOL_NAME
                ):
                    executed_tool_call_count = len(deferred_calls)

            native_observations = []
            if native_receipts:
                completed_reads = sum(item.status == "completed" for item in native_receipts)
                source_count = len({
                    source["url"] for item in native_receipts if item.status == "completed"
                    for source in item.action.get("sources", ()) if source.get("url")
                })
                native_observations.append(contextual_user_message(
                    source="provider_tool_results",
                    content=f"The built-in web tool completed {completed_reads} of {len(native_receipts)} "
                    f"operations and returned {source_count} distinct source URLs. Its search and page "
                    "receipts are in this conversation. Use them for supported claims and continue "
                    "only the work that remains.",
                ))

            if buffered_tool_calls and pending_tool_outputs:
                rejected = _rejected_call_signatures(
                    buffered_tool_calls, completed_turn_results
                )
                if rejected:
                    empty_response_count = (
                        empty_response_count + 1
                        if rejected <= rejected_call_signatures
                        else 0
                    )
                    rejected_call_signatures.update(rejected)
                else:
                    empty_response_count = 0
                    rejected_call_signatures.clear()
                record_tool_output_items(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                    response_id=last_completed.response_id,
                )
                next_input = [
                    *_ordered_tool_outputs(pending_tool_outputs, calls=buffered_tool_calls),
                    *native_observations,
                ]
                next_turn_index = turn_index + 1
                steered_input = ()
                allow_compaction = False
                try:
                    steered_input = await _drain_pending_turn_input(
                        provider_turn=next_turn_index,
                    )
                    if (
                        not steered_input
                        and not native_receipts
                        and can_publish_metrics()
                    ):
                        published_fields = _publication_fields(
                            buffered_tool_calls, completed_turn_results
                        )
                    allow_compaction = (
                        self._tool_runtime_state.final_answer_markdown is None
                        and not published_fields
                    )
                finally:
                    # Finalization may await more VQL work, then fail. Persist
                    # those completed observations with this tool frontier too.
                    (
                        current_input,
                        current_previous_response_id,
                        current_continuation_state,
                    ) = await _commit_frontier(
                        next_input=next_input,
                        completed=last_completed,
                        next_turn_index=next_turn_index,
                        allow_compaction=allow_compaction,
                        accepted_input=steered_input,
                    )
                turn_index = next_turn_index
                continue

            if pending_tool_outputs or (native_receipts and selected_final_item is None):
                if any(item.status == "completed" for item in native_receipts):
                    empty_response_count = 0
                pending_frontier = [*pending_tool_outputs, *native_observations]
                next_turn_index = turn_index + 1
                steered_input = await _drain_pending_turn_input(
                    provider_turn=next_turn_index,
                )
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=pending_frontier,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                    accepted_input=steered_input,
                )
                turn_index = next_turn_index
                continue

            if (
                block_final_until_planning_complete
                and planning_gate_binding is not None
                and planning_gate_binding() is None
            ):
                for retraction in _assistant_preview_retractions(assistant_items):
                    yield retraction
                next_turn_index = turn_index + 1
                next_input = [
                    contextual_user_message(
                        source="runtime_financial_mission_planning_gate",
                        content=(
                            "The selected Financial Mission is not attached yet. Call "
                            "financial_mission_query with action=by_session; if no "
                            "matching Mission is attached, "
                            "create the complete Mission graph with "
                            "financial_mission_manage. After the Mission result "
                            "commits, "
                            "continue the user's analysis in this same turn."
                        ),
                    )
                ]
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=next_input,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                )
                turn_index = next_turn_index
                continue

            if selected_final_item is None:
                # No action, native receipt or submission reached this boundary.
                # Keep the last committed inputs, not a rejected assistant draft.
                await _recover_no_provider_output(
                    last_completed, reject_response=submissions is not None
                )
                continue

            next_turn_index = turn_index + 1
            steered_input = await _drain_pending_turn_input(
                provider_turn=next_turn_index,
            )
            if steered_input:
                for retraction in _assistant_preview_retractions(assistant_items):
                    yield retraction
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=[],
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                    accepted_input=steered_input,
                )
                turn_index = next_turn_index
                continue

            # Validate the provider's native response once it is complete. Only the
            # markdown field streamed above; action metadata never enters prose.
            actions = ()
            final_text = selected_final_item.text
            if editing_answer and citation_revision is not None:
                try:
                    edits = decode_answer_json(selected_final_item.raw_text)
                except json.JSONDecodeError:
                    edits = None
                final_text = citation_revision.apply(edits)
                actions = citation_revision.suggested_actions
            elif submissions is not None or selected_final_item.has_structured_answer:
                try:
                    answer = ModelAnswer.model_validate(
                        decode_answer_json(selected_final_item.raw_text)
                    )
                except (json.JSONDecodeError, ValidationError):
                    for retraction in _assistant_preview_retractions(assistant_items):
                        yield retraction
                    await _recover_no_provider_output(last_completed, reject_response=True)
                    continue
                actions = tuple(answer.suggested_actions)
            if self._evidence_review and final_response_identity:
                review = await self._evidence_review.review(
                    final_text, final_response_identity,
                    visible_evidence_ids=visible_evidence_ids,
                    allow_revision=(
                        citation_revision_count < self._progress_policy.max_citation_revisions
                        and next_turn_index < self._progress_policy.max_provider_turns
                    ),
                )
                final_text = review.markdown
                # Give the author one opportunity to finish open research. A
                # repeated advisory warning stays on the final verification graph.
                if review.action == "select_result" or (
                    review.action == "continue" and citation_revision_count == 0
                ):
                    citation_revision = None
                    citation_revision_count += 1
                    for retraction in _assistant_preview_retractions(assistant_items):
                        yield retraction
                    current_input, current_previous_response_id, current_continuation_state = await _commit_frontier(
                        next_input=[contextual_user_message(
                            source="answer_completion",
                            content=review.feedback + " Continue the original request from the results in this conversation. "
                            "Use the available tools for any remaining work. Once the requested work is "
                            "complete, submit the answer with its supporting evidence in the requested format.",
                        )],
                        completed=last_completed, next_turn_index=next_turn_index, allow_compaction=False,
                    )
                    turn_index = next_turn_index
                    continue
                if review.action == "revise" and review.revision is not None:
                    citation_revision = review.revision.model_copy(update={"suggested_actions": actions})
                    citation_revision_count += 1
                    for retraction in _assistant_preview_retractions(assistant_items):
                        yield retraction
                    turn_index += 1
                    user_message = next(
                        (item for item in reversed(rollout_response_items)
                         if isinstance(item, ModelResponseItem) and item.role == "user"),
                        None,
                    )
                    revision_input = (
                        provider_input_from_response_items((user_message,))
                        if user_message else [
                            item for item in compaction_initial_input
                            if item.get("role") == "user" and not is_contextual_user_message(item)
                        ][-1:]
                    )
                    current_input, current_previous_response_id, current_continuation_state = await _commit_frontier(
                        next_input=[*revision_input, contextual_user_message(source="citation_review_draft", content=review.feedback)],
                        completed=last_completed, next_turn_index=turn_index,
                        allow_compaction=False,
                    )
                    continue
            if final_response_identity and (
                editing_answer or final_text != selected_final_item.text
            ):
                # Native output can be replayed verbatim only for the text published.
                final_response_identity.pop("provider_item", None)
                final_response_identity.pop("native_provider", None)
            if (
                frontier_checkpoint_sink is not None
                and pending_input_source is not None
            ):
                # Final publication races with accepted user input at the actor's
                # atomic finish boundary. Preserve this response once so that
                # a continuation resumes after its completed tool receipts.
                await _commit_frontier(
                    next_input=[],
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                    allow_compaction=False,
                )
            yield RuntimeTextDelta(text=final_text)
            yield RuntimeCompleted(
                response_id=last_completed.response_id,
                usage=accumulated_usage,
                suggested_actions=actions,
                response_items=tuple(rollout_response_items),
                final_response_identity=final_response_identity,
            )
            return
