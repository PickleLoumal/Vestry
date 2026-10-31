"""Tests for the public landing-page access-capture endpoints.

The repository is mocked so these run without a live PostgreSQL ledger.

NOTE: email literals are composed via concatenation (``LOCAL + AT + DOMAIN``)
on purpose — fully-formed address literals can be scrubbed by tooling before
they reach disk, which would silently corrupt the fixtures.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.ledger.repositories.landing_access import (
    AccessRequestRecord,
    AccessRequestResult,
)
from vestry.presentation.routers import landing

AT = "@"
DOMAIN = "example.com"


def _email(local: str) -> str:
    return local + AT + DOMAIN


@pytest.fixture(autouse=True)
def _admin_token(monkeypatch) -> None:
    monkeypatch.setenv("VESTRY_API_TOKEN", "test-admin-token")


_ADMIN_HEADERS = {"Authorization": "Bearer test-admin-token"}


def _app() -> FastAPI:
    app = FastAPI()
    app.include_router(landing.router)
    app.include_router(landing.admin_router)
    return app


def _record(local: str = "founder", source: str = "landing") -> AccessRequestRecord:
    return AccessRequestRecord(
        id="11111111-1111-1111-1111-111111111111",
        email=_email(local),
        source=source,
        user_agent=None,
        referrer=None,
        created_at=datetime(2026, 6, 14, tzinfo=timezone.utc),
    )


def test_create_access_request_ok(monkeypatch) -> None:
    create_mock = AsyncMock(
        return_value=AccessRequestResult(record=_record(), created=True)
    )
    monkeypatch.setattr(landing.LandingAccessRequestRepository, "create", create_mock)

    client = TestClient(_app())
    response = client.post(
        "/landing/access-requests",
        json={"email": _email("founder"), "source": "Hero"},
        headers={"User-Agent": "client/" + "x" * 763},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert body["already_registered"] is False

    kwargs = create_mock.await_args.kwargs
    assert kwargs["email"] == _email("founder")
    # source is normalized to lowercase by the request schema
    assert kwargs["source"] == "hero"
    assert kwargs["user_agent"] == "client/" + "x" * 763


def test_create_access_request_duplicate_is_idempotent(monkeypatch) -> None:
    create_mock = AsyncMock(
        return_value=AccessRequestResult(record=_record(), created=False)
    )
    monkeypatch.setattr(landing.LandingAccessRequestRepository, "create", create_mock)

    client = TestClient(_app())
    response = client.post(
        "/landing/access-requests",
        json={"email": _email("dupe")},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "ok"
    assert body["already_registered"] is False


@pytest.mark.parametrize(
    "bad_email",
    [
        "not-an-email",
        "",
        "   ",
        "foo@bar",
        "a@b.",
        "@example.com",
        "two@@at.com",
        "nul\x00byte@example.com",
        "line\nbreak@example.com",
    ],
)
def test_create_access_request_rejects_invalid_email(monkeypatch, bad_email) -> None:
    create_mock = AsyncMock()
    monkeypatch.setattr(landing.LandingAccessRequestRepository, "create", create_mock)

    client = TestClient(_app())
    response = client.post("/landing/access-requests", json={"email": bad_email})

    assert response.status_code == 422, response.text
    create_mock.assert_not_awaited()


@pytest.mark.parametrize("bad_source", ["hero\x00poison", "hero\nforged"])
def test_create_access_request_rejects_control_characters_in_source(
    monkeypatch, bad_source
) -> None:
    create_mock = AsyncMock()
    monkeypatch.setattr(landing.LandingAccessRequestRepository, "create", create_mock)

    client = TestClient(_app())
    response = client.post(
        "/landing/access-requests",
        json={"email": _email("founder"), "source": bad_source},
    )

    assert response.status_code == 422, response.text
    create_mock.assert_not_awaited()


@pytest.mark.parametrize(
    "fields",
    [
        {"email": _email("\u0130" * 155)},
        {"email": _email("founder"), "source": "\u0130" * 33},
    ],
)
def test_create_access_request_rejects_normalized_storage_overflow(
    monkeypatch, fields
) -> None:
    create_mock = AsyncMock(
        return_value=AccessRequestResult(record=_record(), created=True)
    )
    monkeypatch.setattr(landing.LandingAccessRequestRepository, "create", create_mock)

    response = TestClient(_app()).post("/landing/access-requests", json=fields)

    assert response.status_code == 422, response.text
    create_mock.assert_not_awaited()


def test_create_access_request_accepts_normalized_storage_boundaries(
    monkeypatch,
) -> None:
    create_mock = AsyncMock(
        return_value=AccessRequestResult(record=_record(), created=True)
    )
    monkeypatch.setattr(landing.LandingAccessRequestRepository, "create", create_mock)
    # U+0130 lowercases to two code points; the normalized values exactly fit
    # PostgreSQL's 320-character email key and 64-character source columns.
    email = _email("\u0130" * 154)
    source = "\u0130" * 32

    response = TestClient(_app()).post(
        "/landing/access-requests", json={"email": email, "source": source}
    )

    assert response.status_code == 200, response.text
    kwargs = create_mock.await_args.kwargs
    assert kwargs["email"] == email
    assert kwargs["source"] == source.lower()


def test_admin_list_requires_auth(monkeypatch) -> None:
    list_mock = AsyncMock(return_value=([], 0))
    monkeypatch.setattr(
        landing.LandingAccessRequestRepository, "list_recent", list_mock
    )

    client = TestClient(_app())
    response = client.get("/admin/landing/access-requests")

    assert response.status_code == 401, response.text
    list_mock.assert_not_awaited()


def test_admin_list_returns_items(monkeypatch) -> None:
    records = [
        _record("alpha", "hero"),
        _record("beta", "cta"),
    ]
    list_mock = AsyncMock(return_value=(records, 2))
    monkeypatch.setattr(
        landing.LandingAccessRequestRepository, "list_recent", list_mock
    )

    client = TestClient(_app())
    response = client.get(
        "/admin/landing/access-requests", headers=_ADMIN_HEADERS
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2
    assert body["items"][0]["email"] == _email("alpha")
    assert body["items"][0]["source"] == "hero"
