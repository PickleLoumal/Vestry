from __future__ import annotations

import asyncio
import hashlib
import json
import time
import unicodedata
import uuid
from collections.abc import (
    AsyncGenerator,
    Awaitable,
    Callable,
    Collection,
    Mapping,
    Sequence,
)
from contextlib import aclosing, suppress
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, cast

if TYPE_CHECKING:
    from vestry.runtime.loop.execution import AnswerEvidenceBindings

import httpx
import sentry_sdk
from sentry_sdk.tracing import Span

from vestry.attribution.anchors import BLOCK_ANCHOR_SEPARATOR
from vestry.attribution.contracts import AttributionRunSnapshot
from vestry.attribution.references import (
    MODEL_EVIDENCE_REFERENCE_RE,
    ModelEvidenceReferenceIndex,
    model_evidence_cell,
    model_references_in,
    rebind_model_references,
)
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
)
from vestry.logging import get_logger
from vestry.memories.citations import (
    MemoryCitation,
    split_citation,
    visible_stream_text,
)
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    merge_user_answers_into_arguments,
)
from vestry.orchestrator.stream_coalescing import coalesce_response_stream
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_display import is_user_hidden_tool_call
from vestry.orchestrator.tool_invocation import (
    ToolInvocationResolutionError,
    resolve_effective_tool_call,
    validated_discovery_grant,
)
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
    ToolPermissionResolution,
    ToolPolicyEngine,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import (
    ToolExecutionSnapshot,
    ToolRegistry,
    compile_tool_execution_snapshot,
    tool_pool_request_payload,
)
from vestry.orchestrator.tool_result_store import (
    FileToolResultStore,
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
from vestry.runtime.durable_intent import (
    IntentFrontierCompaction,
    IntentFrontierState,
)
from vestry.runtime.json_types import thaw_json_value
from vestry.runtime.loop.compaction import estimate_provider_input_budget
from vestry.runtime.loop.evidence_catalog import (
    evidence_ids_referenced_by_provider_input,
)
from vestry.runtime.loop.models import PendingTurnInputSource
from vestry.runtime.loop_state import (
    LOOP_USAGE_KEYS,
    CompactionPrefill,
    ResponsesLoopState,
)
from vestry.runtime.ordered_rollout import OrderedRollout
from vestry.runtime.plugin_mentions import get_plugin_mention
from vestry.runtime.run_latency import run_id_from_metadata, run_latency_registry
from vestry.runtime.run_usage import run_usage_registry
from vestry.runtime.transcript_items import (
    ModelFunctionCallItem,
    ModelFunctionCallOutputItem,
    ModelResponseItem,
    ModelRolloutItem,
    ModelWebSearchCallItem,
    contextual_user_message,
    response_item_from_function_call,
    response_item_from_function_call_output,
    response_item_from_message,
    response_item_from_web_search_call,
    validate_response_item,
)

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]
FrontierCheckpointSink = Callable[[IntentFrontierState], Awaitable[None]]
FrontierGuard = Callable[[], Awaitable[None]]
FrontierCompactor = Callable[
    [IntentFrontierState], Awaitable[IntentFrontierCompaction | None]
]
logger = get_logger(__name__)

_VOLATILE_FRONTIER_OUTPUT_FIELDS = frozenset({"call_id"})


def _pending_plugin_skill_instruction(
    input_items: Sequence[Mapping[str, Any]],
) -> str | None:
    """Project validated plugin URIs into the active provider frontier.

    turn/steer arrives after the turn's immutable system prompt was assembled,
    so its plugin mentions need a frontier-local instruction. The server catalog
    remains authoritative; client labels and unknown paths are never trusted.
    """
    definitions = []
    seen: set[str] = set()
    for item in input_items:
        if item.get("type") != "mention":
            continue
        path = item.get("path")
        if not isinstance(path, str) or not path.startswith("plugin://"):
            continue
        definition = get_plugin_mention(path.removeprefix("plugin://").strip())
        if definition is None or definition.plugin_id in seen:
            continue
        seen.add(definition.plugin_id)
        definitions.append(definition)
    if not definitions:
        return None
    mappings = "\n".join(
        f"- {definition.label}: `{definition.skill_name}`" for definition in definitions
    )
    return (
        "The user explicitly mentioned these Vestry plugins:\n"
        f"{mappings}\n"
        "Load each named runtime skill with the Skill tool and use it for "
        "this follow-up."
    )


def _provider_input_items(value: Any) -> list[dict[str, Any]]:
    """Normalize one provider request into the loop's canonical item list."""

    if isinstance(value, list):
        if not all(isinstance(item, Mapping) for item in value):
            raise ValueError("provider input must contain only JSON objects")
        return [dict(item) for item in value]
    if isinstance(value, Mapping):
        return [dict(value)]
    return [{"role": "user", "content": str(value)}]


