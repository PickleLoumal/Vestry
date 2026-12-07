from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator

from vestry.attribution.run import AttributionRun
from vestry.automation.models import Automation, AutomationStatus
from vestry.automation.triggers import MAX_TRIGGER_WINDOW_SECONDS, schedule_trigger
from vestry.ledger.business_date import actor_timezone_scope
from vestry.orchestrator.runtime_context import set_runtime_identity
from vestry.orchestrator.tool_contract import (
    ToolDef,
    ToolDisplaySpec,
    ToolSemanticsSpec,
)
from vestry.orchestrator.tool_policy import ToolPermissionContext
from vestry.orchestrator.tool_pool import (
    ToolPoolRequest,
    ToolRegistry,
    compile_tool_execution_snapshot,
)
from vestry.orchestrator.tool_runtime_context import (
    reset_active_tool_runtime_state,
    set_active_tool_runtime_state,
)
from vestry.orchestrator.tool_runtime_handlers import build_runtime_tool_handlers
from vestry.orchestrator.tool_runtime_state import ToolRuntimeState
from vestry.orchestrator.tool_search import apply_catalog_exposure_policy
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


def test_automation_tool_contract_compiles_for_sidecar_startup() -> None:
    tool_defs = _defs(AsyncMock())

    snapshot = compile_tool_execution_snapshot(ToolRegistry(tool_defs))

    assert snapshot.get_tool_def("automation_manage") is not None
    for tool in tool_defs:
        assert "activity_title" in tool.render_tool()["parameters"]["properties"]
        assert "activity_title" not in tool.input_schema["properties"]


def test_automation_manage_uses_catalog_discovery_while_query_stays_direct() -> None:
    query, manage, _finalize = apply_catalog_exposure_policy(_defs(AsyncMock()))

    assert query.catalog.exposure == "direct"
    assert manage.catalog.exposure == "searchable"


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


def test_manage_schema_declares_the_canonical_trigger_ast() -> None:
    _query, manage, _memory = _defs(AsyncMock())
    schema = manage.input_schema
    assert schema is not None
    assert "already durable structured records" in manage.render_description()
    assert "Do not duplicate" in manage.render_description()

    properties = schema["properties"]
    assert "create" in properties["action"]["enum"]
    assert "anyOf" in schema
    trigger_schema = properties["triggers"]
    assert trigger_schema["required"] == ["version", "root"]
    assert trigger_schema["properties"]["root"] == {
        "$ref": "#/properties/triggers/$defs/triggerNode"
    }
    assert set(trigger_schema["$defs"]) == {
        "conditionNode",
        "cronSchedule",
        "intervalSchedule",
        "onceSchedule",
        "triggerNode",
    }
    condition_variants = trigger_schema["$defs"]["conditionNode"]["anyOf"]
    aggregate_windows = [
        variant["properties"]["window_seconds"]
        for variant in condition_variants
        if "window_seconds" in variant["properties"]
    ]
    trigger_variants = trigger_schema["$defs"]["triggerNode"]["anyOf"]
    group_windows = [
        variant["properties"]["window_seconds"]
        for variant in trigger_variants
        if "window_seconds" in variant["properties"]
    ]
    assert aggregate_windows + group_windows
    assert all(
        window["maximum"] == MAX_TRIGGER_WINDOW_SECONDS
        for window in aggregate_windows + group_windows
    )

    valid = {
        "action": "create",
        "name": "Morning brief",
        "instruction": "Review upcoming obligations.",
        "enabled_tool_names": [],
        "triggers": schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * 1-5",
            }
        ),
    }
    assert list(Draft202012Validator(schema).iter_errors(valid)) == []

    validator = Draft202012Validator(schema)
    for field, op, operand, accepted in [
        ("amount", "gte", "91.00", True),
        ("amount", "gte", "HKD 598", False),
        ("currency", "in", ["HKD"], True),
        ("currency", "in", "HKD", False),
        ("tags", "contains", "Daily Expenses", True),
        ("tags", "contains", ["Daily Expenses"], False),
    ]:
        condition = {"op": "compare", "field": field, "operator": op, "value": operand}
        trigger = {
            "kind": "event",
            "event_type": "ledger.transaction.created",
            "condition": condition,
        }
        request = {**valid, "triggers": {"version": 1, "root": trigger}}
        assert validator.is_valid(request) is accepted

    invalid_payloads = [
        {"action": "create"},
        {
            **valid,
            "triggers": schedule_trigger({"kind": "cron"}),
        },
        {
            **valid,
            "triggers": {
                "version": 1,
                "root": {"kind": "event"},
            },
        },
        {
            **valid,
            "triggers": {
                "version": 1,
                "root": {"op": "and", "children": [{}, {}]},
            },
        },
    ]
    for payload in invalid_payloads:
        assert list(Draft202012Validator(schema).iter_errors(payload))


