from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field, replace
from typing import Any, Literal

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    merge_user_answers_into_arguments,
)
from vestry.orchestrator.tool_outcome import ToolOutcomeAdapter
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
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
    SchedulerPermissionRequest,
    SchedulerPermissionResolved,
    SchedulerToolResult,
    SchedulerToolStart,
    ToolSchedulerV2,
)
from vestry.orchestrator.tools import ResponseToolRegistry

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]

_ONBOARDING_TRANSITION_RESULT_KIND_BY_TOOL = {
    "onboarding_stage_review": "onboarding_stage_review",
    "onboarding_complete": "onboarding_completion",
}


def _successful_onboarding_transition(event: SchedulerToolResult) -> bool:
    expected_kind = _ONBOARDING_TRANSITION_RESULT_KIND_BY_TOOL.get(event.tool_name)
    if expected_kind is None:
        return False
    if not isinstance(event.output, dict):
        return False
    return (
        event.output.get("error") is not True
        and event.output.get("kind") == expected_kind
    )


def _onboarding_tool_limit_output(call: BufferedToolCall) -> dict[str, Any]:
    return ToolOutcomeAdapter.function_call_output(
        call_id=call.call_id,
        output={
            "kind": "onboarding_tool_limit_reached",
            "status": "not_executed",
            "summary": "No further onboarding actions were executed in this turn.",
            "instruction": (
                "Give the user a concise progress update and ask them to continue "
                "in a new message. Do not call any more tools in this turn."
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
class RuntimeToolStart:
    call_id: str
    tool_name: str
    is_native: bool
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RuntimeToolPermissionRequest:
    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str | None = None
    matched_rule: str | None = None


@dataclass(frozen=True, slots=True)
class RuntimeToolPermissionResolved:
    call_id: str
    tool_name: str
    decision: str
    reason: str | None = None
    matched_rule: str | None = None


@dataclass(frozen=True, slots=True)
class RuntimeToolEnd:
    call_id: str
    tool_name: str
    is_native: bool
    summary: str
    output: Any
    duration_ms: int
    facts: list[dict[str, Any]] | None = None


@dataclass(frozen=True, slots=True)
class RuntimeTextDelta:
    text: str
    visibility: Literal["user", "transient"] = "user"


@dataclass(frozen=True, slots=True)
class RuntimeSource:
    url: str
    title: str | None = None
    source_type: str = "web"


@dataclass(frozen=True, slots=True)
class RuntimeCompleted:
    response_id: str
    usage: dict[str, int]


RuntimeEvent = (
    RuntimeReasoningDelta
    | RuntimeReasoning
    | RuntimeToolStart
    | RuntimeToolPermissionRequest
    | RuntimeToolPermissionResolved
    | RuntimeToolEnd
    | RuntimeTextDelta
    | RuntimeSource
    | RuntimeCompleted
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


def _call_with_resolution(
    call: BufferedToolCall,
    *,
    resolution: ToolPermissionResolution,
) -> BufferedToolCall:
    if call.tool_name == ASK_USER_QUESTION_TOOL_NAME:
        arguments = merge_user_answers_into_arguments(
            dict(call.arguments),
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
        self, fallback_tools: list[dict[str, Any]] | None
    ) -> list[dict[str, Any]] | None:
        if self._tool_registry is None or not self._tool_registry.tool_defs:
            return fallback_tools
        tool_pool = assemble_tool_pool(
            ToolRegistry(tool_defs=self._tool_registry.tool_defs),
            self._resolved_request_ctx(),
        )
        return list(tool_pool.rendered_tools)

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
        previous_response_id: str | None = None,
        extra_body: dict[str, Any] | None = None,
    ) -> AsyncGenerator[RuntimeEvent, None]:
        current_input = input
        current_previous_response_id = previous_response_id
        emitted_source_urls: set[str] = set()
        accumulated_facts: list[dict[str, Any]] = []
        accumulated_usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
        }
        resolved_max_tool_calls = max_tool_calls
        if (
            resolved_max_tool_calls is None
            and metadata is not None
            and metadata.get("current_route") == "/onboarding"
        ):
            resolved_max_tool_calls = 6
        executed_tool_call_count = 0
        turn_index = 0
        onboarding_text_only_closeout = False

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

            resolved_tools = (
                None
                if onboarding_text_only_closeout
                else self._resolved_tools(tools)
            )
            resolved_tool_choice = (
                None if onboarding_text_only_closeout else tool_choice
            )
            request_max_tool_calls = (
                None
                if onboarding_text_only_closeout
                else resolved_max_tool_calls
            )
            resolved_parallel_tool_calls = (
                None
                if onboarding_text_only_closeout
                else (
                    parallel_tool_calls
                    if parallel_tool_calls is not None
                    else (True if resolved_tools else None)
                )
            )
            stream = await self._client.create(
                model=model,
                input=current_input,
                tools=resolved_tools,
                include=include,
                reasoning=reasoning,
                instructions=turn_instructions,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                tool_choice=resolved_tool_choice,
                parallel_tool_calls=resolved_parallel_tool_calls,
                max_tool_calls=request_max_tool_calls,
                metadata=metadata,
                previous_response_id=current_previous_response_id,
                extra_body=extra_body,
                stream=True,
            )

            pending_tool_outputs: list[dict[str, Any]] = []
            pending_permission_requests: list[dict[str, Any]] = []
            buffered_tool_calls: list[BufferedToolCall] = []
            last_completed: ResponseCompleted | None = None
            async for item in stream:
                if isinstance(item, ResponseTextDelta):
                    yield RuntimeTextDelta(text=item.text)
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
                        )
                    )
                    continue

                if isinstance(item, ResponseCompleted):
                    last_completed = item
                    _add_token_usage(accumulated_usage, item.usage)
                    for source in item.sources:
                        if source.url in emitted_source_urls:
                            continue
                        emitted_source_urls.add(source.url)
                        yield RuntimeSource(
                            url=source.url,
                            title=source.title,
                            source_type=source.source_type,
                        )

            if last_completed is None:
                raise RuntimeError(
                    "Responses stream completed without terminal "
                    "ResponseCompleted event"
                )

            if buffered_tool_calls:
                turn_result = None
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
                    session_id = (
                        metadata.get("session_id") if metadata is not None else None
                    )
                    turn_result = await self._tool_scheduler.execute_turn(
                        tuple(buffered_tool_calls),
                        session_id=session_id,
                    )
                    pending_tool_outputs.extend(turn_result.pending_tool_outputs)
                    pending_permission_requests.extend(
                        turn_result.pending_permission_requests
                    )

                    for event in turn_result.events:
                        if not isinstance(event, SchedulerToolResult):
                            continue
                        if _successful_onboarding_transition(event):
                            onboarding_text_only_closeout = True
                        for fact in event.facts or ():
                            if isinstance(fact, dict):
                                accumulated_facts.append(dict(fact))

                if pending_permission_requests:
                    actor = metadata.get("actor") if metadata is not None else None
                    provider = (
                        metadata.get("provider") if metadata is not None else None
                    )
                    original_query = (
                        metadata.get("original_query") if metadata is not None else None
                    )
                    if not (
                        self._tool_permission_store is not None
                        and isinstance(session_id, str)
                        and session_id.strip()
                        and isinstance(actor, str)
                        and actor.strip()
                        and isinstance(provider, str)
                        and provider.strip()
                    ):
                        raise RuntimeError(
                            "Tool permission suspension is not configured"
                        )

                    prepared_outputs = tuple(
                        dict(output) for output in pending_tool_outputs
                    )
                    for pending_permission in pending_permission_requests:
                        runtime_metadata: dict[str, Any] = {
                            key: value
                            for key, value in (metadata or {}).items()
                            if key.startswith("automation_") or key == "current_route"
                        }
                        if self._request_ctx.automation_id is not None:
                            runtime_metadata["automation_id"] = (
                                self._request_ctx.automation_id
                            )
                            runtime_metadata["automation_enabled_tool_names"] = sorted(
                                self._request_ctx.enabled_tool_names
                            )
                            runtime_metadata["automation_grants"] = [
                                dict(grant)
                                for grant in self._request_ctx.automation_grants
                            ]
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
                                prepared_outputs=prepared_outputs,
                                collected_facts=tuple(accumulated_facts),
                                original_query=(
                                    original_query
                                    if isinstance(original_query, str)
                                    else None
                                ),
                                run_id=(metadata or {}).get("run_id"),
                                runtime_metadata=runtime_metadata or None,
                            )
                        )

                for event in turn_result.events if turn_result is not None else ():
                    if isinstance(event, SchedulerPermissionResolved):
                        yield RuntimeToolPermissionResolved(
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            decision=event.decision,
                            reason=event.reason,
                            matched_rule=event.matched_rule,
                        )
                        continue
                    if isinstance(event, SchedulerPermissionRequest):
                        yield RuntimeToolPermissionRequest(
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            arguments=event.arguments,
                            reason=event.reason,
                            matched_rule=event.matched_rule,
                        )
                        continue
                    if isinstance(event, SchedulerToolStart):
                        yield RuntimeToolStart(
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            is_native=False,
                            arguments=dict(event.arguments),
                        )
                        continue
                    if isinstance(event, SchedulerToolResult):
                        yield RuntimeToolEnd(
                            call_id=event.call_id,
                            tool_name=event.tool_name,
                            is_native=False,
                            summary=event.summary,
                            output=event.output,
                            duration_ms=event.duration_ms,
                            facts=event.facts,
                        )
                        continue

            if pending_permission_requests:
                session_id = (
                    metadata.get("session_id") if metadata is not None else None
                )
                actor = metadata.get("actor") if metadata is not None else None
                if not (
                    self._tool_permission_store is not None
                    and isinstance(session_id, str)
                    and session_id.strip()
                    and isinstance(actor, str)
                    and actor.strip()
                ):
                    raise RuntimeError("Tool permission suspension is not configured")

                pending_permission = pending_permission_requests[0]
                call_id = str(pending_permission["call_id"])
                resolution = await self._tool_permission_store.wait_for_resolution(
                    session_id=session_id,
                    call_id=call_id,
                    actor=actor,
                )
                pending_call = _find_buffered_call(buffered_tool_calls, call_id=call_id)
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
                )

                if resolution.approved:
                    resolved_call = _call_with_resolution(
                        pending_call,
                        resolution=resolution,
                    )
                    resolved_turn = await self._tool_scheduler.execute_turn(
                        (resolved_call,),
                        session_id=session_id,
                    )
                    pending_tool_outputs.extend(resolved_turn.pending_tool_outputs)
                    for event in resolved_turn.events:
                        if isinstance(event, SchedulerToolStart):
                            yield RuntimeToolStart(
                                call_id=event.call_id,
                                tool_name=event.tool_name,
                                is_native=False,
                                arguments=dict(event.arguments),
                            )
                            continue
                        if isinstance(event, SchedulerToolResult):
                            if _successful_onboarding_transition(event):
                                onboarding_text_only_closeout = True
                            for fact in event.facts or ():
                                if isinstance(fact, dict):
                                    accumulated_facts.append(dict(fact))
                            yield RuntimeToolEnd(
                                call_id=event.call_id,
                                tool_name=event.tool_name,
                                is_native=False,
                                summary=event.summary,
                                output=event.output,
                                duration_ms=event.duration_ms,
                                facts=event.facts,
                            )
                            continue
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

                current_input = pending_tool_outputs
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
            )
            return
