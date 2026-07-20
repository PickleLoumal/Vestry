from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.attribution import AnswerAttributor, AttributionRun
from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
    thaw_json_value,
)
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolDisplaySpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolInvocation,
    PendingToolPermission,
)
from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime import RunCompletedEvent, RunOutput
from vestry.runtime.chat_service import LangGraphChatService
from vestry.runtime.graph_service import GraphStreamUpdate


class _DummyClient:
    enabled = True

    async def close(self) -> None:
        return None

    async def create(self, **kwargs):
        return kwargs


class _FakeRuntimeService:
    def __init__(self) -> None:
        self.requests: list[GraphRunRequest] = []

    async def stream(self, request: GraphRunRequest):
        self.requests.append(request)
        answer = AnswerAttributor.compile(
            raw_markdown="已保存这条长期记忆。",
            evidence=AttributionRun.open(
                run_id=request.run_id,
                session_id=request.thread_id or request.run_id,
            ).freeze(),
        )
        completed = RunCompletedEvent(
            run_id=request.run_id,
            sequence=7,
            output=RunOutput(
                document=answer.document,
                attribution=answer.attribution,
                duration_ms=80,
            ),
        )
        yield GraphStreamUpdate(
            events=(completed,),
            result=GraphRunResult(
                request=request,
                provider=ResolvedProvider(
                    name=ProviderName.XAI,
                    model=request.provider_model or "grok-test",
                    client=_DummyClient(),
                    capabilities=ProviderCapabilities(
                        supports_request_metadata=True,
                        supports_reasoning_encryption=True,
                        supports_non_streaming=True,
                        supports_tool_resumption=True,
                    ),
                ),
                status=GraphRunStatus.COMPLETED,
                phase_history=(),
                events=(completed,),
                context={},
                output=completed.output,
                error=None,
            ),
        )


