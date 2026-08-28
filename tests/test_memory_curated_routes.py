from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from vestry.application.services.memory_dream import MemoryDreamFacade
from vestry.presentation.dependencies import CurrentUser
from vestry.presentation.routers import memory as memory_router
from vestry.presentation.schemas.admin import CreateCuratedRequest, EditCuratedRequest


def _current_user() -> CurrentUser:
    return CurrentUser(
        id=uuid4(),
        username="test-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
    )


@pytest.mark.asyncio
async def test_edit_curated_stale_target_returns_404(monkeypatch) -> None:
    facade = MagicMock()
    facade.edit_curated = AsyncMock(
        side_effect=LookupError("active curated memory no longer exists")
    )
    monkeypatch.setattr(memory_router, "require_curated_enabled", lambda: None)
    monkeypatch.setattr(memory_router, "get_memory_dream_facade", lambda: facade)

    with pytest.raises(HTTPException) as exc_info:
        await memory_router.edit_curated_memory(
            memory_id=uuid4(),
            body=EditCuratedRequest(new_title="New", new_body="New body"),
            current_user=_current_user(),
        )

    assert exc_info.value.status_code == 404


@pytest.mark.asyncio
async def test_edit_curated_preserves_explicit_zero_confidence(monkeypatch) -> None:
    facade = MagicMock()
    facade.edit_curated = AsyncMock(side_effect=LookupError("stop after capture"))
    monkeypatch.setattr(memory_router, "require_curated_enabled", lambda: None)
    monkeypatch.setattr(memory_router, "get_memory_dream_facade", lambda: facade)

    with pytest.raises(HTTPException):
        await memory_router.edit_curated_memory(
            memory_id=uuid4(),
            body=EditCuratedRequest(
                new_title="New",
                new_body="New body",
                confidence=0.0,
            ),
            current_user=_current_user(),
        )

    assert facade.edit_curated.await_args.kwargs["confidence"] == 0.0


@pytest.mark.asyncio
async def test_create_financial_state_requires_explicit_force(monkeypatch) -> None:
    curated = MagicMock()
    curated.write = AsyncMock()
    facade = MemoryDreamFacade(curated=curated, memory=MagicMock())
    monkeypatch.setattr(memory_router, "require_curated_enabled", lambda: None)
    monkeypatch.setattr(memory_router, "get_memory_dream_facade", lambda: facade)

    with pytest.raises(HTTPException) as exc_info:
        await memory_router.create_curated_memory(
            body=CreateCuratedRequest(
                memory_type="financial_state",
                title="Net worth",
                body="$1M",
            ),
            current_user=_current_user(),
        )

    assert exc_info.value.status_code == 409
    assert "force=true" in exc_info.value.detail
    curated.write.assert_not_awaited()


@pytest.mark.asyncio
async def test_create_financial_state_allows_explicit_force(monkeypatch) -> None:
    now = datetime.now(timezone.utc)
    curated = MagicMock()
    curated.write = AsyncMock(
        return_value=SimpleNamespace(
            id=uuid4(),
            user_id="test-user",
            memory_type="financial_state",
            title="Net worth",
            body="$1M",
            source="user_edit",
            source_session_id=None,
            confidence=0.7,
            superseded_by=None,
            last_referenced_at=None,
            created_at=now,
            updated_at=now,
        )
    )
    facade = MemoryDreamFacade(curated=curated, memory=MagicMock())
    monkeypatch.setattr(memory_router, "require_curated_enabled", lambda: None)
    monkeypatch.setattr(memory_router, "get_memory_dream_facade", lambda: facade)

    response = await memory_router.create_curated_memory(
        body=CreateCuratedRequest(
            memory_type="financial_state",
            title="Net worth",
            body="$1M",
            force=True,
        ),
        current_user=_current_user(),
    )

    assert response.memory.memory_type == "financial_state"
    curated.write.assert_awaited_once()
