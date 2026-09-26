"""Explicit construction-only onboarding facade for runtime wiring tests."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from vestry.onboarding.models import OnboardingState
from vestry.onboarding.service import OnboardingCompletion, OnboardingStageReview


class ConstructionOnlyOnboardingFacade:
    """Expose inactive state and fail if a test executes an onboarding write."""

    async def get_state(self, owner_user_id: str) -> OnboardingState:
        return OnboardingState.not_started(owner_user_id)

    async def replace_stage_draft(
        self,
        owner_user_id: str,
        step: str,
        draft: Mapping[str, Any],
        expected_version: int,
    ) -> OnboardingState:
        del owner_user_id, step, draft, expected_version
        raise AssertionError("construction-only onboarding facade was invoked")

    async def review_stage(
        self,
        owner_user_id: str,
        step: str,
        expected_version: int,
    ) -> OnboardingStageReview:
        del owner_user_id, step, expected_version
        raise AssertionError("construction-only onboarding facade was invoked")

    async def complete(
        self,
        owner_user_id: str,
        stage_versions: Mapping[str, int],
    ) -> OnboardingCompletion:
        del owner_user_id, stage_versions
        raise AssertionError("construction-only onboarding facade was invoked")




__all__ = [
    "ConstructionOnlyOnboardingFacade",
]