@pytest.mark.asyncio
async def test_detached_permission_resume_preserves_blockers_and_deferred_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.chat_service.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="Asia/Hong_Kong"),
    )
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-memory-1",
            actor="dev-token",
            call_id="call_remember_1",
            wire_tool_name="remember",
            effective_tool_name="remember",
            tool_ref="remember@1",
            arguments={
                "memory_type": "financial_state",
                "title": "花呗逾期",
                "body": "花呗到期日为 2026-04-08, 应还 CNY 3,075.66。",
            },
            item_id="fc-remember",
            output_index=0,
            provider_turn=1,
            raw_arguments='{"memory_type":"financial_state"}',
            previous_response_id="resp_pending_memory",
            provider="xai",
            provider_model="grok-test",
            continuation_state={
                "schema_version": 1,
                "provider": "xai_sdk",
                "messages": [{"role": "assistant", "tool_calls": ["call_remember_1"]}],
            },
            prepared_outputs=(),
            deferred_calls=(
                PendingToolInvocation(
                    index=1,
                    call_id="call_second_approval",
                    wire_tool_name="second_approval",
                    effective_tool_name="second_approval",
                    tool_ref="second_approval@1",
                    arguments={"amount": 12.5},
                    item_id="fc-second",
                    output_index=1,
                    provider_turn=1,
                    raw_arguments='{"amount":12.5}',
                ),
                PendingToolInvocation(
                    index=2,
                    call_id="call_read_after_remember",
                    wire_tool_name="read_after_remember",
                    effective_tool_name="read_after_remember",
                    tool_ref="read_after_remember@1",
                    arguments={"scope": "memory"},
                    item_id="fc-read",
                    output_index=2,
                    provider_turn=1,
                    raw_arguments='{"scope":"memory"}',
                ),
            ),
            attribution_snapshot=AttributionRun.open(
                run_id="run-original-memory-1",
                session_id="sess-memory-1",
            ).freeze().model_dump(mode="json"),
            original_query="记住我的花呗仍逾期",
            run_id="run-original-memory-1",
            runtime_metadata={
                "turn_resume_schema_version": 1,
                "session_id": "sess-memory-1",
                "actor": "dev-token",
                "user_id": "tenant-1",
                "surface": "agents.ws.edit",
                "provider": "xai",
                "provider_model": "grok-test",
                "provider_options": {"reasoning_effort": "high"},
                "current_route": "/accounts",
                "active_ledger_id": "ledger-1",
                "mentions": [
                    {
                        "type": "account",
                        "id": "account-1",
                        "label_snapshot": "Checking",
                    }
                ],
                "mentioned_account_ids": ["account-1"],
                "native_web_search_enabled": True,
                "parent_interaction_id": "parent-1",
                "branch_id": "branch-1",
                "branch_origin_id": "origin-1",
                "original_query": "记住我的花呗仍逾期",
            },
            loop_state={
                "schema_version": 3,
                "emitted_source_urls": ["https://example.com/source"],
                "emitted_source_count": 1,
                "accumulated_usage": {
                    "input_tokens": 20,
                    "output_tokens": 10,
                    "reasoning_tokens": 5,
                },
                "executed_tool_call_count": 3,
                "turn_index": 2,
                "onboarding_text_only_closeout": False,
                "resolved_max_tool_calls": 8,
                "response_items": [
                    {
                        "type": "function_call",
                        "call_id": "call_remember_1",
                        "tool_name": "remember",
                        "arguments": '{"memory_type":"financial_state"}',
                        "run_id": "run-original-memory-1",
                        "response_id": "resp_pending_memory",
                        "item_id": "fc-remember",
                        "output_index": 0,
                        "provider_turn": 1,
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_second_approval",
                        "tool_name": "second_approval",
                        "arguments": '{"amount":12.5}',
                        "run_id": "run-original-memory-1",
                        "response_id": "resp_pending_memory",
                        "item_id": "fc-second",
                        "output_index": 1,
                        "provider_turn": 1,
                    },
                    {
                        "type": "function_call",
                        "call_id": "call_read_after_remember",
                        "tool_name": "read_after_remember",
                        "arguments": '{"scope":"memory"}',
                        "run_id": "run-original-memory-1",
                        "response_id": "resp_pending_memory",
                        "item_id": "fc-read",
                        "output_index": 2,
                        "provider_turn": 1,
                    },
                ],
            },
        )
    )
    remember_calls: list[dict[str, object]] = []
    second_approval_calls: list[dict[str, object]] = []
    read_calls: list[dict[str, object]] = []
    handler_started = asyncio.Event()
    release_handler = asyncio.Event()
    checkpoint_started = asyncio.Event()
    release_checkpoint = asyncio.Event()

    async def remember_handler(arguments: dict[str, object]) -> dict[str, object]:
        remember_calls.append(arguments)
        handler_started.set()
        await release_handler.wait()
        return {
            "ok": True,
            "op": "create",
            "memory_id": "mem-1",
            "memory_type": "financial_state",
            "title": arguments["title"],
            "message": "Updating Memory",
        }

    async def read_after_remember_handler(
        arguments: dict[str, object],
    ) -> dict[str, object]:
        read_calls.append(arguments)
        return {"summary": "Read after remember", "scope": arguments["scope"]}

    async def second_approval_handler(
        arguments: dict[str, object],
    ) -> dict[str, object]:
        second_approval_calls.append(arguments)
        return {"summary": "Second action complete", "amount": arguments["amount"]}

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={
            "remember": remember_handler,
            "second_approval": second_approval_handler,
            "read_after_remember": read_after_remember_handler,
        },
        tool_defs=(
            ToolDef(
                name="remember",
                input_schema={"type": "object", "properties": {}},
                handler=remember_handler,
                description_builder="Save a long-term curated memory.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
                display=ToolDisplaySpec(
                    user_facing_name="Remember",
                    capability_kind="action",
                    interaction_kind="permission",
                ),
            ),
            ToolDef(
                name="second_approval",
                input_schema={"type": "object", "properties": {}},
                handler=second_approval_handler,
                description_builder="Run a second approved action.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
                display=ToolDisplaySpec(
                    user_facing_name="Second approval",
                    capability_kind="action",
                    interaction_kind="permission",
                ),
            ),
            ToolDef(
                name="read_after_remember",
                input_schema={"type": "object", "properties": {}},
                handler=read_after_remember_handler,
                description_builder="Read data after saving memory.",
                semantics=ToolSemanticsSpec(requires_user_interaction=False),
                display=ToolDisplaySpec(
                    user_facing_name="Read memory",
                    capability_kind="read",
                ),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(
            provider="xai",
            model="grok-test",
        ),
    )
    runtime = _FakeRuntimeService()

    async def persist_tool_continuation(**_kwargs: object) -> None:
        checkpoint_started.set()
        await release_checkpoint.wait()

    memory = SimpleNamespace(
        persist_tool_continuation=AsyncMock(
            side_effect=persist_tool_continuation,
        ),
        complete_tool_continuation=AsyncMock(return_value=True),
        store_interaction=AsyncMock(),
    )
    service = LangGraphChatService(
        runtime_service=runtime,  # type: ignore[arg-type]
        memory_service=memory,  # type: ignore[arg-type]
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
    )

    event_stream = service.stream_tool_permission_continuation(
        session_id="sess-memory-1",
        call_id="call_remember_1",
        approved=True,
        actor="dev-token",
        user_id="tenant-1",
    )
    resolved_event = await anext(event_stream)
    tool_call_event = await asyncio.wait_for(anext(event_stream), timeout=0.5)
    assert resolved_event.event == "tool_permission_resolved"
    assert tool_call_event.event == "tool_call"
    assert resolved_event.item_id == "fc-remember"
    assert resolved_event.output_index == 0
    assert resolved_event.provider_turn == 1
    assert tool_call_event.item_id == "fc-remember"
    await asyncio.wait_for(handler_started.wait(), timeout=0.5)
    assert not release_handler.is_set()

    release_handler.set()
    tool_result_event = await asyncio.wait_for(anext(event_stream), timeout=0.5)
    next_permission_task = asyncio.create_task(anext(event_stream))
    await asyncio.wait_for(checkpoint_started.wait(), timeout=0.5)
    # This is the click -> next-blocker crash window.  The public permission
    # event must remain unavailable until its durable checkpoint commits.
    assert not next_permission_task.done()
    release_checkpoint.set()
    next_permission_event = await asyncio.wait_for(
        next_permission_task,
        timeout=0.5,
    )
    first_completion = memory.complete_tool_continuation.await_args_list[0].kwargs
    assert first_completion["call_id"] == "call_remember_1"
    first_events = [
        resolved_event,
        tool_call_event,
        tool_result_event,
        next_permission_event,
    ]
    with pytest.raises(StopAsyncIteration):
        await anext(event_stream)

    assert [event.event for event in first_events] == [
        "tool_permission_resolved",
        "tool_call",
        "tool_result",
        "tool_permission_request",
    ]
    assert {event.run_id for event in first_events} == {"run-original-memory-1"}
    assert tool_result_event.item_id == "fc-remember"
    assert next_permission_event.item_id == "fc-second"
    assert next_permission_event.output_index == 1
    assert next_permission_event.provider_turn == 1
    assert runtime.requests == []
    next_pending = permission_store.get(
        session_id="sess-memory-1",
        call_id="call_second_approval",
        actor="dev-token",
    )
    assert [output["call_id"] for output in next_pending.prepared_outputs] == [
        "call_remember_1"
    ]
    assert [call.call_id for call in next_pending.deferred_calls] == [
        "call_read_after_remember"
    ]
    assert next_pending.attribution_snapshot is not None
    assert next_pending.attribution_snapshot["run_id"] == "run-original-memory-1"

    second_events = [
        event
        async for event in service.stream_tool_permission_continuation(
            session_id="sess-memory-1",
            call_id="call_second_approval",
            approved=True,
            actor="dev-token",
            user_id="tenant-1",
        )
    ]
    assert [event.event for event in second_events] == [
        "tool_permission_resolved",
        "tool_call",
        "tool_result",
        "tool_call",
        "tool_result",
        "run_completed",
    ]
    assert runtime.requests[0].run_id == "run-original-memory-1"
    assert remember_calls == [
        {
            "memory_type": "financial_state",
            "title": "花呗逾期",
            "body": "花呗到期日为 2026-04-08, 应还 CNY 3,075.66。",
        }
    ]
    assert second_approval_calls == [{"amount": 12.5}]
    assert read_calls == [{"scope": "memory"}]
    resume = thaw_json_value(runtime.requests[0].metadata["tool_permission_resume"])
    assert resume["previous_response_id"] == "resp_pending_memory"
    assert resume["continuation_state"] == {
        "schema_version": 1,
        "provider": "xai_sdk",
        "messages": [{"role": "assistant", "tool_calls": ["call_remember_1"]}],
    }
    assert resume["attribution_snapshot_before_permission"]["run_id"] == (
        "run-original-memory-1"
    )
    assert [
        function_output["call_id"]
        for function_output in resume["prepared_outputs"]
    ] == [
        "call_remember_1",
        "call_second_approval",
        "call_read_after_remember",
    ]
    assert json.loads(resume["prepared_outputs"][0]["output"])["ok"] is True
    assert resume["loop_state"]["turn_index"] == 2
    assert [
        item["type"] for item in resume["loop_state"]["response_items"]
    ] == [
        "function_call",
        "function_call",
        "function_call",
        "function_call_output",
        "function_call_output",
        "function_call_output",
    ]
    assert [
        item["call_id"]
        for item in resume["loop_state"]["response_items"]
        if item["type"] == "function_call_output"
    ] == [
        "call_remember_1",
        "call_second_approval",
        "call_read_after_remember",
    ]
    request_metadata = thaw_json_value(runtime.requests[0].metadata)
    assert request_metadata["provider_options"] == {"reasoning_effort": "high"}
    assert request_metadata["user_id"] == "tenant-1"
    assert request_metadata["surface"] == "agents.ws.edit"
    assert request_metadata["active_ledger_id"] == "ledger-1"
    assert request_metadata["mentioned_account_ids"] == ["account-1"]
    assert request_metadata["native_web_search_enabled"] is True
    assert request_metadata["parent_interaction_id"] == "parent-1"
    assert request_metadata["branch_id"] == "branch-1"
    assert request_metadata["branch_origin_id"] == "origin-1"
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-memory-1",
            call_id="call_remember_1",
            actor="dev-token",
        )
    assert memory.store_interaction.await_count == 2
    stored = memory.store_interaction.await_args_list[-1].args[0]
    assert stored.session_id == "sess-memory-1"
    assert stored.query == "记住我的花呗仍逾期"
    assert stored.tools_used == ["second_approval", "read_after_remember"]
    assert stored.parent_interaction_id == "parent-1"
    assert stored.branch_id == "branch-1"
    assert stored.branch_origin_id == "origin-1"


