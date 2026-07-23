from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from vestry.automation.models import Automation, AutomationStatus
from vestry.automation.triggers import schedule_trigger
from vestry.ledger.business_date import actor_timezone_scope
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_policy import ToolPermissionContext
from vestry.orchestrator.tool_pool import ToolPoolRequest
from vestry.orchestrator.tools_automation import make_automation_tool_defs


def _defs(service: AsyncMock):
    return make_automation_tool_defs(service=service, catalog_provider=lambda: ())


def _permission_context(tool, *, mode: str, automation_id: str | None = None):
    return ToolPermissionContext(
        call_id="call-1",
        tool_name=tool.name,
        arguments={"action": "list"},
        tool_def=tool,
        request_ctx=ToolPoolRequest(
            provider="xai",
            model="grok-test",
            route="vestry_loop",
            mode=mode,
            automation_id=automation_id,
        ),
    )


def test_chat_can_query_and_confirm_management_but_attempt_cannot() -> None:
    query, manage, memory = _defs(AsyncMock())

    query_chat = query.permissions.check_permissions(
        _permission_context(query, mode="orchestrator")
    )
    manage_chat = manage.permissions.check_permissions(
        _permission_context(manage, mode="orchestrator")
    )
    query_attempt = query.permissions.check_permissions(
        _permission_context(query, mode="automation", automation_id="automation-1")
    )
    manage_attempt = manage.permissions.check_permissions(
        _permission_context(manage, mode="automation", automation_id="automation-1")
    )
    memory_chat = memory.permissions.check_permissions(
        _permission_context(memory, mode="orchestrator")
    )
    memory_attempt = memory.permissions.check_permissions(
        _permission_context(memory, mode="automation", automation_id="automation-1")
    )

    assert query_chat.decision == "passthrough"
    assert manage_chat.decision == "ask"
    assert query_attempt.decision == "deny"
    assert manage_attempt.decision == "deny"
    assert memory_chat.decision == "deny"
    assert memory_attempt.decision == "allow"


@pytest.mark.asyncio
async def test_chat_create_inherits_runtime_without_definition_session() -> None:
    automation_id = UUID("00000000-0000-0000-0000-000000000654")
    now = datetime(2026, 7, 10, tzinfo=timezone.utc)
    created = Automation(
        id=automation_id,
        user_id="user-1",
        name="Morning brief",
        instruction="Review upcoming obligations.",
        status=AutomationStatus.ACTIVE,
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * 1-5",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config={
            "provider": "xai",
            "model": "grok-4.3-latest",
        },
        created_at=now,
        updated_at=now,
    )
    service = AsyncMock()
    service.list_automations.return_value = []
    service.create_automation.return_value = created
    _query, manage, _memory = _defs(service)
    handler = manage.custom_handler
    assert handler is not None

    with (
        set_runtime_identity(
            user_id="user-1",
            session_id="chat-1",
            provider="xai",
            provider_model="grok-4.3-latest",
        ),
        actor_timezone_scope("Asia/Hong_Kong"),
    ):
        result = await handler(
            {
                "action": "create",
                "name": "Morning brief",
                "instruction": "Review upcoming obligations.",
                "triggers": schedule_trigger(
                    {
                        "kind": "cron",
                        "expression": "0 9 * * 1-5",
                        "timezone": "Asia/Hong_Kong",
                    }
                ),
                "provider": "untrusted-provider",
                "model": "untrusted-model",
            }
        )

    kwargs = service.create_automation.await_args.kwargs
    assert kwargs["user_id"] == "user-1"
    assert kwargs["triggers"]["root"]["schedule"]["timezone"] == "Asia/Hong_Kong"
    assert kwargs["execution_config"]["provider"] == "xai"
    assert kwargs["execution_config"]["model"] == "grok-4.3-latest"
    assert all("session" not in key for key in result["automation"])


@pytest.mark.asyncio
async def test_memory_append_uses_current_attempt_identity_only() -> None:
    service = AsyncMock()
    service.stage_memory_update.return_value.id = UUID(
        "00000000-0000-0000-0000-000000000777"
    )
    service.stage_memory_update.return_value.memory_status.value = "staged"
    _query, _manage, memory = _defs(service)
    handler = memory.custom_handler
    assert handler is not None

    with set_runtime_identity(
        user_id="user-1",
        session_id="attempt-chat-1",
        run_id="chat-run-1",
        automation_id="automation-1",
        automation_attempt_id="attempt-1",
    ):
        await handler({"bullets": ["Reconciled the cash-flow forecast."]})

    service.stage_memory_update.assert_awaited_once_with(
        chat_run_id="chat-run-1",
        bullets=["Reconciled the cash-flow forecast."],
    )
    assert set(memory.input_schema["properties"]) == {"bullets"}
