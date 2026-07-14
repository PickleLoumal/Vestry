from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import onboarding

OWNER_ID = UUID("11111111-1111-1111-1111-111111111111")


def _client() -> TestClient:
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        session_id_factory=lambda: "onboarding-session-1",
    )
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
    return TestClient(app)


def test_start_is_idempotent_and_uses_the_six_stage_flow() -> None:
    client = _client()

    first = client.post("/onboarding/start")
    second = client.post("/onboarding/start")

    assert first.json() == second.json()
    assert first.json()["current_step"] == "baseline"
    assert [row["step"] for row in first.json()["steps"]] == [
        "baseline",
        "profile",
        "accounts",
        "categories",
        "budget",
        "review",
    ]


def test_state_exposes_authoritative_field_progress_for_the_next_animation_target() -> (
    None
):
    client = _client()

    started = client.post("/onboarding/start").json()

    assert started["form_progress"]["current_field"] == "baseline.preferred_name"
    assert [row["key"] for row in started["form_progress"]["fields"][:3]] == [
        "baseline.preferred_name",
        "baseline.reporting_currency",
        "baseline.average_monthly_take_home_income",
    ]
    assert started["form_progress"]["fields"][0]["status"] == "current"

    partial = client.put(
        "/onboarding/stages/baseline/draft",
        json={"expected_version": 0, "draft": {"preferred_name": "Jacky"}},
    ).json()
    assert partial["form_progress"]["current_field"] == "baseline.reporting_currency"

    advanced = client.put(
        "/onboarding/stages/baseline/draft",
        json={
            "expected_version": 1,
            "draft": {
                "reporting_currency": "HKD",
                "preferred_name": "Jacky",
            },
        },
    ).json()
    assert (
        advanced["form_progress"]["current_field"]
        == "baseline.average_monthly_take_home_income"
    )
    assert advanced["form_progress"]["completed"] == 2


def test_stale_baseline_draft_returns_latest_state() -> None:
    client = _client()
    client.post("/onboarding/start")
    client.put(
        "/onboarding/stages/baseline/draft",
        json={"expected_version": 0, "draft": {"preferred_name": "Jacky"}},
    )

    response = client.put(
        "/onboarding/stages/baseline/draft",
        json={"expected_version": 0, "draft": {"preferred_name": "Someone else"}},
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "draft_version_conflict"
    assert response.json()["detail"]["state"]["steps"][0]["version"] == 1


def test_review_rejects_an_incomplete_baseline_without_advancing() -> None:
    client = _client()
    client.post("/onboarding/start")
    client.put(
        "/onboarding/stages/baseline/draft",
        json={"expected_version": 0, "draft": {"preferred_name": "Jacky"}},
    )

    response = client.post(
        "/onboarding/stages/baseline/review",
        json={"expected_version": 1},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_stage_draft"
    assert client.get("/onboarding/state").json()["current_step"] == "baseline"
