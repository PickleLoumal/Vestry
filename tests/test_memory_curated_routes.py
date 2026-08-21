from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from vestry.presentation.dependencies import CurrentUser
from vestry.presentation.routers import memory as memory_router
from vestry.presentation.schemas.admin import EditCuratedRequest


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