@pytest.mark.asyncio
async def test_chat_create_inherits_runtime_without_definition_session() -> None:
    automation_id = UUID("00000000-0000-0000-0000-000000000654")
    now = datetime(2026, 7, 10, tzinfo=UTC)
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
            provider="deepseek",
            provider_model="deepseek-v4-flash-vision-exp",
            model_profile_id=("deepseek-v4-flash-vision-exp-effort-low"),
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
                    }
                ),
                "provider": "untrusted-provider",
                "model": "untrusted-model",
            }
        )

    kwargs = service.create_automation.await_args.kwargs
    assert kwargs["user_id"] == "user-1"
    assert kwargs["triggers"]["root"]["schedule"]["timezone"] == "Asia/Hong_Kong"
    assert kwargs["execution_config"]["provider"] == "deepseek"
    assert kwargs["execution_config"]["model"] == ("deepseek-v4-flash-vision-exp")
    assert kwargs["execution_config"]["options"] == {
        "mode": "deepseek-v4-flash-vision-exp-effort-low"
    }
    assert all("session" not in key for key in result["automation"])


@pytest.mark.asyncio
async def test_chat_update_drops_stale_mode_when_model_changes() -> None:
    automation_id = UUID("00000000-0000-0000-0000-000000000659")
    now = datetime(2026, 7, 10, tzinfo=UTC)
    current = Automation(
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
            "provider": "deepseek",
            "model": "deepseek-v4-flash-vision-exp",
            "options": {
                "mode": "deepseek-v4-flash-vision-exp-effort-low",
                "temperature": 0.2,
            },
        },
        created_at=now,
        updated_at=now,
    )
    service = AsyncMock()
    service.get_automation.return_value = current
    service.update_automation.return_value = current
    _query, manage, _memory = _defs(service)
    handler = manage.custom_handler
    assert handler is not None

    with set_runtime_identity(user_id="user-1", session_id="chat-1"):
        await handler(
            {
                "action": "update",
                "automation_id": str(automation_id),
                "model": "deepseek-v4-pro",
            }
        )

    config = service.update_automation.await_args.kwargs["changes"]["execution_config"]
    assert config == {
        "provider": "deepseek",
        "model": "deepseek-v4-pro",
        "options": {"temperature": 0.2},
    }


@pytest.mark.asyncio
async def test_chat_create_preserves_canonical_capability_name() -> None:
    automation_id = UUID("00000000-0000-0000-0000-000000000655")
    now = datetime(2026, 7, 10, tzinfo=UTC)
    created = Automation(
        id=automation_id,
        user_id="user-1",
        name="Recent spending",
        instruction="Review recent spending.",
        status=AutomationStatus.ACTIVE,
        triggers=schedule_trigger(
            {
                "kind": "cron",
                "expression": "0 9 * * *",
                "timezone": "Asia/Hong_Kong",
            }
        ),
        execution_config={},
        created_at=now,
        updated_at=now,
    )
    service = AsyncMock()
    service.list_automations.return_value = []
    service.create_automation.return_value = created
    canonical = ToolDef(
        name="ledger_transactions_query",
        input_schema={"type": "object"},
        handler=AsyncMock(),
        semantics=ToolSemanticsSpec(),
        display=ToolDisplaySpec(capability_kind="read"),
    )
    _query, manage, _memory = make_automation_tool_defs(
        service=service,
        catalog_provider=lambda: (canonical,),
    )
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
        await handler(
            {
                "action": "create",
                "name": "Recent spending",
                "instruction": "Review recent spending.",
                "triggers": schedule_trigger(
                    {
                        "kind": "cron",
                        "expression": "0 9 * * *",
                        "timezone": "Asia/Hong_Kong",
                    }
                ),
                "enabled_tool_names": ["ledger_transactions_query"],
            }
        )

    kwargs = service.create_automation.await_args.kwargs
    assert kwargs["execution_config"]["enabled_tool_names"] == [
        "ledger_transactions_query"
    ]
    assert "grants" not in kwargs


