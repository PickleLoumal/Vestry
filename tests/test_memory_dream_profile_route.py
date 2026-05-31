from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.application.services import memory_dream as memory_dream_service
from vestry.presentation.dependencies import CurrentUser, get_current_user
from vestry.presentation.dependencies import memory as memory_dependencies
from vestry.presentation.routers import memory as memory_router


def _app(user_id) -> FastAPI:
    app = FastAPI()
    app.include_router(memory_router.router)

    async def _current_user():
        return CurrentUser(
            id=user_id,
            username="alice",
            display_name=None,
            avatar_url=None,
            is_admin=False,
        )

    app.dependency_overrides[get_current_user] = _current_user
    return app


def _profile(user_id: str):
    return SimpleNamespace(
        id=uuid4(),
        user_id=user_id,
        title="Dream financial profile",
        current_revision_id=uuid4(),
        exists=True,
        sections=[
            {
                "key": "cashflow_profile",
                "title": "Cashflow Profile",
                "content": "Keeps a conservative cash buffer.",
                "order": 0,
            },
            {
                "key": "spending_pattern",
                "title": "Spending Pattern",
                "content": "",
                "order": 1,
            },
        ],
        rendered_markdown=(
            "## Cashflow Profile\nKeeps a conservative cash buffer.\n\n"
            "## Spending Pattern\n"
        ),
        source="dream_run",
        created_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
        updated_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
    )


def test_get_dream_profile_is_scoped_to_current_user(monkeypatch) -> None:
    user_id = uuid4()
    calls: list[str] = []
    service = SimpleNamespace()

    async def get_current(*, user_id: str):
        calls.append(user_id)
        return _profile(user_id)

    service.get_current = get_current
    monkeypatch.setattr(
        memory_dream_service,
        "DreamProfileService",
        lambda **_kwargs: service,
        raising=False,
    )
    monkeypatch.setattr(
        memory_dependencies.settings, "use_curated_memory", True, raising=False
    )
    from vestry.presentation.dependencies import providers

    monkeypatch.setattr(
        providers, "get_memory_service", lambda: SimpleNamespace(), raising=False
    )
    monkeypatch.setattr(
        providers,
        "get_curated_memory_service",
        lambda: SimpleNamespace(),
        raising=False,
    )

    response = TestClient(_app(user_id)).get("/memory/dream/profile")

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(user_id)
    assert body["title"] == "Dream financial profile"
    assert body["sections"][0]["key"] == "cashflow_profile"
    assert "Keeps a conservative cash buffer" in body["rendered_markdown"]
    assert calls == [str(user_id)]


def test_patch_dream_profile_uses_section_patches(monkeypatch) -> None:
    user_id = uuid4()
    base_revision_id = uuid4()
    patch_calls = []
    service = SimpleNamespace()

    async def apply_user_patches(
        *, user_id: str, title: str, base_revision_id, patches
    ):
        patch_calls.append(
            {
                "user_id": user_id,
                "title": title,
                "base_revision_id": base_revision_id,
                "patches": patches,
            }
        )
        profile = _profile(user_id)
        profile.title = title
        return profile

    service.apply_user_patches = apply_user_patches
    monkeypatch.setattr(
        memory_dream_service,
        "DreamProfileService",
        lambda **_kwargs: service,
        raising=False,
    )
    monkeypatch.setattr(
        memory_dependencies.settings, "use_curated_memory", True, raising=False
    )
    from vestry.presentation.dependencies import providers

    monkeypatch.setattr(
        providers, "get_memory_service", lambda: SimpleNamespace(), raising=False
    )
    monkeypatch.setattr(
        providers,
        "get_curated_memory_service",
        lambda: SimpleNamespace(),
        raising=False,
    )

    response = TestClient(_app(user_id)).patch(
        "/memory/dream/profile",
        json={
            "base_revision_id": str(base_revision_id),
            "title": "Edited Dream profile",
            "patches": [
                {
                    "key": "cashflow_profile",
                    "action": "replace",
                    "content": "New cashflow read.",
                }
            ],
        },
    )

    assert response.status_code == 200
    assert response.json()["title"] == "Edited Dream profile"
    assert patch_calls == [
        {
            "user_id": str(user_id),
            "title": "Edited Dream profile",
            "base_revision_id": base_revision_id,
            "patches": [
                {
                    "key": "cashflow_profile",
                    "action": "replace",
                    "content": "New cashflow read.",
                    "reason": None,
                }
            ],
        }
    ]
