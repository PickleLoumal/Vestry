from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from vestry.orchestrator.langgraph.types import (
    GraphRunRequest,
    GraphRunResult,
    GraphRunStatus,
    ProviderCapabilities,
    ProviderName,
    ResolvedProvider,
    thaw_json_value,
)
from vestry.orchestrator.tool_contract import ToolDef, ToolSemanticsSpec
from vestry.orchestrator.tool_policy import (
    InMemoryToolPermissionStore,
    PendingToolPermission,
)
from vestry.orchestrator.tool_pool import build_langgraph_tool_pool_request
from vestry.orchestrator.tools import ResponseToolRegistry
from vestry.runtime import AnswerPayload, RunCompletedEvent, RunOutput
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
        completed = RunCompletedEvent(
            run_id=request.run_id,
            sequence=7,
            output=RunOutput(
                answer=AnswerPayload(
                    format="markdown",
                    text="已保存这条长期记忆。",
                ),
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
async def test_detached_permission_resume_executes_remember_tool() -> None:
    permission_store = InMemoryToolPermissionStore()
    permission_store.put(
        PendingToolPermission(
            session_id="sess-memory-1",
            actor="dev-token",
            call_id="call_remember_1",
            tool_name="remember",
            arguments={
                "memory_type": "financial_state",
                "title": "花呗逾期",
                "body": "花呗到期日为 2026-04-08, 应还 CNY 3,075.66。",
            },
            previous_response_id="resp_pending_memory",
            provider="xai",
            provider_model="grok-test",
            prepared_outputs=(),
            collected_facts=(),
            original_query="记住我的花呗仍逾期",
            run_id="run-original-memory-1",
        )
    )
    remember_calls: list[dict[str, object]] = []

    async def remember_handler(arguments: dict[str, object]) -> dict[str, object]:
        remember_calls.append(arguments)
        return {
            "ok": True,
            "op": "create",
            "memory_id": "mem-1",
            "memory_type": "financial_state",
            "title": arguments["title"],
            "message": "Updating Memory",
        }

    registry = ResponseToolRegistry(
        tools=[],
        custom_tool_handlers={"remember": remember_handler},
        tool_defs=(
            ToolDef(
                name="remember",
                input_schema={"type": "object", "properties": {}},
                handler=remember_handler,
                description_builder="Save a long-term curated memory.",
                semantics=ToolSemanticsSpec(requires_user_interaction=True),
            ),
        ),
        request_ctx=build_langgraph_tool_pool_request(
            provider="xai",
            model="grok-test",
        ),
    )
    runtime = _FakeRuntimeService()
    memory = SimpleNamespace(store_interaction=AsyncMock())
    service = LangGraphChatService(
        runtime_service=runtime,  # type: ignore[arg-type]
        memory_service=memory,  # type: ignore[arg-type]
        tool_permission_store=permission_store,
        tool_registry_factory=lambda _request_ctx: registry,
    )

    events = [
        event
        async for event in service.stream_tool_permission_continuation(
            session_id="sess-memory-1",
            call_id="call_remember_1",
            approved=True,
            actor="dev-token",
            user_id="dev-token",
        )
    ]

    assert [event.event for event in events] == [
        "tool_permission_resolved",
        "tool_call",
        "tool_result",
        "run_completed",
    ]
    assert {event.run_id for event in events} == {"run-original-memory-1"}
    assert runtime.requests[0].run_id == "run-original-memory-1"
    assert remember_calls == [
        {
            "memory_type": "financial_state",
            "title": "花呗逾期",
            "body": "花呗到期日为 2026-04-08, 应还 CNY 3,075.66。",
        }
    ]
    resume = thaw_json_value(runtime.requests[0].metadata["tool_permission_resume"])
    assert resume["previous_response_id"] == "resp_pending_memory"
    function_output = resume["prepared_outputs"][0]
    assert function_output["call_id"] == "call_remember_1"
    assert json.loads(function_output["output"])["ok"] is True
    with pytest.raises(KeyError):
        permission_store.get(
            session_id="sess-memory-1",
            call_id="call_remember_1",
            actor="dev-token",
        )
    memory.store_interaction.assert_awaited_once()
    stored = memory.store_interaction.await_args.args[0]
    assert stored.session_id == "sess-memory-1"
    assert stored.query == "记住我的花呗仍逾期"
    assert stored.tools_used == ["remember"]
