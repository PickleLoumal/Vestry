from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolDef,
    ToolDisplaySpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_pool import ToolRegistry
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import (
    get_langgraph_chat_service,
    get_proposal_service,
    get_tool_definition_registry,
)
from vestry.presentation.routers import agents
from vestry.runtime import (
    AnswerDeltaEvent,
    RunCompletedEvent,
    RunOutput,
    ToolPermissionResolvedEvent,
)


def _agents_app() -> FastAPI:
    app = FastAPI()
    app.include_router(agents.router, prefix="/agents")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="dev-token",
        display_name=None,
        avatar_url=None,
        is_admin=True,
    )
    return app


def _proposal_record(status: str = "pending") -> dict[str, object]:
    return {
        "proposal_id": "prop_123",
        "session_id": "sess-1",
        "actor": "dev-token",
        "action_type": "create_transaction",
        "summary": "Record Tokyo hotel expense",
        "details": {"currency": "HKD"},
        "impact_snapshot": {"cash_delta": -88.2},
        "payload": {"amount": 88.2, "description": "Tokyo hotel"},
        "status": status,
        "created_at": "2026-03-26T12:00:00Z",
        "approved_at": "2026-03-26T12:01:00Z" if status == "approved" else None,
        "executed_at": "2026-03-26T12:01:00Z" if status == "approved" else None,
        "execution_result": {"transaction_id": "tx_123", "success": True}
        if status == "approved"
        else None,
    }


def _tool_registry_fixture() -> ToolRegistry:
    async def read_handler(arguments: dict[str, object]) -> dict[str, object]:
        return {
            "summary": f"Read {arguments.get('query', 'default')}",
            "value": 42,
            "facts": [{"id": "fact_1", "value": 42}],
        }

    async def write_handler(_arguments: dict[str, object]) -> dict[str, object]:
        return {"summary": "Should not execute"}

    return ToolRegistry(
        tool_defs=(
            ToolDef(
                name="sample_read",
                input_schema={
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "default": "default",
                        }
                    },
                    "required": ["query"],
                    "additionalProperties": False,
                },
                handler=read_handler,
                description_builder="Read-only fixture tool.",
                display=ToolDisplaySpec(
                    user_facing_name="Sample Read",
                    group="quant",
                ),
            ),
            ToolDef(
                name="sample_write",
                input_schema={"type": "object", "properties": {}},
                handler=write_handler,
                description_builder="Write fixture tool.",
                semantics=ToolSemanticsSpec(is_read_only=lambda _ctx: False),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Write",
                    group="proposal",
                ),
            ),
            ToolDef(
                name="sample_proposal",
                input_schema={"type": "object", "properties": {}},
                handler=write_handler,
                description_builder="Proposal fixture tool.",
                display=ToolDisplaySpec(
                    user_facing_name="Sample Proposal",
                    group="proposal",
                    result_kind="approval",
                ),
            ),
            ToolDef(
                name="sample_deferred",
                input_schema={"type": "object", "properties": {}},
                handler=read_handler,
                description_builder="Deferred fixture tool.",
                semantics=ToolSemanticsSpec(should_defer=True),
                display=ToolDisplaySpec(
                    user_facing_name="Sample Deferred",
                    group="risk",
                ),
            ),
            ToolDef(
                name="web_search",
                input_schema={},
                handler=NativeToolAdapter(name="web_search"),
                description_builder="Native search fixture.",
                display=ToolDisplaySpec(
                    user_facing_name="Web Search",
                    group="native",
                ),
            ),
        )
    )


