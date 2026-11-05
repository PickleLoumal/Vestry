from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import onboarding

OWNER_ID = UUID("11111111-1111-1111-1111-111111111111")


class _RecordingApplier:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def apply(self, **kwargs: Any) -> dict[str, list[str]]:
        self.calls.append(kwargs)
        return kwargs["csv_entity_ids_by_type"] or {}


def _client(
    *,
    service: OnboardingService | None = None,
    csv_service: object | None = None,
) -> TestClient:
    service = service or OnboardingService(repository=InMemoryOnboardingRepository())
    app = FastAPI()
    app.include_router(onboarding.router, prefix="/onboarding")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        id=OWNER_ID,
        username="new-user",
        display_name=None,
        avatar_url=None,
        is_admin=False,
        via="session",
    )
    app.dependency_overrides[onboarding.get_onboarding_service] = lambda: service
    app.dependency_overrides[onboarding.get_csv_import_service] = lambda: (
        csv_service or object()
    )
    return TestClient(app)


def test_start_is_idempotent_and_uses_the_form_flow() -> None:
    client = _client()

    first = client.post("/onboarding/start")
    second = client.post("/onboarding/start")

    assert first.status_code == 200
    assert first.json() == second.json()
    assert first.json()["current_step"] == "profile-setup"
    assert first.json()["draft"] == {}
    assert first.json()["version"] == 0


def test_duplicate_names_return_safe_error_and_can_be_corrected() -> None:
    applier = _RecordingApplier()
    client = _client(
        service=OnboardingService(
            repository=InMemoryOnboardingRepository(), applier=applier
        )
    )
    client.post("/onboarding/start")
    draft = {
        "source": "manual",
        "preferred_name": "Ada",
        "reporting_currency": "HKD",
        "average_monthly_take_home_income": "50000",
        "average_monthly_all_in_expenses": "28000",
        "income_stability": "stable",
        "accounts": [
            {"name": "test", "currency_code": "HKD", "is_liquid": True},
            {"name": " TEST ", "currency_code": "HKD", "is_liquid": False},
        ],
        "categories": [{"name": "Food", "category_type": "expense"}],
    }
    saved = client.put(
        "/onboarding/draft",
        json={
            "current_step": "review",
            "expected_version": 0,
            "draft": draft,
        },
    ).json()
    failed = client.post(
        "/onboarding/complete", json={"expected_version": saved["version"]}
    )
    assert failed.status_code == 422
    detail = failed.json()["detail"]
    assert detail["code"] == "invalid_stage_draft"
    assert detail["validation_errors"] == [
        {
            "type": "value_error",
            "loc": [],
            "msg": "Value error, account names must be unique",
        }
    ]
    assert not applier.calls
    assert client.get("/onboarding/state").json()["draft"] == draft
    draft["accounts"][1]["name"] = "Savings"
    corrected = client.put(
        "/onboarding/draft",
        json={
            "current_step": "review",
            "expected_version": saved["version"],
            "draft": draft,
        },
    ).json()
    response = client.post(
        "/onboarding/complete", json={"expected_version": corrected["version"]}
    )
    assert response.status_code == 200
    assert len(applier.calls) == 1


def test_whole_draft_replace_is_versioned_and_recoverable() -> None:
    client = _client()
    client.post("/onboarding/start")
    draft = {"source": "manual", "preferred_name": "Ada"}

    response = client.put(
        "/onboarding/draft",
        json={
            "current_step": "manual-account",
            "expected_version": 0,
            "draft": draft,
        },
    )

    assert response.status_code == 200
    assert response.json()["current_step"] == "manual-account"
    assert response.json()["draft"] == draft
    assert response.json()["version"] == 1
    assert client.get("/onboarding/state").json()["draft"] == draft


@pytest.mark.parametrize(
    ("source", "expected_step"),
    [(None, "manual-account"), ("manual", "manual-account"), ("csv", "upload")],
)
def test_legacy_api_key_step_resumes_at_account_setup(
    source: str | None, expected_step: str
) -> None:
    client = _client()
    client.post("/onboarding/start")
    draft = {"preferred_name": "Ada"}
    if source is not None:
        draft["source"] = source
    response = client.put(
        "/onboarding/draft",
        json={
            "current_step": "api-keys",
            "expected_version": 0,
            "draft": draft,
        },
    )
    assert response.status_code == 200
    state = client.get("/onboarding/state").json()
    assert response.json() == state
    assert state["current_step"] == expected_step
    assert state["version"] == 1
    assert state["draft"] == draft
    resumed = client.put(
        "/onboarding/draft",
        json={
            "current_step": expected_step,
            "expected_version": state["version"],
            "draft": draft,
        },
    )
    assert resumed.status_code == 200
    assert resumed.json()["current_step"] == expected_step
    assert resumed.json()["version"] == 2
    assert resumed.json()["draft"] == draft


def test_stale_draft_write_returns_the_latest_server_state() -> None:
    client = _client()
    client.post("/onboarding/start")
    client.put(
        "/onboarding/draft",
        json={
            "current_step": "source",
            "expected_version": 0,
            "draft": {"preferred_name": "Ada"},
        },
    )

    response = client.put(
        "/onboarding/draft",
        json={
            "current_step": "source",
            "expected_version": 0,
            "draft": {"preferred_name": "Grace"},
        },
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "draft_version_conflict"
    assert detail["state"]["version"] == 1
    assert detail["state"]["draft"]["preferred_name"] == "Ada"


def test_csv_completion_uses_entities_from_the_owner_scoped_server_session() -> None:
    session_id = UUID("22222222-2222-2222-2222-222222222222")
    applier = _RecordingApplier()
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(), applier=applier
    )

    class _CsvService:
        async def get_import(self, **kwargs: object) -> object:
            assert kwargs == {
                "owner_user_id": str(OWNER_ID),
                "session_id": session_id,
            }
            return SimpleNamespace(
                id=session_id,
                entity_setup={
                    "accounts_confirmed_at": "2026-09-03T00:00:00Z",
                    "categories_confirmed_at": "2026-09-03T00:00:00Z",
                },
                account_matches=[{"entity_id": "account-from-server"}],
                category_matches=[{"entity_id": "category-from-server"}],
            )

    client = _client(service=service, csv_service=_CsvService())
    client.post("/onboarding/start")
    saved = client.put(
        "/onboarding/draft",
        json={
            "current_step": "review",
            "expected_version": 0,
            "draft": {
                "source": "csv",
                "preferred_name": "Ada",
                "reporting_currency": "HKD",
                "average_monthly_take_home_income": "50000",
                "average_monthly_all_in_expenses": "28000",
                "income_stability": "stable",
                "accounts": [],
                "categories": [],
                "csv_import_session_id": str(session_id),
            },
        },
    ).json()

    response = client.post(
        "/onboarding/complete", json={"expected_version": saved["version"]}
    )

    assert response.status_code == 200
    assert response.json()["entity_ids_by_type"] == {
        "accounts": ["account-from-server"],
        "categories": ["category-from-server"],
    }
    assert applier.calls[0]["csv_entity_ids_by_type"] == {
        "accounts": ["account-from-server"],
        "categories": ["category-from-server"],
    }
