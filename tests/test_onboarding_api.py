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


def test_welcome_language_is_saved_idempotently_and_initializes_profile_draft() -> None:
    client = _client()
    client.post("/onboarding/start")

    first = client.put("/onboarding/welcome", json={"locale": "zh-Hant"})
    resumed = client.get("/onboarding/state")
    retry = client.put("/onboarding/welcome", json={"locale": "zh-Hant"})

    assert first.status_code == 200
    assert resumed.json() == retry.json()
    assert resumed.json()["locale"] == "zh-Hant"
    assert resumed.json()["welcome_completed"] is True
    assert resumed.json()["profile_focus"] == "about_me"
    assert resumed.json()["steps"][0]["draft"] == {
        "about_me": {},
        "preferences": {
            "language": "zh-Hant",
            "tone": "balanced",
            "explanation_depth": "standard",
        },
        "goals": [],
    }


def test_profile_draft_focus_advances_from_about_me_to_profile_ready() -> None:
    client = _client()
    client.post("/onboarding/start")
    welcomed = client.put("/onboarding/welcome", json={"locale": "en"}).json()

    about_me = client.put(
        "/onboarding/stages/profile_goals/draft",
        json={
            "expected_version": welcomed["steps"][0]["version"],
            "draft": {
                **welcomed["steps"][0]["draft"],
                "about_me": {
                    "preferred_name": "Jacky",
                    "age": 23,
                    "gender": "male",
                    "occupation": "student",
                },
            },
        },
    ).json()
    assert about_me["profile_focus"] == "style"
    assert about_me["section_completion"] == {
        "about_me": 1.0,
        "style": 0.75,
        "goals": 0.0,
        "accounts": 0.0,
        "categories": 0.0,
        "budget": 0.0,
    }

    styled_draft = about_me["steps"][0]["draft"]
    styled_draft["preferences"]["risk_posture"] = "balanced"
    styled = client.put(
        "/onboarding/stages/profile_goals/draft",
        json={
            "expected_version": about_me["steps"][0]["version"],
            "draft": styled_draft,
        },
    ).json()
    assert styled["profile_focus"] == "goals"

    goals_draft = styled["steps"][0]["draft"]
    goals_draft["goals"] = [
        {
            "draft_id": "goal-home",
            "title": "Build a home deposit",
            "priority": "critical",
            "target_date": "2028-12-31",
            "primary_metric": {
                "metric_id": "home_deposit",
                "operator": "gte",
                "target_value": 500000,
                "unit": "HKD",
            },
        }
    ]
    ready = client.put(
        "/onboarding/stages/profile_goals/draft",
        json={
            "expected_version": styled["steps"][0]["version"],
            "draft": goals_draft,
        },
    ).json()

    assert ready["profile_focus"] == "profile_ready"
    assert sum(ready["section_completion"].values()) == 3.0
    assert client.get("/onboarding/state").json()["profile_focus"] == "profile_ready"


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
    assert stage["draft"] == {"preferences": {"language": "zh-HK", "tone": "direct"}}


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
    assert detail["state"]["steps"][0]["draft"] == {"preferences": {"tone": "direct"}}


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