def test_agents_approve_route_approves_proposal_via_service() -> None:
    class _ProposalService:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        async def approve_proposal(self, proposal_id: str, *, actor: str):
            self.calls.append((proposal_id, actor))
            return _proposal_record(status="approved")

    service = _ProposalService()
    app = _agents_app()
    app.dependency_overrides[get_proposal_service] = lambda: service
    client = TestClient(app)

    response = client.post(
        "/agents/approve",
        json={"proposal_id": "prop_123", "approved": True},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert service.calls == [("prop_123", "00000000-0000-0000-0000-000000000001")]
    body = response.json()
    assert body["proposal"]["proposal_id"] == "prop_123"
    assert body["proposal"]["status"] == "approved"
    assert body["proposal"]["execution_result"] == {
        "transaction_id": "tx_123",
        "success": True,
    }


def test_agents_approve_route_rejects_proposal_via_service() -> None:
    class _ProposalService:
        def __init__(self) -> None:
            self.calls: list[tuple[str, str]] = []

        async def reject_proposal(self, proposal_id: str, *, actor: str):
            self.calls.append((proposal_id, actor))
            return _proposal_record(status="rejected")

    service = _ProposalService()
    app = _agents_app()
    app.dependency_overrides[get_proposal_service] = lambda: service
    client = TestClient(app)

    response = client.post(
        "/agents/approve",
        json={"proposal_id": "prop_123", "approved": False},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert service.calls == [("prop_123", "00000000-0000-0000-0000-000000000001")]
    body = response.json()
    assert body["proposal"]["proposal_id"] == "prop_123"
    assert body["proposal"]["status"] == "rejected"


def test_agents_tool_permission_resolve_route_streams_runtime_events() -> None:
    class _ChatService:
        def __init__(self) -> None:
            self.calls: list[dict[str, object]] = []

        async def resolve_tool_permission_stream(
            self,
            *,
            session_id: str,
            call_id: str,
            approved: bool,
            actor: str,
            user_id: str | None = None,
            answers: dict[str, str] | None = None,
        ):
            del answers
            self.calls.append(
                {
                    "session_id": session_id,
                    "call_id": call_id,
                    "approved": approved,
                    "actor": actor,
                    "user_id": user_id,
                }
            )
            yield ToolPermissionResolvedEvent(
                run_id="run_perm_1",
                sequence=0,
                call_id=call_id,
                tool_name="propose_transaction",
                decision="allow",
            )
            yield AnswerDeltaEvent(
                run_id="run_perm_1",
                sequence=1,
                delta="Transaction recorded.",
            )
            yield RunCompletedEvent(
                run_id="run_perm_1",
                sequence=2,
                output=RunOutput(
                    answer={"format": "markdown", "text": "Transaction recorded."},
                    duration_ms=120,
                ),
            )

    chat_service = _ChatService()
    app = _agents_app()
    app.dependency_overrides[get_langgraph_chat_service] = lambda: chat_service
    client = TestClient(app)

    response = client.post(
        "/agents/tool-permissions/resolve/sse",
        json={
            "session_id": "sess-1",
            "call_id": "call_ask_1",
            "approved": True,
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    assert chat_service.calls == [
        {
            "session_id": "sess-1",
            "call_id": "call_ask_1",
            "approved": True,
            "actor": "00000000-0000-0000-0000-000000000001",
            "user_id": "00000000-0000-0000-0000-000000000001",
        }
    ]
    payload = response.text
    assert "event: tool_permission_resolved" in payload
    assert "event: answer_delta" in payload
    assert "event: run_completed" in payload


def test_agents_tools_catalog_lists_registry_and_execution_state() -> None:
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    response = client.get(
        "/agents/tools/catalog",
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    items = {item["name"]: item for item in response.json()["items"]}
    assert {
        "sample_read",
        "sample_write",
        "sample_proposal",
        "sample_deferred",
        "web_search",
    }.issubset(items)
    assert items["sample_read"]["is_executable"] is True
    assert items["sample_read"]["input_schema"]["required"] == ["query"]
    assert items["sample_deferred"]["should_defer"] is True
    assert items["sample_write"]["is_executable"] is False
    assert "write" in items["sample_write"]["disabled_reason"]
    assert items["sample_proposal"]["result_kind"] == "approval"
    assert items["sample_proposal"]["is_executable"] is False
    assert items["web_search"]["is_native"] is True
    assert items["web_search"]["is_executable"] is False


def test_agents_tools_execute_runs_read_only_handler() -> None:
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    response = client.post(
        "/agents/tools/execute",
        json={
            "tool_name": "sample_read",
            "arguments": {"query": "balance"},
        },
        headers={"Authorization": "Bearer dev-token"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["tool_name"] == "sample_read"
    assert body["status"] == "success"
    assert body["summary"] == "Read balance"
    assert body["output"]["value"] == 42
    assert body["facts"] == [{"id": "fact_1", "value": 42}]
    assert body["display"]["user_facing_name"] == "Sample Read"


def test_agents_tools_execute_rejects_non_executable_tools() -> None:
    app = _agents_app()
    app.dependency_overrides[get_tool_definition_registry] = _tool_registry_fixture
    client = TestClient(app)

    write_response = client.post(
        "/agents/tools/execute",
        json={"tool_name": "sample_write", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )
    native_response = client.post(
        "/agents/tools/execute",
        json={"tool_name": "web_search", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )
    missing_response = client.post(
        "/agents/tools/execute",
        json={"tool_name": "missing_tool", "arguments": {}},
        headers={"Authorization": "Bearer dev-token"},
    )

    assert write_response.status_code == 403
    assert "write" in write_response.json()["detail"]
    assert native_response.status_code == 403
    assert "Provider-native" in native_response.json()["detail"]
    assert missing_response.status_code == 404
