from datetime import UTC, datetime

from vestry.onboarding.models import OnboardingStatus, OnboardingStep
from vestry.onboarding.postgres import PostgresOnboardingRepository


def test_postgres_row_maps_to_the_single_form_draft() -> None:
    now = datetime(2026, 9, 3, tzinfo=UTC)
    state = PostgresOnboardingRepository._from_mapping(
        {
            "owner_user_id": "owner-1",
            "status": "in_progress",
            "current_step": "financial-picture",
            "version": 4,
            "draft": {"preferred_name": "Ada"},
            "apply_token": None,
            "apply_started_at": None,
            "completion_entity_ids_by_type": {},
            "initial_health_snapshot": None,
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
        }
    )

    assert state.status is OnboardingStatus.IN_PROGRESS
    assert state.current_step is OnboardingStep.FINANCIAL_PICTURE
    assert state.version == 4
    assert state.draft == {"preferred_name": "Ada"}
