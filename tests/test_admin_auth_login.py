"""PR A — admin login endpoint.

Login exchanges the bearer token for a signed cookie. Critical
behaviors pinned here:

- success → 200 + ``Set-Cookie: vestry_admin_session=...; HttpOnly``
- wrong token → 401, no cookie set
- ``VESTRY_API_TOKEN`` unconfigured → 503
- 6th attempt within 60 s → 429 regardless of token correctness
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.presentation.dependencies.auth import (
    SESSION_COOKIE_NAME,
    reset_login_rate_limit,
)
from vestry.presentation.routers import admin_auth


@pytest.fixture(autouse=True)
def _reset_rate_limit() -> None:
    reset_login_rate_limit()
    yield
    reset_login_rate_limit()


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(admin_auth.router)
    return app


def test_login_success_sets_signed_cookie(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "secret-admin")
    client = TestClient(_app())

    response = client.post("/admin/auth/login", json={"token": "secret-admin"})

    assert response.status_code == 200
    body = response.json()
    assert body["authenticated"] is True
    assert body["via"] == "cookie"
    # Login response carries default_user_id so the SPA can pre-select the
    # memory-manager combobox immediately after a successful login, without
    # waiting on a follow-up /me round-trip.
    assert body["default_user_id"]

    cookie = response.cookies.get(SESSION_COOKIE_NAME)
    assert cookie, "expected session cookie to be set"
    set_cookie_header = response.headers["set-cookie"].lower()
    assert "httponly" in set_cookie_header
    assert "samesite=strict" in set_cookie_header
    assert "path=/admin" in set_cookie_header


def test_login_wrong_token_returns_401(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "secret-admin")
    client = TestClient(_app())

    response = client.post("/admin/auth/login", json={"token": "nope"})

    assert response.status_code == 401
    assert response.cookies.get(SESSION_COOKIE_NAME) is None


def test_login_rejects_oversized_token_before_auth(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "secret-admin")
    client = TestClient(_app())

    response = client.post("/admin/auth/login", json={"token": "x" * 4097})

    assert response.status_code == 422
    assert response.cookies.get(SESSION_COOKIE_NAME) is None


def test_login_503_when_token_not_configured(monkeypatch) -> None:
    monkeypatch.delenv("VESTRY_API_TOKEN", raising=False)
    monkeypatch.delenv("VESTRY_SESSION_SECRET", raising=False)
    client = TestClient(_app())

    response = client.post("/admin/auth/login", json={"token": "irrelevant"})

    assert response.status_code == 503
    assert "VESTRY_API_TOKEN" in response.json()["detail"]


def test_login_rate_limit_after_five_attempts(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "secret-admin")
    client = TestClient(_app())

    # 5 wrong attempts — all 401 but counted.
    for _ in range(5):
        response = client.post("/admin/auth/login", json={"token": "wrong"})
        assert response.status_code == 401

    # 6th attempt — now rate-limited even if the token is correct.
    response = client.post("/admin/auth/login", json={"token": "secret-admin"})
    assert response.status_code == 429
    assert "login" in response.json()["detail"].lower()


def test_logout_clears_cookie(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "secret-admin")
    client = TestClient(_app())
    client.post("/admin/auth/login", json={"token": "secret-admin"})

    response = client.post("/admin/auth/logout")

    assert response.status_code == 204
    # Set-Cookie must announce the deletion (Max-Age=0 or expires-in-the-past).
    assert SESSION_COOKIE_NAME in response.headers.get("set-cookie", "")
