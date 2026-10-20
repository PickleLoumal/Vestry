from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from vestry.automation.models import (
    Automation,
    AutomationRun,
    AutomationRunStatus,
    AutomationRunTrigger,
    AutomationStatus,
)
from vestry.automation.service import AutomationConflictError
from vestry.orchestrator.tool_contract import (
    NativeToolAdapter,
    ToolDef,
    ToolDisplaySpec,
)
from vestry.orchestrator.tool_pool import ToolRegistry
from vestry.presentation import app as app_module
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_tool_definition_registry
from vestry.presentation.routers.automations import (
    get_automation_service,
    router,
)


def test_create_automation_uses_authenticated_owner_and_validates_response() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000321")
    automation_id = UUID("00000000-0000-0000-0000-000000000654")
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    created = Automation(
        id=automation_id,
        user_id=str(user_id),
        name="Morning brief",
        instruction="Review my finances.",
        status=AutomationStatus.ACTIVE,
        triggers={
            "version": 1,
            "root": {
                "kind": "schedule",
                "schedule": {
                    "kind": "cron",
                    "expression": "0 9 * * *",
                    "timezone": "Asia/Hong_Kong",
                },
            },
        },
        execution_config={"model": "gemini-3.5-flash"},
        grants=(),
        next_run_at=datetime(2026, 7, 10, 1, 0, tzinfo=timezone.utc),
        created_at=now,
        updated_at=now,
    )
    service = AsyncMock()
    service.create_automation.return_value = created
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_automation_service] = lambda: service

    response = TestClient(app).post(
        "/automations",
        json={
            "name": "Morning brief",
            "instruction": "Review my finances.",
            "triggers": {
                "version": 1,
                "root": {
                    "kind": "schedule",
                    "schedule": {
                        "kind": "cron",
                        "expression": "0 9 * * *",
                        "timezone": "America/New_York",
                    },
                },
            },
            "execution_config": {"model": "gemini-3.5-flash"},
        },
    )

    assert response.status_code == 201
    assert response.json()["id"] == str(automation_id)
    assert response.json()["triggers"]["root"]["kind"] == "schedule"
    assert response.json()["trigger_summary"]
    assert all("session" not in key for key in response.json())
    assert service.create_automation.await_args.kwargs["user_id"] == str(user_id)
    assert (
        service.create_automation.await_args.kwargs["triggers"]["root"]["schedule"][
            "timezone"
        ]
        == "Asia/Hong_Kong"
    )


def test_automation_router_exposes_crud_and_capability_contracts() -> None:
    app = FastAPI()
    app.include_router(router)

    paths = app.openapi()["paths"]
    assert set(paths["/automations"]) == {"get", "post"}
    assert set(paths["/automations/{automation_id}"]) == {
        "get",
        "patch",
        "delete",
    }
    assert "/automations/grants/infer" not in paths
    assert "post" in paths["/automations/triggers/compile"]
    assert "get" in paths["/automations/tools/catalog"]
    assert "post" in paths["/automations/instructions/improve"]
    assert "post" in paths["/automations/{automation_id}/run-now"]
    assert "post" in paths["/automations/{automation_id}/pause"]
    assert "post" in paths["/automations/{automation_id}/resume"]
    assert "get" in paths["/automations/{automation_id}/runs"]
    assert "get" in paths["/automations/overview"]


def test_overview_uses_authenticated_owner_and_routes_before_automation_id() -> None:
    service = AsyncMock()
    service.read_overview.return_value = ([], [])
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id="overview-owner",
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_automation_service] = lambda: service
    response = TestClient(app).get("/automations/overview")
    assert response.status_code == 200, response.text
    assert response.json() == {"automations": [], "runs": []}
    service.read_overview.assert_awaited_once_with(user_id="overview-owner")
    paths = app.openapi()["paths"]
    assert "/automation-runs" not in paths
    assert "get" in paths["/automation-runs/unread-count"]
    assert "/automation-runs/{run_id}/mark-reviewed" not in paths


def test_unread_count_uses_the_compact_session_read_contract() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000321")
    service = AsyncMock()
    service.unread_counts.return_value = {user_id: 4}
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_automation_service] = lambda: service

    response = TestClient(app).get("/automation-runs/unread-count")

    assert response.status_code == 200
    assert response.json() == {"count": 4, "by_automation": {str(user_id): 4}}
    service.unread_counts.assert_awaited_once_with(user_id=str(user_id))


