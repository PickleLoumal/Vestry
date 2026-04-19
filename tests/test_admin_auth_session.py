"""PR A — cookie session verification.

The admin router's auth dep is now ``verify_admin_principal``, which
prefers the cookie and falls back to bearer. This module pins:

- a fresh signed cookie grants access (no Authorization header).
- a tampered cookie is rejected and falls through to the bearer path.
- an expired cookie is rejected.
- bearer-only callers continue to work.
- the ``GET /admin/auth/me`` shape includes feature flags.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.auth import (
    SESSION_COOKIE_NAME,
    issue_session_cookie,
    reset_login_rate_limit,
)
from vestry.presentation.routers import admin, admin_auth


@pytest.fixture(autouse=True)
def _bearer_token(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "test-admin-token")
    reset_login_rate_limit()


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin.router)
    app.include_router(admin_auth.router)
    return app


def test_cookie_grants_admin_access_without_bearer() -> None:
    cookie = issue_session_cookie(sub="admin")
    client = TestClient(_app())

    response = client.get(
        "/admin/auth/me",
        cookies={SESSION_COOKIE_NAME: cookie},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["authenticated"] is True
    assert body["via"] == "cookie"
    assert "curated_enabled" in body
    assert "dream_enabled" in body
    # default_user_id is what the SPA uses to pre-select the memory-manager
    # combobox; absence here would re-introduce the "Pick an existing user…"
    # dead-end the operator hit before this field existed.
    assert "default_user_id" in body
    assert body["default_user_id"]  # non-empty string


def test_tampered_cookie_falls_back_to_bearer() -> None:
    cookie = issue_session_cookie(sub="admin")
    tampered = cookie[:-2] + ("AA" if cookie[-2:] != "AA" else "BB")
    client = TestClient(_app())

    # Bad cookie + valid bearer → still authorized via bearer.
    response = client.get(
        "/admin/auth/me",
        cookies={SESSION_COOKIE_NAME: tampered},
        headers={"Authorization": "Bearer test-admin-token"},
    )

    assert response.status_code == 200
    assert response.json()["via"] == "bearer"


def test_tampered_cookie_without_bearer_is_401() -> None:
    cookie = issue_session_cookie(sub="admin")
    tampered = cookie[:-2] + ("AA" if cookie[-2:] != "AA" else "BB")
    client = TestClient(_app())

    response = client.get(
        "/admin/auth/me",
        cookies={SESSION_COOKIE_NAME: tampered},
    )

    assert response.status_code == 401


def test_expired_cookie_is_rejected(monkeypatch) -> None:
    """Issue with TTL=1s, then advance ``time.time`` past the window so
    the next request sees an expired signature. Patching ``time.time``
    on itsdangerous' module is the cleanest way to test expiry without
    actually sleeping."""
    import time as _time

    import itsdangerous.timed as _timed

    cookie = issue_session_cookie(sub="admin")
    real_now = _time.time()

    class _FakeTime:
        @staticmethod
        def time() -> float:
            return real_now + 24 * 3600

    # itsdangerous accesses ``time.time``; swap the whole module ref so
    # the lookup keeps working but reports 24h in the future.
    monkeypatch.setattr(_timed, "time", _FakeTime)

    client = TestClient(_app())
    response = client.get(
        "/admin/auth/me",
        cookies={SESSION_COOKIE_NAME: cookie},
    )

    assert response.status_code == 401


def test_bearer_only_caller_still_works() -> None:
    client = TestClient(_app())

    response = client.get(
        "/admin/auth/me",
        headers={"Authorization": "Bearer test-admin-token"},
    )

    assert response.status_code == 200
    assert response.json()["via"] == "bearer"


def test_me_reflects_feature_flags(monkeypatch) -> None:
    """Flags surfaced via /admin/auth/me let the SPA gate UI without a
    second flags endpoint. We patch the settings module the router
    imports rather than the global symbol so this test works even when
    Settings instantiation is otherwise frozen."""
    cookie = issue_session_cookie(sub="admin")
    client = TestClient(_app())

    with patch.object(admin_auth.settings, "use_curated_memory", True), patch.object(
        admin_auth.settings, "dream_enabled", True
    ), patch.object(admin_auth.settings, "default_user_id", "aaron"):
        response = client.get(
            "/admin/auth/me",
            cookies={SESSION_COOKIE_NAME: cookie},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["curated_enabled"] is True
    assert body["dream_enabled"] is True
    assert body["default_user_id"] == "aaron"
