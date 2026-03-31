from __future__ import annotations

import json
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from vestry.infrastructure.clients.responses_types import (
    ResponseCompleted,
    ResponseReasoningDelta,
    ResponseReasoningUpdate,
    ResponseTextDelta,
    ResponseToolCall,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolPermission,
    PermissionDecision,
    ToolPermissionContext,
    ToolPolicyEngine,
    build_default_tool_policy_engine,
)
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tool_result_store import FileToolResultStore, prepare_tool_result
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tools import ResponseToolRegistry

ToolHandler = Callable[[dict[str, Any]], Awaitable[Any]]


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


def _serialize_tool_output(output: Any) -> str:
    return json.dumps(
        output,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )


def _tool_summary(tool_name: str, output: Any) -> str:
    if isinstance(output, dict):
        summary = output.get("summary")
        if isinstance(summary, str) and summary.strip():
            return summary.strip()
    return f"Completed {tool_name}"


def _tool_facts(output: Any) -> list[dict[str, Any]] | None:
    if not isinstance(output, dict):
        return None
    facts = output.get("facts")
    if not isinstance(facts, list):
        return None
    return [fact for fact in facts if isinstance(fact, dict)]


def _permission_output(
    *,
    tool_name: str,
    decision: PermissionDecision,
) -> dict[str, Any]:
    status = "pending" if decision.decision == "ask" else "resolved"
    payload: dict[str, Any] = {
        "kind": "tool_permission",
        "tool_name": tool_name,
        "decision": decision.decision,
        "status": status,
    }
    if decision.reason:
        payload["reason"] = decision.reason
    if decision.rule_id:
        payload["matched_rule"] = decision.rule_id
    return payload