def test_run_now_wakes_the_resident_scheduler_after_enqueue() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000321")
    automation_id = UUID("00000000-0000-0000-0000-000000000654")
    run_id = UUID("00000000-0000-0000-0000-000000000987")
    now = datetime(2026, 7, 10, 0, 0, tzinfo=timezone.utc)
    queued = AutomationRun(
        id=run_id,
        automation_id=automation_id,
        user_id=str(user_id),
        trigger=AutomationRunTrigger.MANUAL,
        status=AutomationRunStatus.QUEUED,
        occurrence_key=f"manual:{run_id}",
        scheduled_for=None,
        available_at=now,
        instruction_snapshot="Review my finances.",
        created_at=now,
        updated_at=now,
    )
    service = AsyncMock()
    service.run_now.return_value = queued
    scheduler = Mock()
    app = FastAPI()
    app.state.automation_scheduler = scheduler
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_automation_service] = lambda: service

    response = TestClient(app).post(f"/automations/{automation_id}/run-now")

    assert response.status_code == 202
    assert response.json()["result"] is None
    scheduler.wake.assert_called_once_with()


def test_pause_returns_conflict_when_definition_changed_concurrently() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000321")
    automation_id = UUID("00000000-0000-0000-0000-000000000654")
    service = AsyncMock()
    service.pause_automation.side_effect = AutomationConflictError(
        "Automation changed; reload and retry"
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_automation_service] = lambda: service

    response = TestClient(app).post(f"/automations/{automation_id}/pause")

    assert response.status_code == 409
    assert response.json() == {"detail": "Automation changed; reload and retry"}


def test_main_app_includes_automation_router() -> None:
    paths = app_module.create_app().openapi()["paths"]

    assert "/automations" in paths
    assert "/automation-runs" not in paths


def test_cookie_authenticated_automation_writes_use_csrf_header_gate() -> None:
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/automations",
            "headers": [(b"cookie", b"vestry_session=present")],
            "scheme": "http",
            "server": ("localhost", 8000),
        }
    )

    assert app_module._requires_user_write_header(request) is True


def test_create_rejects_client_supplied_grants() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000321")
    service = AsyncMock()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_automation_service] = lambda: service

    response = TestClient(app).post(
        "/automations",
        json={
            "name": "Morning brief",
            "instruction": "Review my finances.",
            "triggers": {
                "version": 1,
                "root": {
                    "kind": "schedule",
                    "schedule": {
                        "kind": "cron",
                        "expression": "0 9 * * *",
                        "timezone": "Asia/Hong_Kong",
                    },
                },
            },
            "grants": [
                {
                    "tool_name": "dream_profile_commit",
                    "actions": [],
                    "scope": {},
                }
            ],
        },
    )

    assert response.status_code == 422
    service.create_automation.assert_not_awaited()


def test_trigger_compile_returns_validated_ast_and_preview() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000321")
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )

    response = TestClient(app).post(
        "/automations/triggers/compile",
        json={
            "description": "当出现 Apple transaction 之后运行",
        },
    )

    assert response.status_code == 200
    assert response.json()["triggers"]["root"]["kind"] == "event"
    assert "Apple" in response.json()["preview"]


def test_tool_catalog_projects_domain_capabilities_without_internal_controls() -> None:
    user_id = UUID("00000000-0000-0000-0000-000000000321")

    async def handler(**_kwargs):
        return {}

    registry = ToolRegistry(
        tool_defs=(
            ToolDef(
                name="get_net_worth",
                input_schema={"type": "object", "additionalProperties": False},
                handler=handler,
                description_builder="Read current net worth.",
                display=ToolDisplaySpec(
                    user_facing_name="Net worth",
                    group="ledger",
                    capability_kind="read",
                ),
            ),
            ToolDef(
                name="Skill",
                input_schema={"type": "object", "additionalProperties": False},
                handler=handler,
                display=ToolDisplaySpec(group="skills", capability_kind="read"),
            ),
            ToolDef(
                name="web_search",
                input_schema={},
                handler=NativeToolAdapter(name="web_search"),
                display=ToolDisplaySpec(group="native", capability_kind="read"),
            ),
        )
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=user_id,
        username="owner",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_tool_definition_registry] = lambda: registry

    response = TestClient(app).get("/automations/tools/catalog")

    assert response.status_code == 200
    assert response.json() == {
        "items": [
            {
                "name": "get_net_worth",
                "display_name": "Net worth",
                "description": "Read current net worth.",
                "group": "ledger",
                "is_read_only": True,
                "requires_user_interaction": False,
                "is_executable": True,
                "capability_kind": "read",
                "interaction_kind": "none",
                "activity_surface": "work",
                "result_surface": "work",
            }
        ],
        "total": 1,
    }