@pytest.mark.asyncio
async def test_onboarding_user_answer_starts_a_fresh_tool_call_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "vestry.runtime.chat_service.load_actor_provider_credentials",
        AsyncMock(return_value={}),
    )
    monkeypatch.setattr(
        "vestry.application.services.profiles.ProfileService.get_timezone",
        AsyncMock(return_value="Asia/Hong_Kong"),
    )
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-onboarding-1",
            actor="dev-token",
            call_id="call-risk-question",
            wire_tool_name="ask_user_question",
            effective_tool_name="ask_user_question",
            tool_ref="ask_user_question@1",
            arguments={
                "request_id": "call-risk-question",
                "questions": [
                    {
                        "question_id": "risk_posture",
                        "header": "风险偏好",
                        "question": "哪种态度最符合您的风险偏好?",
                        "multiSelect": False,
                        "options": [
                            {"label": "保守型", "description": "优先控制波动"},
                            {"label": "平衡型", "description": "平衡风险和增长"},
                        ],
                    }
                ],
            },
            previous_response_id="resp-risk-question",
            provider="xai",
            provider_model="grok-test",
            attribution_snapshot=AttributionRun.open(
                run_id="run-onboarding-1",
                session_id="sess-onboarding-1",
            ).freeze().model_dump(mode="json"),
            original_query="18-24岁",
            run_id="run-onboarding-1",
            runtime_metadata={
                "session_id": "sess-onboarding-1",
                "actor": "dev-token",
                "user_id": "tenant-1",
                "provider": "xai",
                "provider_model": "grok-test",
                "current_route": "/onboarding",
            },
            loop_state={
                "schema_version": 3,
                "accumulated_usage": {
                    "input_tokens": 20,
                    "output_tokens": 10,
                    "reasoning_tokens": 5,
                },
                "executed_tool_call_count": 6,
                "turn_index": 6,
                "onboarding_text_only_closeout": False,
                "resolved_max_tool_calls": 6,
                "response_items": [
                    {
                        "type": "function_call",
                        "call_id": "call-risk-question",
                        "tool_name": "ask_user_question",
                        "arguments": "{}",
                        "response_id": "resp-risk-question",
                    }
                ],
            },
        )
    )
    received_arguments: list[dict[str, object]] = []

    async def ask_user_question(arguments: dict[str, object]) -> dict[str, object]:
        received_arguments.append(arguments)
        return {"kind": "ask_user_question_result", "status": "answered"}

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={"ask_user_question": ask_user_question},
        tool_defs=(
            ToolDef(
                name="ask_user_question",
                input_schema={"type": "object", "properties": {}},
                handler=ask_user_question,
                description_builder="Ask an onboarding question.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
                display=ToolDisplaySpec(
                    user_facing_name="Onboarding question",
                    capability_kind="action",
                    interaction_kind="question",
                ),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(
            provider="xai",
            model="grok-test",
        ),
    )
    runtime = _FakeRuntimeService()
    memory = SimpleNamespace(
        complete_tool_continuation=AsyncMock(return_value=True),
        store_interaction=AsyncMock(),
    )
    service = LangGraphChatService(
        runtime_service=runtime,  # type: ignore[arg-type]
        memory_service=memory,  # type: ignore[arg-type]
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
    )

    events = [
        event
        async for event in service.stream_tool_permission_continuation(
            session_id="sess-onboarding-1",
            call_id="call-risk-question",
            approved=True,
            actor="dev-token",
            user_id="tenant-1",
            answers={"哪种态度最符合您的风险偏好?": "保守型"},
        )
    ]

    assert events[-1].event == "run_completed"
    assert list(received_arguments[0]["answers"].values()) == ["保守型"]
    resume = thaw_json_value(runtime.requests[0].metadata["tool_permission_resume"])
    assert resume["loop_state"]["executed_tool_call_count"] == 0