@pytest.mark.asyncio
async def test_finalize_stages_memory_and_independent_publication_metadata() -> None:
    service = AsyncMock()
    service.stage_memory_update.return_value.id = UUID(
        "00000000-0000-0000-0000-000000000777"
    )
    service.stage_memory_update.return_value.memory_status.value = "staged"
    _query, _manage, finalize = _defs(service)
    handler = finalize.custom_handler
    assert handler is not None
    runtime_handler = build_runtime_tool_handlers(
        custom_tool_handlers={finalize.name: handler},
        tool_defs=(finalize,),
        attribution_run=AttributionRun.open(
            run_id="chat-run-1",
            session_id="attempt-chat-1",
        ),
    )[finalize.name]
    state = ToolRuntimeState()
    state_token = set_active_tool_runtime_state(state)

    try:
        with set_runtime_identity(
            user_id="user-1",
            session_id="attempt-chat-1",
            run_id="chat-run-1",
            automation_id="automation-1",
            automation_attempt_id="attempt-1",
        ):
            first = await runtime_handler(
                {
                    "title": "Cash runway improved",
                    "summary": "Lower discretionary spending extended the runway.",
                    "body_markdown": "The complete standalone report.",
                    "memory_bullets": ["Reconciled the cash-flow forecast."],
                },
                call_id="finalize-1",
            )
            duplicate = await runtime_handler(
                {
                    "title": "Cash runway improved",
                    "summary": "Lower discretionary spending extended the runway.",
                    "body_markdown": "The complete standalone report.",
                    "memory_bullets": ["Duplicate finalization."],
                },
                call_id="finalize-2",
            )
            conflicting = await runtime_handler(
                {
                    "title": "A conflicting headline",
                    "summary": "This conflicting summary must not stage memory.",
                    "body_markdown": "This conflicting report must not publish.",
                    "memory_bullets": ["This update must not be staged."],
                },
                call_id="finalize-3",
            )
    finally:
        reset_active_tool_runtime_state(state_token)

    service.stage_memory_update.assert_awaited_once_with(
        chat_run_id="chat-run-1",
        bullets=["Reconciled the cash-flow forecast."],
    )
    assert first.succeeded is True
    assert duplicate.succeeded is False
    assert conflicting.succeeded is False
    result = first.public_payload()
    assert state.automation_finalization is not None
    assert state.automation_finalization.title == "Cash runway improved"
    assert state.automation_finalization.summary == (
        "Lower discretionary spending extended the runway."
    )
    assert state.automation_finalization.body_markdown == (
        "The complete standalone report."
    )
    assert result["finalization"] == {
        "title": "Cash runway improved",
        "summary": "Lower discretionary spending extended the runway.",
        "body_markdown": "The complete standalone report.",
    }
    assert finalize.results.validate_output is not None
    assert finalize.results.model_projector is not None
    assert finalize.results.model_projector(result) == {
        "summary": "Finalized this Automation report and memory update.",
        "publication": {
            "title": "Cash runway improved",
            "summary": "Lower discretionary spending extended the runway.",
        },
        "memory_status": "staged",
    }
    restored_state = ToolRuntimeState.from_dict(state.to_dict())
    assert restored_state.automation_finalization == state.automation_finalization
    assert finalize.name == "automation_finalize"
    assert set(finalize.input_schema["properties"]) == {
        "title",
        "summary",
        "body_markdown",
        "memory_bullets",
    }
    assert finalize.input_schema["properties"]["summary"]["maxLength"] == 400
    assert (
        "Report the finding, not the Automation's activity"
        in (finalize.input_schema["properties"]["title"]["description"])
    )
    assert (
        "add information instead of repeating it"
        in (finalize.input_schema["properties"]["summary"]["description"])
    )
    assert "only and final tool call" in finalize.render_description()
    assert finalize.catalog.contract_version == "3"


