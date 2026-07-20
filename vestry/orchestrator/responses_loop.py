from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field, replace
from typing import Any, Literal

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
from vestry.orchestrator.tool_contract import ToolDef
from vestry.orchestrator.tool_display import is_user_hidden_tool_call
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
from vestry.runtime.ordered_rollout import OrderedRollout
from vestry.runtime.skills.constants import SKILL_TOOL_NAME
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

_BOOKKEEPING_WRITE_FOLLOWUP_TOOL_NAMES = frozenset(
    {
        SKILL_TOOL_NAME,
        "bookkeeping_suggest_defaults",
        ASK_USER_QUESTION_TOOL_NAME,
        "propose_transaction",
        "propose_transactions",
        "tool_result_fetch",
    }
)


def _is_bookkeeping_write_suggestion_batch(
    calls: tuple[BufferedToolCall, ...],
) -> bool:
    """Detect a provider-confirmed simple expense/income write lane.

    This deliberately keys off the model's explicit tool arguments after the
    first provider turn.  It does not guess intent from the raw user query,
    which keeps transfers and analytical questions on the full tool surface.
    """

    return bool(calls) and all(
        call.tool_name == "bookkeeping_suggest_defaults"
        and call.arguments.get("type") in {"expense", "income"}
        for call in calls
    )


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


def _proposal_closeout_extra_body(
    extra_body: dict[str, Any] | None,
) -> dict[str, Any]:
    """Disable GLM reasoning for the schema-free proposal acknowledgement."""

    next_extra_body = dict(extra_body or {})
    raw_options = next_extra_body.get("provider_options")
    options = dict(raw_options) if isinstance(raw_options, Mapping) else {}
    options["thinking"] = False
    options.pop("reasoning_effort", None)
    options.pop("clear_thinking", None)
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
    facts: list[dict[str, Any]] | None = None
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


_LOOP_STATE_SCHEMA_VERSION = 2
_LOOP_STATE_LEGACY_SCHEMA_VERSION = 1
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
    bookkeeping_write_followup: bool = False
    resolved_max_tool_calls: int | None = None
    accumulated_facts: tuple[dict[str, Any], ...] = ()
    response_items: tuple[dict[str, Any], ...] = ()

    @classmethod
    def from_payload(cls, payload: object) -> ResponsesLoopState | None:
        if not isinstance(payload, Mapping):
            return None
        schema_version = payload.get("schema_version")
        if schema_version not in {
            _LOOP_STATE_LEGACY_SCHEMA_VERSION,
            _LOOP_STATE_SCHEMA_VERSION,
        }:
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
        raw_facts = payload.get("accumulated_facts")
        facts = tuple(
            dict(fact)
            for fact in (raw_facts if isinstance(raw_facts, (list, tuple)) else ())
            if isinstance(fact, Mapping)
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
            # v1 snapshots stored the provider turn that produced the pending
            # permission. v2 stores the *next* provider turn to execute, which
            # avoids replaying identities after a cold resume.
            turn_index=(
                _nonnegative_int(payload.get("turn_index"))
                + (1 if schema_version == _LOOP_STATE_LEGACY_SCHEMA_VERSION else 0)
            ),
            onboarding_text_only_closeout=(
                payload.get("onboarding_text_only_closeout") is True
            ),
            proposal_text_only_closeout=(
                payload.get("proposal_text_only_closeout") is True
            ),
            bookkeeping_write_followup=(
                payload.get("bookkeeping_write_followup") is True
            ),
            resolved_max_tool_calls=resolved_max,
            accumulated_facts=facts,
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
            "bookkeeping_write_followup": self.bookkeeping_write_followup,
            "resolved_max_tool_calls": self.resolved_max_tool_calls,
            "accumulated_facts": [dict(fact) for fact in self.accumulated_facts],
            "response_items": [dict(item) for item in self.response_items],
        }


