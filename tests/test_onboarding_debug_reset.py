from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID

import pytest

from scripts import reset_onboarding
from tests.test_onboarding_api import _client
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import onboarding
from vestry.runtime.chat_turn_control import ChatTurnControlError


@pytest.fixture
def reset_setup(monkeypatch, tmp_path):
    monkeypatch.setenv("VESTRY_DATA_HOME", str(tmp_path))
    settings = SimpleNamespace(
        is_local_app_runtime=True, ledger_db_dsn="ledger", runtime_dsn="rag"
    )
    monkeypatch.setattr(onboarding, "get_settings", lambda: settings)
    owner = str(reset_onboarding.TARGET_AUTH_USER_ID)
    for name, result in {
        "initialize_ledger_engine": None,
        "close_ledger_engine": None,
        "inspect_ledger": (SimpleNamespace(owner_user_id=owner), {}, {}),
        "inspect_rag": SimpleNamespace(session_ids=("test-session",)),
        "reset_onboarding_account": {},
    }.items():
        monkeypatch.setattr(reset_onboarding, name, AsyncMock(return_value=result))
    manager = SimpleNamespace(close_for_delete=AsyncMock())
    monkeypatch.setattr(
        "vestry.presentation.dependencies.get_session_manager", lambda: manager
    )
    client = _client()
    client.app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=UUID(owner),
        username="onboarding-test",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )
    return client, settings, manager, tmp_path


@pytest.mark.parametrize("reason", ["other_user", "server", "no_home"])
def test_debug_reset_is_restricted_to_fixed_local_account(
    reset_setup, monkeypatch, reason
):
    client, settings, _, _ = reset_setup
    if reason == "other_user":
        client.app.dependency_overrides.pop(get_current_user)
        client.app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            id=UUID(int=1),
            username="other",
            display_name=None,
            avatar_url=None,
            is_admin=True,
        )
    elif reason == "server":
        settings.is_local_app_runtime = False
    else:
        monkeypatch.delenv("VESTRY_DATA_HOME")
    assert client.post("/onboarding/debug/reset").status_code == 404
    reset_onboarding.reset_onboarding_account.assert_not_called()


def test_debug_reset_uses_existing_script_and_retires_test_sessions(reset_setup):
    client, _, manager, home = reset_setup
    assert client.post("/onboarding/debug/reset").status_code == 204
    manager.close_for_delete.assert_awaited_once_with(
        "test-session", owner_user_id=str(reset_onboarding.TARGET_AUTH_USER_ID)
    )
    reset_onboarding.reset_onboarding_account.assert_awaited_once_with(
        home=home, ledger_dsn="ledger", runtime_dsn="rag", dry_run=False
    )
    reset_onboarding.close_ledger_engine.assert_awaited_once()


def test_active_chat_prevents_data_reset(reset_setup):
    client, _, manager, _ = reset_setup
    manager.close_for_delete.side_effect = ChatTurnControlError("ACTIVE_TURN", "active")
    assert client.post("/onboarding/debug/reset").status_code == 409
    reset_onboarding.reset_onboarding_account.assert_not_called()
    reset_onboarding.close_ledger_engine.assert_awaited_once()