def _semantic_frontier_value(
    value: Any, snapshot: AttributionRunSnapshot | None
) -> Any:
    """Compare business observations, independently of proof hashes and vN aliases.

    Only canonical evidence cells may discard their redundant presentation. Raw
    tool output, unknown refs, source revisions, periods, entities and quote
    timestamps keep their meaning. Integrity fingerprints are never changed.
    """
    index = ModelEvidenceReferenceIndex.from_snapshot(snapshot) if snapshot else None
    evidence = index.evidence_by_reference if index else {}
    identities = {}
    for ref, item in evidence.items():
        raw = item.model_dump(mode="json")
        semantic = {
            key: raw[key]
            for key in (
                "tool_name",
                "source",
                "kind",
                "label",
                "quantity",
                "literal",
                "source_revision",
                "locator",
                "confidence",
                "source_authority",
                "metadata",
            )
        }
        if item.source in {"market", "web", "user"}:
            semantic["captured_at"] = raw["captured_at"]
        metadata = raw["metadata"]
        if (
            item.source == "calc"
            and metadata.get("provenance_kind") == "execution_receipt"
            and isinstance(receipt := metadata.get("execution_receipt"), Mapping)
        ):
            # The receipt hash proves this execution. Progress instead compares
            # its unchanged program, input dependencies and published output.
            # Keep the original receipt intact in the canonical evidence graph.
            semantic["source_revision"] = {
                key: value
                for key, value in receipt.items()
                if key
                not in {
                    "execution_id",
                    "started_at",
                    "finished_at",
                    "duration_ms",
                    "receipt_sha256",
                }
            }
            semantic["metadata"] = {
                key: value
                for key, value in metadata.items()
                if key not in {"execution_receipt", "source_content_hash"}
            }
        identities[ref] = (
            "evidence:"
            + hashlib.sha256(
                json.dumps(
                    semantic,
                    sort_keys=True,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
        )

    def normalize(current: Any) -> Any:
        if isinstance(current, Mapping):
            ref = current.get("ref")
            if isinstance(ref, str) and ref in evidence:
                cell = model_evidence_cell(ref, evidence[ref].model_dump(mode="json"))
                if all(
                    current[key] == expected
                    for key, expected in cell.items()
                    if key in current
                ):
                    return {
                        "evidence": identities[ref],
                        **{
                            key: normalize(item)
                            for key, item in current.items()
                            if key not in cell
                        },
                    }
            return {key: normalize(item) for key, item in current.items()}
        if isinstance(current, (list, tuple)):
            return [normalize(item) for item in current]
        if isinstance(current, str) and current.lstrip().startswith(("{", "[")):
            try:
                return normalize(json.loads(current))
            except json.JSONDecodeError:
                pass
        return current

    normalized = normalize(value)
    refs = model_references_in(normalized)
    return rebind_model_references(
        normalized, {ref: identities.get(ref, ref) for ref in refs}
    )


def _tool_frontier_fingerprint(
    calls: Sequence[BufferedToolCall],
    outputs: Sequence[Mapping[str, Any]],
    *,
    snapshot: AttributionRunSnapshot | None = None,
) -> str:
    """Hash semantic tool work while excluding provider-generated identities."""

    rejected_inputs: dict[str, dict[str, Any]] = {}
    for output in outputs:
        raw = output.get("output")
        if not isinstance(raw, str):
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if (
            not isinstance(payload, dict)
            or payload.get("error_code") != "tool_input_contract_invalid"
        ):
            continue
        recovery = payload.get("recovery")
        recovery = recovery if isinstance(recovery, dict) else {}
        rejected_inputs[str(output.get("call_id"))] = {
            "error_code": payload["error_code"],
            "code": (
                "invalid_arguments"
                if recovery.get("code")
                in {"invalid_arguments_json", "invalid_arguments_envelope"}
                else recovery.get("code")
            ),
            "validation_path": recovery.get("validation_path"),
            "validation_keyword": recovery.get("validation_keyword"),
        }
    semantic_outputs = [
        rejected_inputs[str(output.get("call_id"))]
        if str(output.get("call_id")) in rejected_inputs
        else _semantic_frontier_value(
            {
                key: value
                for key, value in output.items()
                if key not in _VOLATILE_FRONTIER_OUTPUT_FIELDS
            },
            snapshot,
        )
        for output in outputs
    ]
    return hashlib.sha256(
        json.dumps(
            {
                "calls": [
                    {
                        "tool": call.effective_tool_name,
                        # Rephrasing prose or moving a JSON syntax error does
                        # not repair the same invalid field. Successful work
                        # still fingerprints its actual arguments and results.
                        "arguments": rejected_inputs.get(
                            call.call_id,
                            _semantic_frontier_value(call.arguments, snapshot),
                        ),
                    }
                    for call in calls
                ],
                "outputs": semantic_outputs,
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
    ).hexdigest()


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


@dataclass(frozen=True, slots=True)
class RuntimeTextDelta:
    text: str
    visibility: Literal["user", "transient"] = "user"


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessage:
    item_id: str
    phase: Literal["commentary", "final_answer"]
    text: str
    output_index: int = 0
    status: Literal["completed", "retracted"] = "completed"
    memory_citation: MemoryCitation | None = None


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessageStart:
    item_id: str
    phase: Literal["commentary", "final_answer"]
    output_index: int


@dataclass(frozen=True, slots=True)
class RuntimeAssistantMessageDelta:
    item_id: str
    phase: Literal["commentary", "final_answer"]
    text: str
    output_index: int


@dataclass(slots=True)
class _AssistantItemState:
    """One provider assistant item and both of its runtime projections."""

    item_id: str
    output_index: int
    phase: Literal["commentary", "final_answer"] | None
    chunks: list[str] = field(default_factory=list)
    published: bool = False
    completed: bool = False
    completion_published: bool = False
    retracted: bool = False
    control_prefix_status: Literal["pending", "passed", "artifact"] = "pending"
    control_prefix_buffer: str = ""

    @property
    def raw_text(self) -> str:
        return "".join(self.chunks)

    @property
    def text(self) -> str:
        return visible_stream_text(self.raw_text, completed=self.completed)


def _assistant_preview_retractions(
    items: Mapping[str, _AssistantItemState],
) -> tuple[RuntimeAssistantMessage, ...]:
    """Retract every live final preview owned by one provider attempt."""

    retractions: list[RuntimeAssistantMessage] = []
    for item in items.values():
        if not (item.published and not item.retracted and item.phase == "final_answer"):
            continue
        item.retracted = True
        retractions.append(
            RuntimeAssistantMessage(
                item_id=item.item_id,
                phase="final_answer",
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


def _server_owned_proposal_answer(result: ScheduledTurnResult) -> str | None:
    """Close only a complete frontier of validated proposal results.

    A completed proposal supplies its own answer anchor. It does not change
    capability admission for a later frontier or an accepted user steer.
    """
    if result.pending_permission_requests or result.deferred_calls:
        return None
    tokens = tuple(
        event.outcome.server_owned_answer_token(tool_def=event.tool_def)
        for event in result.events
        if isinstance(event, SchedulerToolResult)
    )
    if not tokens or any(token is None for token in tokens):
        return None
    return BLOCK_ANCHOR_SEPARATOR.join(
        dict.fromkeys(token for token in tokens if token is not None)
    )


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
_PROVIDER_OPTIONS_REASONING_PROVIDERS = frozenset({"glm", "deepseek", "qwen"})
_ERROR_FINISH_REASONS = frozenset(
    {
        "content_filter",
        "insufficient_system_resource",
        "sensitive",
        "network_error",
        "model_context_window_exceeded",
    }
)
_TERMINAL_CONTROL_PREFIXES = (
    "<|dsml|",
    "<||dsml||",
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


def _reasoning_finish_status(
    finish_reason: str | None,
) -> Literal["completed", "truncated", "error", "cancelled"]:
    if finish_reason == "length":
        return "truncated"
    if finish_reason in _ERROR_FINISH_REASONS:
        return "error"
    return "completed"


def _response_terminal_disposition(
    completed: ResponseCompleted,
) -> Literal["completed", "incomplete", "error"]:
    """Decide whether one provider receipt may commit turn effects."""

    finish_status = _reasoning_finish_status(completed.finish_reason)
    if finish_status == "error":
        return "error"
    if finish_status == "truncated":
        return "incomplete"
    return completed.terminal_status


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
        self.retryable = (
            terminal_status == "incomplete"
            or finish_reason == "insufficient_system_resource"
        )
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


def _has_nonretryable_tool_failure(outputs: list[dict[str, Any]]) -> bool:
    """Recognize model-visible terminal tool failures across scheduler envelopes."""

    for item in outputs:
        raw_output = item.get("output")
        if not isinstance(raw_output, str) or not raw_output.strip():
            continue
        try:
            payload = json.loads(raw_output)
        except (json.JSONDecodeError, TypeError):
            continue
        if (
            isinstance(payload, dict)
            and payload.get("error") is True
            and payload.get("retryable") is False
        ):
            return True
    return False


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
        tool_registry: ToolExecutionSnapshot | None = None,
        tool_policy_engine: ToolPolicyEngine | None = None,
        tool_permission_store: InMemoryToolPermissionStore | None = None,
        tool_result_store: FileToolResultStore | None = None,
        tool_runtime_state: ToolRuntimeState | None = None,
        aggregate_result_budget_chars: int | None = None,
        scheduler_max_concurrency: int = 4,
        attribution_snapshot_provider: Callable[[], AttributionRunSnapshot]
        | None = None,
        initial_visible_evidence_ids: Collection[str] = (),
        provider_retry_policy: ProviderRetryPolicy | None = None,
        progress_policy: LoopProgressPolicy | None = None,
        memory_usage_recorder: Callable[[MemoryCitation], Awaitable[None]]
        | None = None,
        memory_external_context_recorder: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._client = client
        self._memory_usage_recorder = memory_usage_recorder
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
            record_discovery_grants=self._record_discovery_grants,
        )

    def _resolved_tools(
        self,
    ) -> list[dict[str, Any]] | None:
        if not self._execution_snapshot.wire_tools:
            return None
        resolved_tools = self._execution_snapshot.provider_tools()
        if not resolved_tools:
            raise RuntimeError(
                "Tool snapshot has wire declarations without provider request tools"
            )
        return resolved_tools or None

    def _record_discovery_grants(
        self,
        call: BufferedToolCall,
        outcome: ToolOutcome,
    ) -> None:
        registry = self._execution_snapshot.registry
        search_def = registry.get("tool_search")
        output = outcome.canonical_payload()
        if (
            call.wire_tool_name != "tool_search"
            or call.effective_tool_name != "tool_search"
            or search_def is None
            or call.tool_ref != search_def.tool_ref
            or not outcome.succeeded
            or not isinstance(output, dict)
            or output.get("catalog_revision") != registry.discovery_catalog_revision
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
                registry=registry,
                discovered_at_turn=call.provider_turn,
            )
            if grant is None:
                continue
            self._tool_runtime_state.grant_capability(grant)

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

        handler = self._execution_snapshot.get_handler(tool_name)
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
        wire_arguments: dict[str, Any] = {}
        try:
            wire_arguments = _parse_tool_arguments(item.arguments)
            effective_call = resolve_effective_tool_call(
                call_id=item.call_id,
                wire_tool_name=item.tool_name,
                wire_arguments=wire_arguments,
                snapshot=self._execution_snapshot,
                runtime_state=self._tool_runtime_state,
            )
        except ToolInvocationResolutionError as exc:
            raw_ref = wire_arguments.get("tool_ref")
            target = (
                self._execution_snapshot.registry.resolve_ref(raw_ref)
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
            ) -> ToolOutcome:
                del call_id
                # Resolution never entered the actual tool handler. Preserve
                # that fact for writes as well as reads, and let the provider
                # correct its call through the existing bounded tool cycle.
                return ToolOutcome.input_rejected(
                    tool_name=target_name,
                    summary=str(error),
                    details={
                        "retryable": True,
                        "recovery": {"code": error.code, **error.details},
                    },
                )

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
                    request_ctx=self._execution_snapshot.request,
                )
            )
            interrupt_behavior = tool_def.semantics.interrupt_behavior
            deadline_seconds = tool_def.semantics.deadline_seconds

        try:
            resource_claims = tool_def.resolve_resource_claims(arguments)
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
            ) -> dict[str, Any]:
                del call_id
                return error.to_output()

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
        if reference_id.startswith("e_") or MODEL_EVIDENCE_REFERENCE_RE.fullmatch(
            reference_id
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
        max_concurrency: int | None = None,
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
        restored_tool_results: Sequence[SchedulerToolResult] = (),
        frontier_checkpoint_sink: FrontierCheckpointSink | None = None,
        frontier_guard: FrontierGuard | None = None,
        frontier_compactor: FrontierCompactor | None = None,
        text: dict[str, Any] | None = None,
        tool_goal_complete: Callable[[], bool] | None = None,
        planning_gate_binding: (
            Callable[[], FinancialMissionBinding | None] | None
        ) = None,
        block_final_until_planning_complete: bool = False,
        fresh_chain_fallback_models: tuple[str, ...] = (),
        extra_body: dict[str, Any] | None = None,
        pending_input_source: PendingTurnInputSource | None = None,
        answer_evidence_bindings: AnswerEvidenceBindings | None = None,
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
        ordered_rollout = OrderedRollout(run_id=rollout_scope)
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
        if compaction_prefill is None:
            compaction_prefill = CompactionPrefill(
                source="estimated",
                input_tokens=estimate_provider_input_budget(
                    compaction_initial_input
                ).estimated_tokens,
            )
        seen_frontier_fingerprints = set(
            restored_loop_state.seen_frontier_fingerprints
            if restored_loop_state is not None
            else ()
        )
        repeated_frontier_count = (
            restored_loop_state.repeated_frontier_count
            if restored_loop_state is not None
            else 0
        )
        answer_draft = restored_loop_state.answer_draft if restored_loop_state else None
        final_response_identity: dict[str, Any] | None = None

        async def _drain_pending_turn_input(
            *,
            provider_turn: int,
        ) -> list[ModelResponseItem]:
            nonlocal repeated_frontier_count, answer_draft
            if pending_input_source is None:
                return []
            accepted = await pending_input_source()
            accepted_items: list[ModelResponseItem] = []
            for pending in accepted:
                plugin_instruction = _pending_plugin_skill_instruction(pending.input)
                text_parts = [
                    str(item.get("text", ""))
                    for item in pending.input
                    if item.get("type") == "text" and str(item.get("text", "")).strip()
                ]
                if not text_parts:
                    text_parts = [
                        f"@{item.get('name')}"
                        for item in pending.input
                        if item.get("type") == "mention" and item.get("name")
                    ]
                content = "\n".join(part.strip() for part in text_parts if part.strip())
                if not content:
                    raise ValueError(
                        "accepted steer input has no provider-visible content"
                    )
                if plugin_instruction is not None:
                    accepted_items.append(
                        response_item_from_message(
                            role="system",
                            content=plugin_instruction,
                            run_id=rollout_scope,
                            provider_turn=provider_turn,
                        )
                    )
                accepted_items.append(
                    response_item_from_message(
                        role="user",
                        content=content,
                        run_id=rollout_scope,
                        client_user_message_id=pending.client_user_message_id,
                        provider_turn=provider_turn,
                    )
                )
            if accepted_items:
                answer_draft = None
                seen_frontier_fingerprints.clear()
                repeated_frontier_count = 0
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
                response_items=tuple(
                    item.model_dump(mode="json", exclude_none=True)
                    for item in rollout_response_items
                ),
                seen_frontier_fingerprints=tuple(sorted(seen_frontier_fingerprints)),
                repeated_frontier_count=repeated_frontier_count,
                visible_evidence_ids=tuple(sorted(visible_evidence_ids)),
                answer_draft=answer_draft,
            )

        def _reset_recorded_item_ids() -> None:
            recorded_message_item_ids.clear()
            recorded_call_ids.clear()
            recorded_output_call_ids.clear()
            recorded_web_search_item_ids.clear()
            for item in rollout_response_items:
                if isinstance(item, ModelResponseItem) and item.item_id is not None:
                    recorded_message_item_ids.add(item.item_id)
                elif isinstance(item, ModelFunctionCallItem):
                    recorded_call_ids.add(item.call_id)
                elif isinstance(item, ModelFunctionCallOutputItem):
                    recorded_output_call_ids.add(item.call_id)
                elif isinstance(item, ModelWebSearchCallItem):
                    recorded_web_search_item_ids.add(item.item_id)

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

        async def _commit_frontier(
            *,
            next_input: list[dict[str, Any]],
            completed: ResponseCompleted,
            next_turn_index: int,
            allow_compaction: bool = True,
            accepted_input: Sequence[ModelResponseItem] = (),
        ) -> tuple[
            list[dict[str, Any]],
            str | None,
            dict[str, Any] | None,
        ]:
            """Persist a complete tool frontier before the next provider call."""

            nonlocal compaction_count, compaction_initial_input
            nonlocal compaction_prefill, rollout_response_items
            nonlocal first_compaction_window_id, current_compaction_window_id
            # Commit each accepted message once with its original identity.
            # Its wire projection is only the pending suffix of this frontier.
            rollout_response_items.extend(accepted_input)
            next_input = [
                *next_input,
                *(
                    {"role": item.role, "content": item.content}
                    for item in accepted_input
                ),
            ]
            _record_visible_evidence(next_input)
            previous_response_id: str | None = completed.response_id
            continuation = (
                dict(completed.continuation_state)
                if isinstance(completed.continuation_state, Mapping)
                else None
            )
            raw_reported_prompt_tokens = completed.usage.get("input_tokens")
            has_reported_prompt_tokens = (
                completed.usage_reported
                and isinstance(raw_reported_prompt_tokens, int)
                and not isinstance(raw_reported_prompt_tokens, bool)
            )
            reported_prompt_tokens = _nonnegative_int(
                raw_reported_prompt_tokens,
                default=0,
            )
            reported_output_tokens = _nonnegative_int(
                completed.usage.get("output_tokens"),
                default=0,
            )
            server_active_context_tokens = (
                completed.active_context_tokens
                if isinstance(completed.active_context_tokens, int)
                and not isinstance(completed.active_context_tokens, bool)
                else reported_prompt_tokens + reported_output_tokens
            )
            reported_active_context_tokens = (
                max(0, server_active_context_tokens)
                + estimate_provider_input_budget(next_input).estimated_tokens
                if has_reported_prompt_tokens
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
            state = IntentFrontierState(
                frontier_index=next_turn_index,
                provider_model=active_model,
                previous_response_id=completed.response_id,
                continuation_state=continuation,
                next_input=[dict(item) for item in next_input],
                loop_state=_loop_state_payload(next_turn_index=next_turn_index),
                tool_snapshot_id=self._execution_snapshot.snapshot_id,
                tool_pool_request=tool_pool_request_payload(
                    self._execution_snapshot.request
                ),
                active_context_tokens=reported_active_context_tokens,
                recorded_next_input_count=len(accepted_input),
            )
            if frontier_compactor is not None and allow_compaction:
                compacted = await frontier_compactor(state)
                if compacted is not None:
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
                        frontier_index=next_turn_index,
                        provider_model=active_model,
                        previous_response_id=None,
                        continuation_state=None,
                        next_input=next_input,
                        loop_state=_loop_state_payload(next_turn_index=next_turn_index),
                        tool_snapshot_id=self._execution_snapshot.snapshot_id,
                        tool_pool_request=tool_pool_request_payload(
                            self._execution_snapshot.request
                        ),
                        active_context_tokens=None,
                        compacted=True,
                        compaction_checkpoint=compacted.checkpoint,
                    )
            if frontier_checkpoint_sink is not None:
                await frontier_checkpoint_sink(state)
            return next_input, previous_response_id, continuation

        async def _recover_no_provider_output(completed: ResponseCompleted) -> None:
            nonlocal repeated_frontier_count
            nonlocal \
                current_input, \
                current_previous_response_id, \
                current_continuation_state, \
                turn_index
            fingerprint = "provider:no_action_or_answer"
            if fingerprint in seen_frontier_fingerprints:
                repeated_frontier_count += 1
            else:
                seen_frontier_fingerprints.add(fingerprint)
                repeated_frontier_count = 1
            next_input = [
                contextual_user_message(
                    source="runtime_provider_output_recovery",
                    content=(
                        "The prior response did not produce a complete "
                        "action or answer. "
                        "Continue the user's request from the committed context. "
                        "Use available tools for unfinished actions; do not claim an "
                        "action completed without its successful tool result."
                    ),
                )
            ]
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
            )
            turn_index += 1
            if repeated_frontier_count >= self._progress_policy.max_repeated_frontiers:
                raise RuntimeError(
                    "Provider repeatedly returned no complete action or answer"
                )

        resumed_proposal_answer = None
        if restored_loop_state is not None:
            restored_by_call = {event.call_id: event for event in restored_tool_results}
            for event in restored_tool_results:
                if frontier_guard is not None:
                    await frontier_guard()
                yield _runtime_event_from_scheduler(event)
            frontier_input = _provider_input_items(current_input)
            if frontier_input and all(
                item.get("type") == "function_call_output" for item in frontier_input
            ):
                frontier_ids = [item.get("call_id") for item in frontier_input]
                if all(call_id in restored_by_call for call_id in frontier_ids):
                    resumed_proposal_answer = _server_owned_proposal_answer(
                        ScheduledTurnResult(
                            events=tuple(
                                restored_by_call[call_id] for call_id in frontier_ids
                            ),
                            pending_tool_outputs=(),
                            pending_permission_requests=(),
                            deferred_calls=(),
                            turn_result_chars=0,
                        )
                    )
            if resumed_proposal_answer is not None:
                steered_input = await _drain_pending_turn_input(
                    provider_turn=turn_index
                )
                if steered_input:
                    if current_previous_response_id is None:
                        raise RuntimeError(
                            "A resumed proposal requires its committed response"
                        )
                    (
                        current_input,
                        current_previous_response_id,
                        current_continuation_state,
                    ) = await _commit_frontier(
                        next_input=frontier_input,
                        completed=ResponseCompleted(
                            response_id=current_previous_response_id,
                            usage={},
                            continuation_state=current_continuation_state,
                        ),
                        next_turn_index=turn_index,
                        accepted_input=steered_input,
                    )
                    resumed_proposal_answer = None
            if resumed_proposal_answer is None:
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

        while True:
            automation_finalization = self._tool_runtime_state.automation_finalization
            if (
                automation_finalization is not None
                or resumed_proposal_answer is not None
            ):
                if current_previous_response_id is None:
                    raise RuntimeError(
                        "Server-owned finalization requires a committed tool frontier"
                    )
                final_item_id = f"{rollout_scope}:assistant:{turn_index}:0"
                final_body = (
                    automation_finalization.body_markdown.strip()
                    if automation_finalization is not None
                    else resumed_proposal_answer
                )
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
            if turn_index >= self._progress_policy.max_provider_turns:
                raise RuntimeError(
                    "Unable to complete this request within the provider turn budget."
                )
            final_response_identity = None
            # Continuation transports already retain the initial instructions;
            # do not duplicate them when extending an existing response chain.
            turn_instructions = (
                instructions if current_previous_response_id is None else None
            )

            resolved_tools = [] if answer_draft else self._resolved_tools()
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

            unphased_stream_is_final = not execution_allowed
            advertised_tool_types = _advertised_wire_tool_types(
                self._execution_snapshot
            )
            advertised_function_or_custom = bool(
                advertised_tool_types.intersection({"function", "custom"})
            )
            advertised_native_web_search = bool(
                advertised_tool_types.intersection(
                    {"web_search", "web_search_2025_08_26"}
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
            wire_tool_schemas = [
                thaw_json_value(tool) for tool in self._execution_snapshot.wire_tools
            ]
            tool_schema_count = len(wire_tool_schemas)
            tool_schema_chars = len(
                json.dumps(
                    wire_tool_schemas,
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
            # One state object owns each provider assistant item. Explicit
            # phases are immutable; phase-less text is held only until the
            # actual turn shape is known (tool call => commentary, otherwise
            # final). UI preview, verifier draft, rollout replay, and final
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
            ) -> _AssistantItemState:
                state = _items.get(item_id)
                if state is None:
                    state = _AssistantItemState(
                        item_id=item_id,
                        output_index=output_index,
                        phase=phase,
                    )
                    _items[item_id] = state
                    return state
                if state.output_index != output_index:
                    raise RuntimeError(
                        "Provider changed assistant-message output_index within "
                        "one item lifecycle"
                    )
                if phase is not None:
                    if state.phase is None and not state.published:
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
                phase: Literal["commentary", "final_answer"],
                _binding_pass: bool = answer_draft is not None,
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
                # The original answer owns the visible preview and final identity.
                # Binding may annotate it, but its private JSON is never another
                # answer. Keep the preview visible while verification completes.
                if state.published or _binding_pass:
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
            ) -> RuntimeAssistantMessageDelta | None:
                if state.completed:
                    raise RuntimeError(
                        "Provider emitted assistant text after completing the item"
                    )
                prior_visible = state.text
                state.chunks.append(text)
                text = state.text[len(prior_visible) :]
                if not state.published or state.retracted or not text:
                    return None
                if state.phase is None:
                    raise RuntimeError(
                        "Published assistant item is missing its resolved phase"
                    )
                return RuntimeAssistantMessageDelta(
                    item_id=state.item_id,
                    phase=state.phase,
                    text=text,
                    output_index=state.output_index,
                )

            def _consume_terminal_candidate_text(
                state: _AssistantItemState,
                text: str,
                *,
                final: bool = False,
                _integrity_enabled: bool = terminal_control_integrity_enabled,
            ) -> tuple[str, bool]:
                """Delay only a DeepSeek terminal prefix that may be control output."""

                if state.control_prefix_status == "artifact":
                    return "", False
                if state.control_prefix_status == "passed":
                    return text, False
                candidate = f"{state.control_prefix_buffer}{text}"
                if not _integrity_enabled:
                    state.control_prefix_status = "passed"
                    state.control_prefix_buffer = ""
                    return candidate, False
                normalized = unicodedata.normalize("NFKC", candidate).casefold()
                normalized_after_leading_space = normalized.lstrip()
                if any(
                    normalized_after_leading_space.startswith(prefix)
                    for prefix in _TERMINAL_CONTROL_PREFIXES
                ):
                    state.control_prefix_status = "artifact"
                    state.control_prefix_buffer = ""
                    return "", True
                if not final and (
                    not normalized_after_leading_space
                    or any(
                        prefix.startswith(normalized_after_leading_space)
                        for prefix in _TERMINAL_CONTROL_PREFIXES
                    )
                ):
                    state.control_prefix_buffer = candidate
                    return "", False
                state.control_prefix_status = "passed"
                state.control_prefix_buffer = ""
                return candidate, False

            def _reconcile_assistant_text(
                state: _AssistantItemState,
                authoritative_text: str,
            ) -> RuntimeAssistantMessageDelta | None:
                streamed_text = state.raw_text
                if authoritative_text == streamed_text:
                    return None
                if not authoritative_text.startswith(streamed_text):
                    raise RuntimeError(
                        "Provider assistant-message completion diverged from its "
                        "streamed text"
                    )
                return _append_assistant_delta(
                    state,
                    authoritative_text[len(streamed_text) :],
                )

            def _complete_commentary_item(
                state: _AssistantItemState,
            ) -> RuntimeAssistantMessage | None:
                if state.completion_published or not state.published:
                    return None
                state.completed = True
                if state.phase != "commentary":
                    return None
                state.completion_published = True
                return RuntimeAssistantMessage(
                    item_id=state.item_id,
                    phase="commentary",
                    text=state.text,
                    output_index=state.output_index,
                    memory_citation=split_citation(state.raw_text)[1],
                )

            def _register_final_candidate(
                state: _AssistantItemState,
                *,
                text: str,
            ) -> str | None:
                nonlocal final_candidate_item_id
                if not text.strip():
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
                            "url": source.url,
                            **(
                                {"title": source.title}
                                if source.title is not None
                                else {}
                            ),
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
                            await event_queue.put(
                                (
                                    "provider_retry",
                                    {
                                        "attempt": attempt,
                                        "error": str(exc),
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

            provider_task = asyncio.create_task(_pump_provider())
            try:
                while True:
                    queue_kind, queue_payload = await turn_queue.get()
                    if queue_kind == "provider_done":
                        break
                    if queue_kind in {"provider_retry", "provider_failed"}:
                        error = (
                            str(queue_payload["error"])
                            if queue_kind == "provider_retry"
                            else str(queue_payload)
                        ) or "Provider stream failed"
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
                            message=str(retry["error"]) or "Provider stream failed",
                            attempt=int(retry["attempt"]),
                            retry_after_ms=max(
                                0,
                                int(float(retry["delay_seconds"]) * 1000),
                            ),
                        )
                        assistant_items.clear()
                        active_web_searches.clear()
                        terminal_web_searches.clear()
                        selected_final_item = None
                        final_candidate_item_id = None
                        last_completed = None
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
                        if answer_draft is not None and not isinstance(
                            queue_payload, asyncio.CancelledError
                        ):
                            logger.warning(
                                "answer_binding_provider_failed",
                                error=str(queue_payload),
                            )
                            yield RuntimeTextDelta(text=str(answer_draft.content))
                            yield RuntimeCompleted(
                                response_id=answer_draft.response_id,
                                usage=accumulated_usage,
                                response_items=tuple(rollout_response_items),
                                final_response_identity=answer_draft.model_dump(
                                    mode="json",
                                    exclude_none=True,
                                    include={
                                        "response_id",
                                        "item_id",
                                        "output_index",
                                        "provider_turn",
                                        "phase",
                                        "memory_citation",
                                    },
                                ),
                            )
                            return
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
                                if state.phase is not None or not state.text.strip():
                                    continue
                                for event in _publish_assistant_item(
                                    state,
                                    phase="commentary",
                                ):
                                    yield event
                                ordered_rollout.note_commentary(
                                    provider_turn=turn_index,
                                    text=state.text,
                                )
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
                        publish_phase = item.phase or (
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
                        publish_phase = item.phase or (
                            "final_answer" if unphased_stream_is_final else None
                        )
                        visible_text = item.text
                        if state.phase != "commentary":
                            visible_text, control_artifact = (
                                _consume_terminal_candidate_text(state, item.text)
                            )
                            if control_artifact:
                                for event in _assistant_preview_retractions(
                                    assistant_items
                                ):
                                    yield event
                                continue
                        if publish_phase == "final_answer":
                            error = _register_final_candidate(
                                state,
                                text=f"{state.text}{visible_text}",
                            )
                            if error is not None:
                                for event in _attempt_failure_cleanup(error=error):
                                    yield event
                                raise RuntimeError(error)
                        if publish_phase is not None and (
                            publish_phase == "commentary"
                            or state.published
                            or f"{state.text}{visible_text}".strip()
                        ):
                            for event in _publish_assistant_item(
                                state,
                                phase=publish_phase,
                            ):
                                yield event
                        if state.phase == "commentary":
                            ordered_rollout.note_commentary(
                                provider_turn=turn_index,
                                text=visible_text,
                            )
                        delta = _append_assistant_delta(state, visible_text)
                        if delta is not None:
                            yield delta
                        continue

                    if isinstance(item, ResponseAssistantMessageDone):
                        state = _assistant_item(
                            item_id=item.item_id,
                            output_index=item.output_index,
                            phase=item.phase,
                        )
                        publish_phase = item.phase or (
                            "final_answer" if unphased_stream_is_final else None
                        )
                        authoritative_text = item.text or state.raw_text
                        reconciled: RuntimeAssistantMessageDelta | None = None
                        if state.phase != "commentary":
                            if state.control_prefix_status == "pending":
                                streamed_prefix = state.control_prefix_buffer
                                if item.text and not authoritative_text.startswith(
                                    streamed_prefix
                                ):
                                    raise RuntimeError(
                                        "Provider assistant-message completion "
                                        "diverged from its streamed text"
                                    )
                                visible_text, control_artifact = (
                                    _consume_terminal_candidate_text(
                                        state,
                                        (
                                            authoritative_text[len(streamed_prefix) :]
                                            if item.text
                                            else ""
                                        ),
                                        final=True,
                                    )
                                )
                                if control_artifact:
                                    for event in _assistant_preview_retractions(
                                        assistant_items
                                    ):
                                        yield event
                                elif visible_text:
                                    reconciled = _append_assistant_delta(
                                        state,
                                        visible_text,
                                    )
                            elif state.control_prefix_status == "passed":
                                reconciled = _reconcile_assistant_text(
                                    state,
                                    authoritative_text,
                                )
                        if publish_phase == "final_answer":
                            error = _register_final_candidate(
                                state,
                                text=state.text,
                            )
                            if error is not None:
                                for event in _attempt_failure_cleanup(error=error):
                                    yield event
                                raise RuntimeError(error)
                        if publish_phase is not None and (
                            publish_phase == "commentary"
                            or state.published
                            or state.text.strip()
                        ):
                            for event in _publish_assistant_item(
                                state,
                                phase=publish_phase,
                            ):
                                yield event
                        if state.phase == "commentary":
                            reconciled = _reconcile_assistant_text(
                                state,
                                authoritative_text,
                            )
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
                                memory_citation=split_citation(state.raw_text)[1],
                            )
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
                            if state.phase is None and state.text.strip():
                                for event in _publish_assistant_item(
                                    state,
                                    phase="commentary",
                                ):
                                    yield event
                                ordered_rollout.note_commentary(
                                    provider_turn=turn_index,
                                    text=state.text,
                                )
                            elif (
                                state.phase == "final_answer"
                                and state.published
                                and not state.retracted
                                and state.text.strip()
                            ):
                                state.retracted = True
                                yield RuntimeAssistantMessage(
                                    item_id=state.item_id,
                                    phase="final_answer",
                                    text=state.text,
                                    output_index=state.output_index,
                                    status="retracted",
                                )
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
            finally:
                if not provider_task.done():
                    provider_task.cancel()
                with suppress(asyncio.CancelledError):
                    await provider_task
            provider_elapsed_ms = int(
                (time.perf_counter() - provider_started_at) * 1000
            )

            if last_completed is None:
                raise RuntimeError(
                    "Responses stream completed without terminal "
                    "ResponseCompleted event"
                )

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

            for state in assistant_items.values():
                if (
                    state.phase == "commentary"
                    or state.control_prefix_status != "pending"
                ):
                    continue
                visible_text, _ = _consume_terminal_candidate_text(
                    state,
                    "",
                    final=True,
                )
                if visible_text:
                    delta = _append_assistant_delta(state, visible_text)
                    if delta is not None:
                        yield delta

            if buffered_tool_calls:
                for state in assistant_items.values():
                    if state.phase is None and state.text.strip():
                        for event in _publish_assistant_item(
                            state,
                            phase="commentary",
                        ):
                            yield event
                    elif (
                        state.phase == "final_answer"
                        and state.published
                        and not state.retracted
                        and state.text.strip()
                    ):
                        state.retracted = True
                        yield RuntimeAssistantMessage(
                            item_id=state.item_id,
                            phase="final_answer",
                            text=state.text,
                            output_index=state.output_index,
                            status="retracted",
                        )
                    if state.phase == "commentary":
                        ordered_rollout.note_commentary(
                            provider_turn=turn_index,
                            text=state.text,
                        )
                        completed = _complete_commentary_item(state)
                        if completed is not None:
                            yield completed
            else:
                for state in assistant_items.values():
                    if (
                        terminal_control_integrity_enabled
                        and state.phase != "commentary"
                        and any(
                            prefix
                            in unicodedata.normalize("NFKC", state.text).casefold()
                            for prefix in _TERMINAL_CONTROL_PREFIXES
                        )
                    ):
                        # Tool-enabled unphased text is buffered until terminal.
                        # Validate the complete candidate, including control
                        # artifacts after an otherwise ordinary prose prefix.
                        for event in _assistant_preview_retractions(
                            {state.item_id: state}
                        ):
                            yield event
                        state.retracted = True
                        continue
                    if state.phase is None and state.text.strip():
                        error = _register_final_candidate(
                            state,
                            text=state.text,
                        )
                        if error is not None:
                            for event in _attempt_failure_cleanup(error=error):
                                yield event
                            raise RuntimeError(error)
                        for event in _publish_assistant_item(
                            state,
                            phase="final_answer",
                        ):
                            yield event
                    if state.phase == "commentary":
                        ordered_rollout.note_commentary(
                            provider_turn=turn_index,
                            text=state.text,
                        )
                        completed = _complete_commentary_item(state)
                        if completed is not None:
                            yield completed
                    elif state.phase == "final_answer":
                        state.completed = True
                        if state.text.strip() and not state.retracted:
                            error = _register_final_candidate(
                                state,
                                text=state.text,
                            )
                            if error is not None:
                                for event in _attempt_failure_cleanup(error=error):
                                    yield event
                                raise RuntimeError(error)
                            selected_final_item = state

            for state in assistant_items.values():
                _, citation = split_citation(state.raw_text)
                if citation is not None and self._memory_usage_recorder is not None:
                    await self._memory_usage_recorder(citation)

            if selected_final_item is not None:
                _, citation = split_citation(selected_final_item.raw_text)
                final_response_identity = {
                    "response_id": last_completed.response_id,
                    "item_id": selected_final_item.item_id,
                    "output_index": selected_final_item.output_index,
                    "provider_turn": turn_index,
                    "phase": "final_answer",
                    **(
                        {"memory_citation": citation.model_dump(mode="json")}
                        if citation
                        else {}
                    ),
                }

            provider_output_items: list[
                tuple[
                    int,
                    int,
                    ModelResponseItem | ModelFunctionCallItem | ModelWebSearchCallItem,
                ]
            ] = []
            for position, state in enumerate(assistant_items.values()):
                if (
                    answer_draft is not None
                    or state.phase != "commentary"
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
                            memory_citation=split_citation(state.raw_text)[1],
                            run_id=rollout_scope,
                            response_id=last_completed.response_id,
                            phase="commentary",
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
                elif isinstance(response_item, ModelFunctionCallItem):
                    recorded_call_ids.add(response_item.call_id)
                else:
                    recorded_web_search_item_ids.add(response_item.item_id)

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

            completed_proposal_answer = (
                _server_owned_proposal_answer(
                    replace(
                        _merge_scheduled_turn_results(completed_turn_results),
                        # Earlier frontiers retain the permission/deferred
                        # snapshot that made them resumable.  At this point the
                        # live permission loop has resolved that frontier, so
                        # proposal closeout must use the current state rather
                        # than stale interruption metadata.
                        pending_permission_requests=tuple(pending_permission_requests),
                        deferred_calls=(),
                    )
                )
                if completed_turn_results
                else None
            )
            terminal_tool_failure = _has_nonretryable_tool_failure(pending_tool_outputs)
            # A failed tool is one observation in the native Responses loop, not
            # a reason to remove every other tool from the next provider turn.
            # The model-visible failure envelope already marks the failed call
            # non-retryable; keep the remaining capability surface available so
            # the model can recover with a different tool.
            if buffered_tool_calls and pending_tool_outputs:
                frontier_fingerprint = _tool_frontier_fingerprint(
                    buffered_tool_calls,
                    pending_tool_outputs,
                    snapshot=(
                        self._attribution_snapshot_provider()
                        if self._attribution_snapshot_provider
                        else None
                    ),
                )
                if frontier_fingerprint in seen_frontier_fingerprints:
                    repeated_frontier_count += 1
                else:
                    seen_frontier_fingerprints.add(frontier_fingerprint)
                    repeated_frontier_count = 1
            if (
                buffered_tool_calls
                and pending_tool_outputs
                and tool_goal_complete is not None
                and tool_goal_complete()
            ):
                record_tool_output_items(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                    response_id=last_completed.response_id,
                )
                next_turn_index = turn_index + 1
                next_input = _ordered_tool_outputs(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                )
                steered_input = await _drain_pending_turn_input(
                    provider_turn=next_turn_index,
                )
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=next_input,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                    allow_compaction=bool(steered_input),
                    accepted_input=steered_input,
                )
                if steered_input:
                    turn_index = next_turn_index
                    continue
                yield RuntimeCompleted(
                    response_id=last_completed.response_id,
                    usage=accumulated_usage,
                    response_items=tuple(rollout_response_items),
                    final_response_identity=None,
                )
                return
            if (
                buffered_tool_calls
                and pending_tool_outputs
                and completed_proposal_answer is not None
            ):
                record_tool_output_items(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                    response_id=last_completed.response_id,
                )
                # Even though no further provider turn is needed, commit the
                # completed tool frontier before exposing the server-owned
                # proposal anchor. A process exit in the publish window can then
                # resume without executing those tools again.
                next_turn_index = turn_index + 1
                next_input = _ordered_tool_outputs(
                    pending_tool_outputs,
                    calls=buffered_tool_calls,
                )
                steered_input = await _drain_pending_turn_input(
                    provider_turn=next_turn_index,
                )
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=next_input,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                    allow_compaction=bool(steered_input),
                    accepted_input=steered_input,
                )
                if steered_input:
                    turn_index = next_turn_index
                    continue
                server_owned_answer = completed_proposal_answer
                server_owned_item_id = f"{rollout_scope}:assistant:{turn_index}:0"
                yield RuntimeAssistantMessageStart(
                    item_id=server_owned_item_id,
                    phase="final_answer",
                    output_index=0,
                )
                yield RuntimeAssistantMessageDelta(
                    item_id=server_owned_item_id,
                    phase="final_answer",
                    text=server_owned_answer,
                    output_index=0,
                )
                yield RuntimeTextDelta(text=server_owned_answer)
                yield RuntimeCompleted(
                    response_id=last_completed.response_id,
                    usage=accumulated_usage,
                    response_items=tuple(rollout_response_items),
                    final_response_identity={
                        "response_id": last_completed.response_id,
                        "item_id": server_owned_item_id,
                        "output_index": 0,
                        "provider_turn": turn_index,
                        "phase": "final_answer",
                    },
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
                if terminal_tool_failure:
                    next_input.append(
                        contextual_user_message(
                            source="runtime_tool_failure_recovery",
                            content=(
                                "One or more tool calls reported a non-retryable "
                                "server-side output failure. Do not retry those "
                                "failed calls. Other available tools remain usable; "
                                "continue with a different capability when it can "
                                "satisfy the request, otherwise answer from the "
                                "successful evidence and state the unavailable "
                                "capability."
                            ),
                        )
                    )
                next_turn_index = turn_index + 1
                steered_input = await _drain_pending_turn_input(
                    provider_turn=next_turn_index,
                )
                (
                    current_input,
                    current_previous_response_id,
                    current_continuation_state,
                ) = await _commit_frontier(
                    next_input=next_input,
                    completed=last_completed,
                    next_turn_index=next_turn_index,
                    allow_compaction=(
                        self._tool_runtime_state.automation_finalization is None
                    ),
                    accepted_input=steered_input,
                )
                if (
                    repeated_frontier_count
                    >= self._progress_policy.max_repeated_frontiers
                ):
                    rejected = any(
                        isinstance(event, SchedulerToolResult)
                        and event.outcome.kind.value == "input_rejected"
                        for result in completed_turn_results
                        for event in result.events
                    )
                    raise RuntimeError(
                        "Unable to complete this request after repeated "
                        "invalid tool requests. "
                        "The rejected calls were not executed."
                        if rejected
                        else (
                            "Unable to complete this request after repeated "
                            "tool calls without progress."
                        )
                    )
                turn_index = next_turn_index
                continue

            if pending_tool_outputs:
                pending_frontier = [dict(item) for item in pending_tool_outputs]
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

            if selected_final_item is None and answer_draft is None:
                await _recover_no_provider_output(last_completed)
                continue

            next_turn_index = turn_index + 1
            binding_draft = answer_draft
            steered_input = await _drain_pending_turn_input(
                provider_turn=next_turn_index,
            )
            if steered_input:
                if binding_draft is not None:
                    # Steering supersedes the original visible answer, not the
                    # hidden binding response owned by this provider attempt.
                    yield RuntimeAssistantMessage(
                        item_id=binding_draft.item_id,
                        phase="final_answer",
                        text=str(binding_draft.content),
                        output_index=binding_draft.output_index,
                        status="retracted",
                    )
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

            if selected_final_item is None:
                # An empty binding reply cannot restart synthesis or tools. The
                # original survives for claim-local verification, as with an
                # invalid JSON reply or an unavailable binding provider.
                assert answer_draft is not None
                final_text = str(answer_draft.content)
            else:
                final_text = selected_final_item.text
            if answer_evidence_bindings is not None:
                if answer_draft is not None:
                    # Bind once to the durable original. A partial/invalid reply
                    # leaves the original claims for the final verifier to report.
                    if selected_final_item is not None:
                        final_text = answer_evidence_bindings.apply(
                            str(answer_draft.content), selected_final_item.text
                        )
                    final_response_identity = answer_draft.model_dump(
                        mode="json",
                        exclude_none=True,
                        include={
                            "response_id",
                            "item_id",
                            "output_index",
                            "provider_turn",
                            "phase",
                            "memory_citation",
                        },
                    )
                elif next_turn_index < self._progress_policy.max_provider_turns:
                    feedback = answer_evidence_bindings.request(final_text)
                    if feedback:
                        answer_draft = response_item_from_message(
                            role="assistant",
                            content=final_text,
                            memory_citation=split_citation(
                                selected_final_item.raw_text
                            )[1],
                            run_id=rollout_scope,
                            response_id=last_completed.response_id,
                            phase="final_answer",
                            item_id=selected_final_item.item_id,
                            output_index=selected_final_item.output_index,
                            provider_turn=turn_index,
                        )
                        (
                            current_input,
                            current_previous_response_id,
                            current_continuation_state,
                        ) = await _commit_frontier(
                            next_input=[
                                contextual_user_message(
                                    source="runtime_answer_authoring", content=feedback
                                )
                            ],
                            completed=last_completed,
                            next_turn_index=next_turn_index,
                        )
                        turn_index = next_turn_index
                        continue
            yield RuntimeTextDelta(text=final_text)
            yield RuntimeCompleted(
                response_id=last_completed.response_id,
                usage=accumulated_usage,
                response_items=tuple(rollout_response_items),
                final_response_identity=final_response_identity,
            )
            return