@dataclass(frozen=True, slots=True)
class _ScheduledTurnCompleted:
    result: ScheduledTurnResult


@dataclass(frozen=True, slots=True)
class _ScheduledTurnFailed:
    error: BaseException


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
        facts=event.facts,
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
    if call.tool_name == ASK_USER_QUESTION_TOOL_NAME:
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
    ) -> None:
        self._client = client
        self._tool_registry = tool_registry
        self._custom_tool_handlers = custom_tool_handlers or (
            tool_registry.custom_tool_handlers if tool_registry is not None else {}
        )
        self._tool_defs_by_name: dict[str, Any] = {}
        for tool_def in tool_registry.tool_defs if tool_registry is not None else ():
            self._tool_defs_by_name[tool_def.name] = tool_def
            for alias in tool_def.semantics.aliases:
                self._tool_defs_by_name[alias] = tool_def
        self._tool_policy_engine = (
            tool_policy_engine or build_default_tool_policy_engine()
        )
        self._request_ctx = (
            tool_registry.request_ctx
            if tool_registry is not None
            else ToolPoolRequest()
        )
        self._tool_permission_store = tool_permission_store
        self._tool_result_store = tool_result_store
        self._tool_runtime_state = tool_runtime_state or ToolRuntimeState()
        self._aggregate_result_budget_chars = aggregate_result_budget_chars
        self._tool_scheduler = ToolSchedulerV2(
            tool_runtime_state=self._tool_runtime_state,
            tool_result_store=self._tool_result_store,
            aggregate_result_budget_chars=self._aggregate_result_budget_chars,
            max_concurrency=scheduler_max_concurrency,
            record_discovered_tool_names=self._record_discovered_tool_names,
        )

    def _resolved_request_ctx(self) -> ToolPoolRequest:
        discovered_tool_names = frozenset(
            {
                *self._request_ctx.discovered_tool_names,
                *self._tool_runtime_state.discovered_tool_names,
            }
        )
        return ToolPoolRequest(
            provider=self._request_ctx.provider,
            model=self._request_ctx.model,
            route=self._request_ctx.route,
            mode=self._request_ctx.mode,
            enabled_tool_names=self._request_ctx.enabled_tool_names,
            disabled_tool_names=self._request_ctx.disabled_tool_names,
            discovered_tool_names=discovered_tool_names,
            allow_native_tools=self._request_ctx.allow_native_tools,
            automation_id=self._request_ctx.automation_id,
            automation_user_id=self._request_ctx.automation_user_id,
            automation_grants=self._request_ctx.automation_grants,
        )

    def _resolved_tools(
        self,
        fallback_tools: list[dict[str, Any]] | None,
        *,
        bookkeeping_write_followup: bool = False,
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
        if not bookkeeping_write_followup or resolved_tools is None:
            return resolved_tools
        visible_names = {
            *_BOOKKEEPING_WRITE_FOLLOWUP_TOOL_NAMES,
            *self._tool_runtime_state.discovered_tool_names,
        }
        return [
            tool
            for tool in resolved_tools
            if isinstance(tool.get("name"), str) and tool["name"] in visible_names
        ]

    def _record_discovered_tool_names(self, output: Any) -> None:
        if not isinstance(output, dict):
            return
        raw_names = output.get("discovered_tool_names")
        if not isinstance(raw_names, list):
            return
        for raw_name in raw_names:
            if not isinstance(raw_name, str) or not raw_name.strip():
                continue
            tool_def = self._tool_defs_by_name.get(raw_name.strip())
            if (
                tool_def is None
                or not tool_def.semantics.should_defer
                or tool_def.semantics.always_load
            ):
                continue
            self._tool_runtime_state.discovered_tool_names.add(tool_def.name)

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

            async def _fetch_handler(arguments: dict[str, Any]) -> dict[str, Any]:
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
        handler = self._resolve_handler(tool_name=item.tool_name, metadata=metadata)
        arguments = _parse_tool_arguments(item.arguments)
        tool_def = self._tool_defs_by_name.get(item.tool_name)
        resolved_request_ctx = self._resolved_request_ctx()

        permission: PermissionDecision | None = None
        is_concurrent_safe = True
        interrupt_behavior = "block"
        deadline_seconds: float | None = None

        if tool_def is not None:
            validator = tool_def.permissions.validate_input
            if validator is not None:
                arguments = validator(arguments)
            permission = self._tool_policy_engine.evaluate(
                ToolPermissionContext(
                    call_id=item.call_id,
                    tool_name=item.tool_name,
                    arguments=arguments,
                    tool_def=tool_def,
                    request_ctx=resolved_request_ctx,
                )
            )
            is_concurrent_safe = bool(
                tool_def.semantics.is_concurrent_safe(resolved_request_ctx)
            )
            interrupt_behavior = tool_def.semantics.interrupt_behavior
            deadline_seconds = tool_def.semantics.deadline_seconds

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
            tool_name=item.tool_name,
            arguments=arguments,
            tool_def=tool_def,
            handler=handler,
            permission=permission,
            is_concurrent_safe=is_concurrent_safe,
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
        accumulated_facts = [
            dict(fact)
            for fact in (
                restored_loop_state.accumulated_facts
                if restored_loop_state is not None
                else ()
            )
        ]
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
        bookkeeping_write_followup = bool(
            restored_loop_state is not None
            and restored_loop_state.bookkeeping_write_followup
        )
        final_response_identity: dict[str, Any] | None = None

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
            resolved_tools = (
                None
                if text_only_closeout
                else self._resolved_tools(
                    tools,
                    bookkeeping_write_followup=bookkeeping_write_followup,
                )
            )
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
            if proposal_text_only_closeout and request_provider == "glm":
                request_extra_body = _proposal_closeout_extra_body(extra_body)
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
            response_text_chunks: list[str] = []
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
            async for item in stream:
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
                        final_text = item.text or "".join(chunks)
                        if final_text:
                            yield RuntimeTextDelta(text=final_text)
                        final_completed_items.add(item.item_id)
                        final_item_id = item.item_id
                        final_output_index = item.output_index
                    continue

                if isinstance(item, ResponseTextDelta):
                    response_text_chunks.append(item.text)
                    continue

                if isinstance(item, ResponseReasoningDelta):
                    yield RuntimeReasoningDelta(text=item.text)
                    continue

                if isinstance(item, ResponseReasoningUpdate):
                    yield RuntimeReasoning(reasoning_tokens=item.reasoning_tokens)
                    continue

                if isinstance(item, ResponseToolCall):
                    buffered_tool_calls.append(
                        self._buffer_tool_call(
                            item,
                            metadata=metadata,
                            index=len(buffered_tool_calls),
                            provider_turn=turn_index,
                        )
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
                text = "".join(chunks)
                if text:
                    yield RuntimeTextDelta(text=text)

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
                    yield RuntimeAssistantMessage(
                        item_id=commentary_item_id,
                        phase="commentary",
                        text=commentary_text,
                        output_index=commentary_output_index,
                    )
            else:
                for text in response_text_chunks:
                    yield RuntimeTextDelta(text=text)
                if "".join(response_text_chunks).strip():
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
                            tool_name=call.tool_name,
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
                bookkeeping_write_followup=bookkeeping_write_followup,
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
                        tool_name=call.tool_name,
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
                if (
                    resolved_max_tool_calls is not None
                    and executed_tool_call_count + len(buffered_tool_calls)
                    > resolved_max_tool_calls
                ):
                    if not (
                        metadata is not None
                        and metadata.get("current_route") == "/onboarding"
                    ):
                        raise RuntimeError("Tool call limit exceeded")
                    pending_tool_outputs.extend(
                        _onboarding_tool_limit_output(call)
                        for call in buffered_tool_calls
                    )
                    onboarding_text_only_closeout = True
                else:
                    executed_tool_call_count += len(buffered_tool_calls)
                    session_id = turn_runtime_metadata.get("session_id")
                    bookkeeping_write_candidate = (
                        _is_bookkeeping_write_suggestion_batch(
                            tuple(buffered_tool_calls)
                        )
                    )
                    bookkeeping_write_results_ok = True
                    async for scheduler_event in self._stream_scheduled_turn(
                        tuple(buffered_tool_calls),
                        session_id=session_id,
                    ):
                        if isinstance(scheduler_event, _ScheduledTurnCompleted):
                            turn_result = scheduler_event.result
                            continue
                        if isinstance(scheduler_event, SchedulerToolResult):
                            if (
                                isinstance(scheduler_event.output, Mapping)
                                and scheduler_event.output.get("error") is True
                            ):
                                bookkeeping_write_results_ok = False
                            self._refresh_onboarding_tool_scope(scheduler_event)
                            closeout_kind = _successful_text_only_transition_kind(
                                scheduler_event
                            )
                            if closeout_kind == "onboarding":
                                onboarding_text_only_closeout = True
                            elif closeout_kind == "proposal":
                                proposal_text_only_closeout = True
                            for fact in scheduler_event.facts or ():
                                if isinstance(fact, dict):
                                    accumulated_facts.append(dict(fact))
                        yield _runtime_event_from_scheduler(scheduler_event)
                    if turn_result is None:
                        raise RuntimeError(
                            "Tool scheduler stream completed without a result"
                        )
                    if bookkeeping_write_candidate and bookkeeping_write_results_ok:
                        bookkeeping_write_followup = True
                    pending_tool_outputs.extend(turn_result.pending_tool_outputs)
                    pending_permission_requests.extend(
                        turn_result.pending_permission_requests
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
                    bookkeeping_write_followup=bookkeeping_write_followup,
                    resolved_max_tool_calls=resolved_max_tool_calls,
                    accumulated_facts=tuple(accumulated_facts),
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
                            tool_name=str(pending_permission["tool_name"]),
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
                                    tool_name=call.tool_name,
                                    arguments=dict(call.arguments),
                                    item_id=call.item_id,
                                    output_index=call.output_index,
                                    provider_turn=call.provider_turn,
                                    raw_arguments=call.raw_arguments,
                                )
                                for call in deferred_calls
                            ),
                            collected_facts=tuple(accumulated_facts),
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
                    tool_name=pending_call.tool_name,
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
                                tool_name=pending_call.tool_name,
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
                        if isinstance(scheduler_event, SchedulerToolResult):
                            self._refresh_onboarding_tool_scope(scheduler_event)
                            closeout_kind = _successful_text_only_transition_kind(
                                scheduler_event
                            )
                            if closeout_kind == "onboarding":
                                onboarding_text_only_closeout = True
                            elif closeout_kind == "proposal":
                                proposal_text_only_closeout = True
                            for fact in scheduler_event.facts or ():
                                if isinstance(fact, dict):
                                    accumulated_facts.append(dict(fact))
                        yield _runtime_event_from_scheduler(scheduler_event)
                    if active_turn_result is None:
                        raise RuntimeError(
                            "Tool scheduler stream completed without a result"
                        )
                    pending_tool_outputs.extend(active_turn_result.pending_tool_outputs)
                    pending_permission_requests.extend(
                        active_turn_result.pending_permission_requests
                    )
                if (
                    resolution.approved
                    and pending_call.tool_name == ASK_USER_QUESTION_TOOL_NAME
                ):
                    executed_tool_call_count = len(deferred_calls)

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

            yield RuntimeCompleted(
                response_id=last_completed.response_id,
                usage=accumulated_usage,
                response_items=tuple(rollout_response_items),
                final_response_identity=final_response_identity,
            )
            return