@pytest.mark.asyncio
async def test_query_list_is_bounded_and_preserves_full_detail_lookup() -> None:
    now = datetime(2026, 7, 10, tzinfo=UTC)
    automations = [
        Automation(
            id=UUID(int=index + 1),
            user_id="user-1",
            name=f"Automation {index:02d}",
            instruction=f"Complete private instruction {index}.",
            status=AutomationStatus.ACTIVE,
            triggers=schedule_trigger(
                {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                }
            ),
            version=1,
            created_at=now,
            updated_at=now,
        )
        for index in range(25)
    ]
    service = AsyncMock()
    service.automation_page.side_effect = [(automations[:20], 25, True), (automations[20:], 25, False)]
    service.get_automation.return_value = automations[0]
    query, _manage, _memory = _defs(service)
    handler = query.custom_handler
    assert handler is not None

    with set_runtime_identity(user_id="user-1", session_id="chat-1"):
        first = await handler({"action": "list"})
        second = await handler({"action": "list", "cursor": first["next_cursor"]})
        detail = await handler(
            {"action": "get", "automation_id": str(automations[0].id)}
        )

    assert first["action"] == second["action"] == "list"
    assert detail["action"] == "get"
    assert len(first["automations"]) == 20
    assert first["total"] == 25
    assert first["has_more"] is True
    assert all("instruction" not in item for item in first["automations"])
    assert len(second["automations"]) == 5
    assert second["has_more"] is False
    assert detail["automation"]["instruction"] == "Complete private instruction 0."

    with (
        set_runtime_identity(user_id="user-1", session_id="chat-1"),
        pytest.raises(ValueError, match="unchanged opaque cursor"),
    ):
        await handler(
            {
                "action": "list",
                "query": "different scope",
                "cursor": first["next_cursor"],
            }
        )


@pytest.mark.asyncio
async def test_query_skills_reads_real_manifests_and_preserves_pagination() -> None:
    from vestry.runtime.skills.registry import get_skill_registry

    manifests = get_skill_registry().manifests_in_listing_order()
    assert len(manifests) > 1
    query, _manage, _memory = _defs(AsyncMock())
    handler = query.custom_handler
    assert handler is not None

    with set_runtime_identity(user_id="user-1", session_id="chat-1"):
        first = await handler({"action": "skills", "limit": 1})
        second = await handler(
            {"action": "skills", "limit": 1, "cursor": first["next_cursor"]}
        )
        filtered = await handler(
            {"action": "skills", "query": manifests[0].display_name}
        )

    assert first["items"] == [{
        "id": manifests[0].id,
        "name": manifests[0].display_name,
        "description": manifests[0].description,
    }]
    assert second["items"][0]["id"] == manifests[1].id
    assert first["total"] == len(manifests)
    assert first["has_more"] is True
    assert manifests[0].id in {item["id"] for item in filtered["items"]}


@pytest.mark.asyncio
async def test_query_memory_pages_preserve_the_complete_document() -> None:
    content = "".join(str(index % 10) for index in range(13_001))
    service = AsyncMock()
    service.get_memory.return_value = content
    query, _manage, _memory = _defs(service)
    handler = query.custom_handler
    assert handler is not None
    arguments = {
        "action": "memory",
        "automation_id": "00000000-0000-0000-0000-000000000654",
        "max_chars": 5_000,
    }

    pages: list[str] = []
    with set_runtime_identity(user_id="user-1", session_id="chat-1"):
        result = await handler(arguments)
        pages.append(result["content"])
        while result["next_cursor"] is not None:
            result = await handler({**arguments, "cursor": result["next_cursor"]})
            pages.append(result["content"])

    assert "".join(reversed(pages)) == content
