from unittest.mock import AsyncMock
from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies.providers import get_financial_mission_service
from vestry.presentation.routers import financial_missions


def client_for(service):
    app = FastAPI()
    app.include_router(financial_missions.router)
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID("00000000-0000-0000-0000-000000000001"),
        username="test-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    app.dependency_overrides[get_financial_mission_service] = lambda: service
    return TestClient(app, raise_server_exceptions=False)


def test_session_without_mission_is_a_successful_empty_lookup():
    service = AsyncMock()
    service.get_mission_by_origin_session.return_value = None
    response = client_for(service).get("/financial-missions/by-session/ordinary-chat")
    assert response.status_code == 200
    assert response.json() is None
    service.get_mission_by_origin_session.assert_awaited_once_with(
        user_id="00000000-0000-0000-0000-000000000001",
        origin_session_id="ordinary-chat",
    )


def test_unavailable_mission_storage_is_not_an_empty_lookup():
    response = client_for(None).get("/financial-missions/by-session/ordinary-chat")
    assert response.status_code == 503


def test_failed_mission_read_is_not_an_empty_lookup():
    service = AsyncMock()
    service.get_mission_by_origin_session.side_effect = RuntimeError(
        "database unavailable"
    )
    response = client_for(service).get("/financial-missions/by-session/ordinary-chat")
    assert response.status_code == 500
