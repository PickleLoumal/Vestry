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
        content_markdown=(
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
    assert "Keeps a conservative cash buffer" in body["content_markdown"]
    assert calls == [str(user_id)]


def test_patch_dream_profile_replaces_the_revisioned_markdown_document(
    monkeypatch,
) -> None:
    user_id = uuid4()
    base_revision_id = uuid4()
    write_calls = []
    service = SimpleNamespace()

    async def write_document(
        *, user_id: str, title: str, base_revision_id, content_markdown, mark_seen: bool
    ):
        write_calls.append(
            {
                "user_id": user_id,
                "title": title,
                "base_revision_id": base_revision_id,
                "content_markdown": content_markdown,
                "mark_seen": mark_seen,
            }
        )
        profile = _profile(user_id)
        profile.title = title
        return profile

    service.write_document = write_document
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
        headers={"X-Vestry-User": "1"},
        json={
            "base_revision_id": str(base_revision_id),
            "title": "Edited Dream profile",
            "content_markdown": "# Any template\nNew profile.",
        },
    )

    assert response.status_code == 200
    assert response.json()["title"] == "Edited Dream profile"
    assert write_calls == [
        {
            "user_id": str(user_id),
            "title": "Edited Dream profile",
            "base_revision_id": base_revision_id,
            "content_markdown": "# Any template\nNew profile.",
            "mark_seen": True,
        }
    ]


def test_put_dream_profile_read_state_accepts_the_browser_json_contract(
    monkeypatch,
) -> None:
    user_id = uuid4()
    revision_id = uuid4()
    mark_seen_calls = []
    service = SimpleNamespace()

    async def mark_seen(*, user_id: str, revision_id):
        mark_seen_calls.append({"user_id": user_id, "revision_id": revision_id})
        return SimpleNamespace(
            exists=True,
            current_revision_id=revision_id,
            current_revision_no=3,
            last_seen_revision_id=revision_id,
            last_seen_revision_no=3,
            has_unseen_changes=False,
            updated_at=datetime(2026, 5, 2, tzinfo=timezone.utc),
        )

    service.mark_seen = mark_seen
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

    response = TestClient(_app(user_id)).put(
        "/memory/dream/profile/read-state",
        headers={"X-Vestry-User": "1"},
        json={"through_revision_id": str(revision_id)},
    )

    assert response.status_code == 200, response.json()
    assert response.json()["has_unseen_changes"] is False
    assert response.json()["last_seen_revision_id"] == str(revision_id)
    assert mark_seen_calls == [
        {"user_id": str(user_id), "revision_id": revision_id}
    ]
