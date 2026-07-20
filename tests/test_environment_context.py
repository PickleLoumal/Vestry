from __future__ import annotations

import time
from uuid import uuid4

import pytest

from vestry.presentation.dependencies.auth import CurrentUser
from vestry.presentation.routers import context as context_router


@pytest.mark.asyncio
async def test_environment_timezone_is_projected_from_each_user_profile(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        context_router,
        "_cache",
        (
            time.time(),
            {
                "city": "Hong Kong",
                "temperature": 30,
                "weather": "clear",
            },
        ),
    )

    hong_kong = await context_router.get_environment(
        CurrentUser(
            id=uuid4(),
            username="hk",
            display_name=None,
            avatar_url=None,
            is_admin=False,
            timezone="Asia/Hong_Kong",
        )
    )
    new_york = await context_router.get_environment(
        CurrentUser(
            id=uuid4(),
            username="nyc",
            display_name=None,
            avatar_url=None,
            is_admin=False,
            timezone="America/New_York",
        )
    )

    assert hong_kong["timezone"] == "Asia/Hong_Kong"
    assert new_york["timezone"] == "America/New_York"
    assert hong_kong["temperature"] == new_york["temperature"] == 30
