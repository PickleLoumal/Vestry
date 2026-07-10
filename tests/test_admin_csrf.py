"""PR A — CSRF header guard for admin writes.

Browsers cannot send custom headers from forms / images / links, so a
mandatory ``X-Vestry-Admin: 1`` header (paired with ``SameSite=Strict``
cookies) is sufficient defense for the admin surface. CLI callers add
the header once.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.auth import (
    SESSION_COOKIE_NAME,
    issue_session_cookie,
    reset_login_rate_limit,
)
from vestry.presentation.routers import admin


@pytest.fixture(autouse=True)
def _bearer_token(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "test-admin-token")
    monkeypatch.setattr(admin._settings, "use_curated_memory", True, raising=False)
    monkeypatch.setattr(admin._settings, "dream_enabled", True, raising=False)
    reset_login_rate_limit()


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)
    return app


def test_write_without_csrf_header_is_403_even_with_bearer() -> None:
    client = TestClient(_app())
    response = client.delete(
        f"/admin/memory/curated/{uuid4()}",
        headers={"Authorization": "Bearer test-admin-token"},
    )
    assert response.status_code == 403
    assert "X-Vestry-Admin" in response.json()["detail"]


def test_write_without_csrf_header_is_403_even_with_cookie() -> None:
    cookie = issue_session_cookie(sub="admin")
    client = TestClient(_app())

    response = client.delete(
        f"/admin/memory/curated/{uuid4()}",
        cookies={SESSION_COOKIE_NAME: cookie},
    )

    assert response.status_code == 403


def test_get_does_not_require_csrf_header() -> None:
    client = TestClient(_app())
    response = client.get(
        "/admin/memory/curated",
        headers={"Authorization": "Bearer test-admin-token"},
    )
    # Curated service is not wired in this test app — should fall through
    # to a 503 from the route body, NOT a 403 from CSRF.
    assert response.status_code != 403