def _permission_placeholder_text(
    pending_permissions: list[dict[str, Any]],
) -> str:
    if not pending_permissions:
        return "Approval required before continuing."
    first = pending_permissions[0]
    tool_name = first.get("tool_name")
    if isinstance(tool_name, str) and tool_name.strip():
        return f"Approval required before continuing with {tool_name}."
    return "Approval required before continuing."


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
    ) -> None:
        self._client = client
        self._tool_registry = tool_registry
        self._custom_tool_handlers = custom_tool_handlers or (
            tool_registry.custom_tool_handlers if tool_registry is not None else {}
        )
        self._tool_defs_by_name: dict[str, Any] = {}
        for tool_def in (tool_registry.tool_defs if tool_registry is not None else ()):
            self._tool_defs_by_name[tool_def.name] = tool_def
            for alias in tool_def.semantics.aliases:
                self._tool_defs_by_name[alias] = tool_def
        self._tool_policy_engine = tool_policy_engine or build_default_tool_policy_engine()
        self._request_ctx = (
            tool_registry.request_ctx if tool_registry is not None else ToolPoolRequest()
        )
        self._tool_permission_store = tool_permission_store
        self._tool_result_store = tool_result_store
        self._tool_runtime_state = tool_runtime_state or ToolRuntimeState()
        self._aggregate_result_budget_chars = aggregate_result_budget_chars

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
        if self._tool_result_store is None or not isinstance(session_id, str) or not session_id:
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
                    "Tool result fetch failed: "
                    f"{exc.__class__.__name__}: {exc}"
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
    ) -> AsyncGenerator[RuntimeEvent, None]:
        current_input = input
        current_previous_response_id = previous_response_id
        emitted_source_urls: set[str] = set()

        while True:
            yield RuntimeReasoning(reasoning_tokens=0)

            # xAI rejects instructions + previous_response_id together;
            # on follow-up turns the instructions are already embedded in
            # the response chain via previous_response_id.
            turn_instructions = (
                instructions if current_previous_response_id is None else None
            )

            stream = await self._client.create(
                model=model,
                input=current_input,
                tools=tools,
                include=include,
                reasoning=reasoning,
                instructions=turn_instructions,
                temperature=temperature,
                max_output_tokens=max_output_tokens,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
                max_tool_calls=max_tool_calls,
                metadata=metadata,
                previous_response_id=current_previous_response_id,
                stream=True,
            )

            pending_tool_outputs: list[dict[str, Any]] = []
            pending_permission_requests: list[dict[str, Any]] = []
            last_completed: ResponseCompleted | None = None
            turn_result_chars = 0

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
                    if item.tool_name == "tool_result_fetch":
                        async def _fetch_handler(arguments: dict[str, Any]) -> dict[str, Any]:
                            return await self._execute_tool_result_fetch(
                                arguments,
                                metadata=metadata,
                            )

                        handler: ToolHandler | None = _fetch_handler
                    else:
                        handler = self._custom_tool_handlers.get(item.tool_name)
                    if handler is None:
                        raise KeyError(f"No handler registered for tool {item.tool_name!r}")

                    arguments = _parse_tool_arguments(item.arguments)
                    tool_def = self._tool_defs_by_name.get(item.tool_name)
                    if tool_def is not None:
                        permission = self._tool_policy_engine.evaluate(
                            ToolPermissionContext(
                                call_id=item.call_id,
                                tool_name=item.tool_name,
                                arguments=arguments,
                                tool_def=tool_def,
                                request_ctx=self._request_ctx,
                            )
                        )
                        if permission.decision == "ask":
                            yield RuntimeToolPermissionRequest(
                                call_id=item.call_id,
                                tool_name=item.tool_name,
                                arguments=arguments,
                                reason=permission.reason,
                                matched_rule=permission.rule_id,
                            )
                            pending_permission_requests.append(
                                {
                                    "call_id": item.call_id,
                                    "tool_name": item.tool_name,
                                    "arguments": arguments,
                                    "reason": permission.reason,
                                    "matched_rule": permission.rule_id,
                                }
                            )
                            continue
                        if permission.decision == "deny":
                            yield RuntimeToolPermissionResolved(
                                call_id=item.call_id,
                                tool_name=item.tool_name,
                                decision="deny",
                                reason=permission.reason,
                                matched_rule=permission.rule_id,
                            )
                            pending_tool_outputs.append(
                                {
                                    "type": "function_call_output",
                                    "call_id": item.call_id,
                                    "output": _serialize_tool_output(
                                        _permission_output(
                                            tool_name=item.tool_name,
                                            decision=permission,
                                        )
                                    ),
                                }
                            )
                            continue
                        if permission.decision == "passthrough":
                            yield RuntimeToolPermissionResolved(
                                call_id=item.call_id,
                                tool_name=item.tool_name,
                                decision="passthrough",
                                reason=permission.reason,
                                matched_rule=permission.rule_id,
                            )

                    yield RuntimeToolStart(
                        call_id=item.call_id,
                        tool_name=item.tool_name,
                        is_native=False,
                    )

                    started_at = time.perf_counter()
                    output = await handler(arguments)
                    duration_ms = int((time.perf_counter() - started_at) * 1000)
                    summary = _tool_summary(item.tool_name, output)
                    facts = _tool_facts(output)
                    prepared_output = prepare_tool_result(
                        call_id=item.call_id,
                        tool_name=item.tool_name,
                        output=output,
                        tool_def=tool_def,
                        tool_result_store=self._tool_result_store,
                        tool_runtime_state=self._tool_runtime_state,
                        session_id=(
                            metadata.get("session_id")
                            if metadata is not None
                            else None
                        ),
                        current_turn_chars=turn_result_chars,
                        aggregate_budget_chars=self._aggregate_result_budget_chars,
                        summary=summary,
                    )
                    turn_result_chars += prepared_output.model_char_count

                    yield RuntimeToolEnd(
                        call_id=item.call_id,
                        tool_name=item.tool_name,
                        is_native=False,
                        summary=summary,
                        output=prepared_output.event_output,
                        duration_ms=duration_ms,
                        facts=facts,
                    )

                    pending_tool_outputs.append(
                        {
                            "type": "function_call_output",
                            "call_id": item.call_id,
                            "output": _serialize_tool_output(
                                prepared_output.model_output
                            ),
                        }
                    )
                    continue

                if isinstance(item, ResponseCompleted):
                    last_completed = item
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
                raise RuntimeError("Responses stream completed without terminal ResponseCompleted event")

            if pending_permission_requests:
                session_id = metadata.get("session_id") if metadata is not None else None
                actor = metadata.get("actor") if metadata is not None else None
                provider = metadata.get("provider") if metadata is not None else None

                if (
                    self._tool_permission_store is not None
                    and isinstance(session_id, str)
                    and session_id.strip()
                    and isinstance(actor, str)
                    and actor.strip()
                    and isinstance(provider, str)
                    and provider.strip()
                ):
                    prepared_outputs = tuple(dict(output) for output in pending_tool_outputs)
                    for pending_permission in pending_permission_requests:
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
                            )
                        )
                yield RuntimeTextDelta(
                    text=_permission_placeholder_text(pending_permission_requests)
                )
                yield RuntimeCompleted(
                    response_id=last_completed.response_id,
                    usage=last_completed.usage,
                )
                return

            if pending_tool_outputs:
                current_input = pending_tool_outputs
                current_previous_response_id = last_completed.response_id
                continue

            yield RuntimeCompleted(
                response_id=last_completed.response_id,
                usage=last_completed.usage,
            )
            return
