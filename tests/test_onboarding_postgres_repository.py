from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime

import pytest

import vestry.onboarding.postgres as postgres_module
from vestry.onboarding.models import OnboardingState
from vestry.onboarding.postgres import PostgresOnboardingRepository


def _state_row(state: OnboardingState) -> dict[str, object]:
    return {
        "owner_user_id": state.owner_user_id,
        "status": state.status.value,
        "current_step": state.current_step.value if state.current_step else None,
        "session_id": state.session_id,
        "steps": [stage.to_dict() for stage in state.steps],
        "locale": state.locale,
        "welcome_completed": state.welcome_completed,
        "profile_focus": state.profile_focus.value,
        "applying_step": None,
        "apply_token": None,
        "apply_started_at": None,
        "completion_entity_ids_by_type": {},
        "initial_health_snapshot": None,
        "created_at": state.created_at,
        "updated_at": state.updated_at,
        "completed_at": None,
    }


@pytest.mark.asyncio
async def test_save_welcome_locks_state_before_replacing_steps(monkeypatch) -> None:
    now = datetime(2026, 8, 30, tzinfo=UTC)
    current = OnboardingState.started(
        owner_user_id="22222222-2222-2222-2222-222222222222",
        session_id="onboarding-session",
        now=now,
    )
    updated = OnboardingState.started(
        owner_user_id=current.owner_user_id,
        session_id=current.session_id or "",
        now=now,
    )
    updated.locale = "zh-Hant"
    updated.welcome_completed = True
    updated.stage(updated.current_step).draft["locale"] = "zh-Hant"
    updated.stage(updated.current_step).version = 1

    class _Mappings:
        def __init__(self, row: dict[str, object]) -> None:
            self._row = row

        def first(self) -> dict[str, object]:
            return self._row

        def one(self) -> dict[str, object]:
            return self._row

    class _Result:
        def __init__(self, row: dict[str, object]) -> None:
            self._row = row

        def mappings(self) -> _Mappings:
            return _Mappings(self._row)

    class _Session:
        def __init__(self) -> None:
            self.statements: list[object] = []

        async def execute(self, statement, _params):
            self.statements.append(statement)
            row = current if len(self.statements) == 1 else updated
            return _Result(_state_row(row))

    session = _Session()

    @asynccontextmanager
    async def fake_session_scope():
        yield session

    monkeypatch.setattr(postgres_module, "session_scope", fake_session_scope)

    result = await PostgresOnboardingRepository().save_welcome(
        owner_user_id=current.owner_user_id,
        locale="zh-Hant",
    )

    assert "FOR UPDATE" in str(session.statements[0])
    assert result.locale == "zh-Hant"
    assert result.welcome_completed is True
