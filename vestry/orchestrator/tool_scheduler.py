from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Callable, Literal

from vestry.orchestrator.ask_user_question import (
    ASK_USER_QUESTION_TOOL_NAME,
    normalize_ask_user_question_arguments,
)
from vestry.orchestrator.tool_contract import ToolDef, ToolHandler
from vestry.orchestrator.tool_policy import PermissionDecision
from vestry.orchestrator.tool_result_store import FileToolResultStore, prepare_tool_result
from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.runtime.skills.hooks import SkillHookEngine, get_skill_hook_engine


@dataclass(frozen=True, slots=True)
class BufferedToolCall:
    index: int
    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    tool_def: ToolDef | None
    handler: ToolHandler
    permission: PermissionDecision | None
    is_concurrent_safe: bool | None = None
    interrupt_behavior: Literal["cancel", "block"] | None = None
    deadline_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class SchedulerPermissionResolved:
    call_id: str
    tool_name: str
    decision: str
    reason: str | None = None
    matched_rule: str | None = None


@dataclass(frozen=True, slots=True)
class SchedulerPermissionRequest:
    call_id: str
    tool_name: str
    arguments: dict[str, Any]
    reason: str | None = None
    matched_rule: str | None = None


@dataclass(frozen=True, slots=True)
class SchedulerToolStart:
    call_id: str
    tool_name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class SchedulerToolResult:
    call_id: str
    tool_name: str
    summary: str
    output: Any
    model_output: Any
    duration_ms: int
    facts: list[dict[str, Any]] | None = None


SchedulerEvent = (
    SchedulerPermissionResolved
    | SchedulerPermissionRequest
    | SchedulerToolStart
    | SchedulerToolResult
)


@dataclass(frozen=True, slots=True)
class ScheduledTurnResult:
    events: tuple[SchedulerEvent, ...]
    pending_tool_outputs: tuple[dict[str, Any], ...]
    pending_permission_requests: tuple[dict[str, Any], ...]
    turn_result_chars: int


@dataclass(frozen=True, slots=True)
class _RawToolExecution:
    call: BufferedToolCall
    output: Any
    duration_ms: int


