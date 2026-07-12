from __future__ import annotations

from uuid import UUID

from fastapi import FastAPI
from fastapi.testclient import TestClient

from vestry.onboarding.repository import InMemoryOnboardingRepository
from vestry.onboarding.service import OnboardingService
from vestry.presentation.dependencies.auth import CurrentUser, get_current_user
from vestry.presentation.routers import onboarding

OWNER_ID = UUID("11111111-1111-1111-1111-111111111111")


def _client(*, stage_applier=None) -> TestClient:
    service = OnboardingService(
        repository=InMemoryOnboardingRepository(),
        session_id_factory=lambda: "onboarding-session-1",
        stage_applier=stage_applier,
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


def test_start_is_idempotent_and_get_resumes_the_same_session() -> None:
    client = _client()

    first = client.post("/onboarding/start")
    second = client.post("/onboarding/start")
    resumed = client.get("/onboarding/state")

    assert first.status_code == 200
    assert second.status_code == 200
    assert resumed.status_code == 200
    assert first.json() == second.json() == resumed.json()
    assert resumed.json()["status"] == "in_progress"
    assert resumed.json()["current_step"] == "profile_goals"
    assert resumed.json()["session_id"] == "onboarding-session-1"
    assert resumed.json()["steps"][0] == {
        "step": "profile_goals",
        "status": "draft",
        "draft": {},
        "version": 0,
        "confirmed_entity_ids": [],
    }


def test_current_stage_draft_can_be_replaced_with_optimistic_version() -> None:
    client = _client()
    client.post("/onboarding/start")

    response = client.put(
        "/onboarding/stages/profile_goals/draft",
        json={
            "expected_version": 0,
            "draft": {
                "preferences": {
                    "language": "zh-HK",
                    "tone": "direct",
                }
            },
        },
    )

    assert response.status_code == 200
    stage = response.json()["steps"][0]
    assert stage["version"] == 1
    assert stage["draft"] == {
        "preferences": {"language": "zh-HK", "tone": "direct"}
    }


def test_stale_draft_write_returns_409_with_latest_state() -> None:
    client = _client()
    client.post("/onboarding/start")
    client.put(
        "/onboarding/stages/profile_goals/draft",
        json={"expected_version": 0, "draft": {"preferences": {"tone": "direct"}}},
    )

    response = client.put(
        "/onboarding/stages/profile_goals/draft",
        json={"expected_version": 0, "draft": {"preferences": {"tone": "warm"}}},
    )

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert detail["code"] == "draft_version_conflict"
    assert detail["expected_version"] == 0
    assert detail["current_version"] == 1
    assert detail["state"]["steps"][0]["draft"] == {
        "preferences": {"tone": "direct"}
    }


def test_confirm_profile_goals_advances_to_accounts_and_returns_entities() -> None:
    class _StageApplier:
        async def apply(self, *, owner_user_id, step, draft, idempotency_key):
            assert owner_user_id == str(OWNER_ID)
            assert step.value == "profile_goals"
            assert draft["goals"][0]["status"] == "active"
            assert idempotency_key.endswith(":profile_goals:1")
            return ["memory-1", "goal-1"]

    client = _client(stage_applier=_StageApplier())
    client.post("/onboarding/start")
    saved = client.put(
        "/onboarding/stages/profile_goals/draft",
        json={
            "expected_version": 0,
            "draft": {
                "preferences": {
                    "language": "zh-HK",
                    "tone": "balanced",
                    "explanation_depth": "brief",
                    "risk_posture": "balanced",
                },
                "goals": [
                    {
                        "draft_id": "goal-draft-1",
                        "title": "Build a six-month emergency fund",
                        "priority": "critical",
                        "primary_metric": {
                            "metric_id": "survival_runway.months",
                            "operator": "gte",
                            "target_value": 6,
                            "unit": "months",
                        },
                    }
                ],
            },
        },
    )

    response = client.post(
        "/onboarding/stages/profile_goals/confirm",
        json={"expected_version": saved.json()["steps"][0]["version"]},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["confirmed_step"] == "profile_goals"
    assert body["created_entity_ids"] == ["memory-1", "goal-1"]
    assert body["idempotent_retry"] is False
    assert body["state"]["current_step"] == "accounts"
    assert body["state"]["steps"][0]["status"] == "confirmed"
    assert body["state"]["steps"][1]["status"] == "draft"


def test_confirm_rejects_unknown_profile_preference_without_advancing() -> None:
    class _StageApplier:
        async def apply(self, **_kwargs):
            raise AssertionError("invalid draft must not be applied")

    client = _client(stage_applier=_StageApplier())
    client.post("/onboarding/start")
    client.put(
        "/onboarding/stages/profile_goals/draft",
        json={
            "expected_version": 0,
            "draft": {
                "preferences": {
                    "language": "zh-HK",
                    "tone": "sarcastic",
                    "explanation_depth": "brief",
                    "risk_posture": "balanced",
                },
                "goals": [
                    {
                        "draft_id": "goal-draft-1",
                        "title": "Build a six-month emergency fund",
                        "priority": "critical",
                        "primary_metric": {
                            "metric_id": "survival_runway.months",
                            "operator": "gte",
                            "target_value": 6,
                        },
                    }
                ],
            },
        },
    )

    response = client.post(
        "/onboarding/stages/profile_goals/confirm",
        json={"expected_version": 1},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "invalid_stage_draft"
    state = client.get("/onboarding/state").json()
    assert state["current_step"] == "profile_goals"
    assert state["steps"][0]["status"] == "draft"


def test_stage_application_failure_does_not_advance_state() -> None:
    class _StageApplier:
        async def apply(self, **_kwargs):
            raise RuntimeError("memory unavailable")

    client = _client(stage_applier=_StageApplier())
    client.post("/onboarding/start")
    client.put(
        "/onboarding/stages/profile_goals/draft",
        json={
            "expected_version": 0,
            "draft": {
                "preferences": {
                    "language": "zh-HK",
                    "tone": "balanced",
                    "explanation_depth": "brief",
                    "risk_posture": "balanced",
                },
                "goals": [
                    {
                        "draft_id": "goal-draft-1",
                        "title": "Build a six-month emergency fund",
                        "priority": "critical",
                        "primary_metric": {
                            "metric_id": "survival_runway.months",
                            "operator": "gte",
                            "target_value": 6,
                        },
                    }
                ],
            },
        },
    )

    response = client.post(
        "/onboarding/stages/profile_goals/confirm",
        json={"expected_version": 1},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == {
        "code": "stage_application_failed",
        "message": "Unable to apply onboarding stage",
        "reason": "formal_write_failed",
    }
    state = client.get("/onboarding/state").json()
    assert state["current_step"] == "profile_goals"
    assert state["steps"][0]["status"] == "draft"