class ToolSchedulerV2:
    def __init__(
        self,
        *,
        tool_runtime_state: ToolRuntimeState,
        tool_result_store: FileToolResultStore | None = None,
        aggregate_result_budget_chars: int | None = 60_000,
        max_concurrency: int = 4,
        record_discovered_tool_names: Callable[[Any], None] | None = None,
        skill_hook_engine: SkillHookEngine | None = None,
    ) -> None:
        self._tool_runtime_state = tool_runtime_state
        self._tool_result_store = tool_result_store
        self._aggregate_result_budget_chars = aggregate_result_budget_chars
        self._max_concurrency = max(1, max_concurrency)
        self._record_discovered_tool_names = record_discovered_tool_names
        self._skill_hook_engine = skill_hook_engine or get_skill_hook_engine()

    async def execute_turn(
        self,
        calls: tuple[BufferedToolCall, ...],
        *,
        session_id: str | None,
    ) -> ScheduledTurnResult:
        cv_token = set_active_tool_runtime_state(self._tool_runtime_state)
        try:
            return await self._execute_turn_body(calls, session_id=session_id)
        finally:
            reset_active_tool_runtime_state(cv_token)

    async def _execute_turn_body(
        self,
        calls: tuple[BufferedToolCall, ...],
        *,
        session_id: str | None,
    ) -> ScheduledTurnResult:
        pending_output_map: dict[str, dict[str, Any]] = {}
        pending_permission_requests: list[dict[str, Any]] = []
        ordered_events: list[SchedulerEvent] = []
        turn_result_chars = 0
        index = 0
        while index < len(calls):
            call = calls[index]
            if _should_defer_proposal_until_after_ask(call, calls[index + 1 :]):
                index += 1
                continue
            permission = call.permission

            if permission is not None and permission.decision == "deny":
                ordered_events.append(
                    SchedulerPermissionResolved(
                        call_id=call.call_id,
                        tool_name=call.tool_name,
                        decision="deny",
                        reason=permission.reason,
                        matched_rule=permission.rule_id,
                    )
                )
                pending_output_map[call.call_id] = {
                    "type": "function_call_output",
                    "call_id": call.call_id,
                    "output": _serialize_tool_output(
                        _permission_output(
                            tool_name=call.tool_name,
                            decision=permission,
                        )
                    ),
                }
                index += 1
                continue

            if permission is not None and permission.decision == "ask":
                try:
                    request_arguments = _normalize_permission_request_arguments(call)
                except Exception as exc:
                    ordered_events.append(
                        SchedulerToolStart(
                            call_id=call.call_id,
                            tool_name=call.tool_name,
                            arguments=dict(call.arguments),
                        )
                    )
                    turn_result_chars = self._record_raw_result(
                        _RawToolExecution(
                            call=call,
                            output=_execution_error_output(call.tool_name, exc),
                            duration_ms=0,
                        ),
                        ordered_events=ordered_events,
                        output_map=pending_output_map,
                        session_id=session_id,
                        current_turn_chars=turn_result_chars,
                    )
                    index += 1
                    continue
                request = {
                    "call_id": call.call_id,
                    "tool_name": call.tool_name,
                    "arguments": request_arguments,
                    "reason": permission.reason,
                    "matched_rule": permission.rule_id,
                }
                pending_permission_requests.append(request)
                ordered_events.append(
                    SchedulerPermissionRequest(
                        call_id=call.call_id,
                        tool_name=call.tool_name,
                        arguments=request_arguments,
                        reason=permission.reason,
                        matched_rule=permission.rule_id,
                    )
                )
                break

            group = [call]
            index += 1
            current_is_concurrent_safe = _is_concurrent_safe(call)
            while index < len(calls):
                next_call = calls[index]
                next_permission = next_call.permission
                if next_permission is not None and next_permission.decision in {"ask", "deny"}:
                    break
                if _is_concurrent_safe(next_call) != current_is_concurrent_safe:
                    break
                group.append(next_call)
                index += 1

            next_permission = calls[index].permission if index < len(calls) else None
            has_upcoming_ask = (
                next_permission is not None and next_permission.decision == "ask"
            )
            group_events, group_outputs, turn_result_chars = await self._execute_ready_group(
                tuple(group),
                session_id=session_id,
                current_turn_chars=turn_result_chars,
                has_permission_interrupt=has_upcoming_ask,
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
            turn_result_chars=turn_result_chars,
        )

    async def _execute_ready_group(
        self,
        group: tuple[BufferedToolCall, ...],
        *,
        session_id: str | None,
        current_turn_chars: int,
        has_permission_interrupt: bool,
    ) -> tuple[list[SchedulerEvent], dict[str, dict[str, Any]], int]:
        ordered_events: list[SchedulerEvent] = []
        output_map: dict[str, dict[str, Any]] = {}

        if group and _is_concurrent_safe(group[0]):
            for call in group:
                permission = call.permission
                if permission is not None and permission.decision == "passthrough":
                    ordered_events.append(
                        SchedulerPermissionResolved(
                            call_id=call.call_id,
                            tool_name=call.tool_name,
                            decision="passthrough",
                            reason=permission.reason,
                            matched_rule=permission.rule_id,
                        )
                    )
            for call in group:
                ordered_events.append(
                    SchedulerToolStart(
                        call_id=call.call_id,
                        tool_name=call.tool_name,
                        arguments=dict(call.arguments),
                    )
                )
            raw_results = await self._execute_parallel_group(
                group,
                has_permission_interrupt=has_permission_interrupt,
            )
            for raw_result in raw_results:
                current_turn_chars = self._record_raw_result(
                    raw_result,
                    ordered_events=ordered_events,
                    output_map=output_map,
                    session_id=session_id,
                    current_turn_chars=current_turn_chars,
                )
            return ordered_events, output_map, current_turn_chars

        for call in group:
            permission = call.permission
            if permission is not None and permission.decision == "passthrough":
                ordered_events.append(
                    SchedulerPermissionResolved(
                        call_id=call.call_id,
                        tool_name=call.tool_name,
                        decision="passthrough",
                        reason=permission.reason,
                        matched_rule=permission.rule_id,
                    )
                )
            ordered_events.append(
                SchedulerToolStart(
                    call_id=call.call_id,
                    tool_name=call.tool_name,
                    arguments=dict(call.arguments),
                )
            )
            raw_result = await self._execute_call(
                call,
                cancel_on_interrupt=(
                    has_permission_interrupt
                    and _interrupt_behavior(call) == "cancel"
                ),
            )
            current_turn_chars = self._record_raw_result(
                raw_result,
                ordered_events=ordered_events,
                output_map=output_map,
                session_id=session_id,
                current_turn_chars=current_turn_chars,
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
    ) -> int:
        output = raw_result.output
        if self._record_discovered_tool_names is not None:
            self._record_discovered_tool_names(output)

        summary = _tool_summary(raw_result.call.tool_name, raw_result.output)
        facts = _tool_facts(raw_result.output)
        prepared_output = prepare_tool_result(
            call_id=raw_result.call.call_id,
            tool_name=raw_result.call.tool_name,
            output=raw_result.output,
            tool_def=raw_result.call.tool_def,
            tool_result_store=self._tool_result_store,
            tool_runtime_state=self._tool_runtime_state,
            session_id=session_id,
            current_turn_chars=current_turn_chars,
            aggregate_budget_chars=self._aggregate_result_budget_chars,
            summary=summary,
        )
        next_turn_chars = current_turn_chars + prepared_output.model_char_count
        ordered_events.append(
            SchedulerToolResult(
                call_id=raw_result.call.call_id,
                tool_name=raw_result.call.tool_name,
                summary=summary,
                output=prepared_output.event_output,
                model_output=prepared_output.model_output,
                duration_ms=raw_result.duration_ms,
                facts=facts,
            )
        )
        output_map[raw_result.call.call_id] = {
            "type": "function_call_output",
            "call_id": raw_result.call.call_id,
            "output": _serialize_tool_output(prepared_output.model_output),
        }
        return next_turn_chars

    async def _execute_parallel_group(
        self,
        group: tuple[BufferedToolCall, ...],
        *,
        has_permission_interrupt: bool,
    ) -> list[_RawToolExecution]:
        semaphore = asyncio.Semaphore(self._max_concurrency)

        async def _run(call: BufferedToolCall) -> _RawToolExecution:
            async with semaphore:
                return await self._execute_call(
                    call,
                    cancel_on_interrupt=(
                        has_permission_interrupt
                        and _interrupt_behavior(call) == "cancel"
                    ),
                )

        return list(await asyncio.gather(*(_run(call) for call in group)))

    async def _execute_call(
        self,
        call: BufferedToolCall,
        *,
        cancel_on_interrupt: bool,
    ) -> _RawToolExecution:
        started_at = time.perf_counter()

        decision = self._skill_hook_engine.pre_tool_call(
            call.tool_name,
            dict(call.arguments),
            state=self._tool_runtime_state,
        )
        if not decision.allow:
            duration_ms = int((time.perf_counter() - started_at) * 1000)
            blocked_output = decision.error_output or _skill_block_output(
                tool_name=call.tool_name,
                reason=decision.reason,
            )
            return _RawToolExecution(
                call=call,
                output=self._skill_hook_engine.post_tool_call(
                    call.tool_name,
                    blocked_output,
                    state=self._tool_runtime_state,
                ),
                duration_ms=duration_ms,
            )
        effective_arguments = (
            decision.modified_args
            if decision.modified_args is not None
            else call.arguments
        )

        if cancel_on_interrupt:
            task = asyncio.create_task(call.handler(effective_arguments))
            for _ in range(2):
                await asyncio.sleep(0)
                if task.done():
                    break
            if not task.done():
                task.cancel()
            try:
                output = await task
            except asyncio.CancelledError:
                duration_ms = int((time.perf_counter() - started_at) * 1000)
                return _RawToolExecution(
                    call=call,
                    output=self._skill_hook_engine.post_tool_call(
                        call.tool_name,
                        _cancelled_output(call.tool_name),
                        state=self._tool_runtime_state,
                    ),
                    duration_ms=duration_ms,
                )
            except Exception as exc:
                duration_ms = int((time.perf_counter() - started_at) * 1000)
                return _RawToolExecution(
                    call=call,
                    output=self._skill_hook_engine.post_tool_call(
                        call.tool_name,
                        _execution_error_output(call.tool_name, exc),
                        state=self._tool_runtime_state,
                    ),
                    duration_ms=duration_ms,
                )
            duration_ms = int((time.perf_counter() - started_at) * 1000)
            return _RawToolExecution(
                call=call,
                output=self._skill_hook_engine.post_tool_call(
                    call.tool_name,
                    output,
                    state=self._tool_runtime_state,
                ),
                duration_ms=duration_ms,
            )

        try:
            deadline_seconds = _deadline_seconds(call)
            if deadline_seconds is not None:
                output = await asyncio.wait_for(
                    call.handler(effective_arguments),
                    timeout=deadline_seconds,
                )
            else:
                output = await call.handler(effective_arguments)
        except asyncio.TimeoutError:
            output = _timeout_output(call.tool_name, deadline_seconds)
        except Exception as exc:
            output = _execution_error_output(call.tool_name, exc)

        duration_ms = int((time.perf_counter() - started_at) * 1000)
        return _RawToolExecution(
            call=call,
            output=self._skill_hook_engine.post_tool_call(
                call.tool_name,
                output,
                state=self._tool_runtime_state,
            ),
            duration_ms=duration_ms,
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


def _serialize_tool_output(output: Any) -> str:
    import json

    return json.dumps(
        output,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )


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


def _timeout_output(tool_name: str, deadline_seconds: float | None) -> dict[str, Any]:
    timeout_text = (
        f"{deadline_seconds:.2f}s"
        if isinstance(deadline_seconds, (int, float))
        else "the configured deadline"
    )
    return {
        "error": True,
        "kind": "tool_error",
        "error_code": "tool_timeout",
        "tool_name": tool_name,
        "summary": f"{tool_name} timed out after {timeout_text}.",
    }


def _cancelled_output(tool_name: str) -> dict[str, Any]:
    return {
        "error": True,
        "kind": "tool_error",
        "error_code": "tool_cancelled",
        "tool_name": tool_name,
        "summary": f"{tool_name} was cancelled because the turn was interrupted.",
    }


def _execution_error_output(tool_name: str, exc: Exception) -> dict[str, Any]:
    return {
        "error": True,
        "kind": "tool_error",
        "error_code": "tool_execution_failed",
        "tool_name": tool_name,
        "summary": f"{tool_name} failed: {exc.__class__.__name__}: {exc}",
    }


def _skill_block_output(*, tool_name: str, reason: str | None) -> dict[str, Any]:
    summary = (
        reason.strip()
        if isinstance(reason, str) and reason.strip()
        else (
            f"`{tool_name}` was blocked by the active skill's "
            "`allowed_tools` whitelist."
        )
    )
    return {
        "error": True,
        "kind": "tool_error",
        "error_code": "skill_tool_not_allowed",
        "tool_name": tool_name,
        "summary": summary,
    }


def _normalize_permission_request_arguments(call: BufferedToolCall) -> dict[str, Any]:
    if call.tool_name == ASK_USER_QUESTION_TOOL_NAME:
        return normalize_ask_user_question_arguments(call.arguments)
    return dict(call.arguments)


def _should_defer_proposal_until_after_ask(
    call: BufferedToolCall,
    remaining_calls: tuple[BufferedToolCall, ...],
) -> bool:
    if not _is_proposal_call(call):
        return False
    return any(candidate.tool_name == ASK_USER_QUESTION_TOOL_NAME for candidate in remaining_calls)


def _is_proposal_call(call: BufferedToolCall) -> bool:
    if call.tool_def is not None:
        if call.tool_def.display.group == "proposal":
            return True
        if call.tool_def.display.result_kind == "approval":
            return True
    return call.tool_name.startswith("propose_")


def _is_concurrent_safe(call: BufferedToolCall) -> bool:
    if call.is_concurrent_safe is not None:
        return call.is_concurrent_safe
    if call.tool_def is not None:
        return bool(call.tool_def.semantics.is_concurrent_safe(None))
    return True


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


__all__ = [
    "BufferedToolCall",
    "ScheduledTurnResult",
    "SchedulerEvent",
    "SchedulerPermissionRequest",
    "SchedulerPermissionResolved",
    "SchedulerToolResult",
    "SchedulerToolStart",
    "ToolSchedulerV2",
]
