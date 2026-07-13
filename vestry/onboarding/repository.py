"""Persistence boundary for owner-scoped onboarding state."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from vestry.onboarding.errors import (
    DraftVersionConflictError,
    StageApplicationInProgressError,
)
from vestry.onboarding.models import (
    ONBOARDING_STEP_ORDER,
    OnboardingStageStatus,
    OnboardingState,
    OnboardingStatus,
    OnboardingStep,
    profile_focus_for_draft,
)


class OnboardingRepository(Protocol):
    async def get(self, owner_user_id: str) -> OnboardingState | None: ...

    async def start(
        self,
        *,
        owner_user_id: str,
        session_id: str,
    ) -> OnboardingState: ...

    async def save_welcome(
        self,
        *,
        owner_user_id: str,
        locale: str,
    ) -> OnboardingState: ...

    async def replace_stage_draft(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        draft: dict[str, Any],
        expected_version: int,
    ) -> OnboardingState: ...

    async def review_stage(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        next_stage_draft: dict[str, Any] | None = None,
    ) -> OnboardingState: ...

    async def claim_completion(
        self,
        *,
        owner_user_id: str,
        stage_versions: dict[OnboardingStep, int],
        claim_token: str,
    ) -> OnboardingState: ...

    async def finish_completion(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
        entity_ids_by_type: dict[str, list[str]],
        health_snapshot: dict[str, Any],
    ) -> OnboardingState: ...

    async def claim_stage_application(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        claim_token: str,
    ) -> OnboardingState: ...

    async def release_stage_application(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
    ) -> None: ...

    async def confirm_stage(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        claim_token: str,
        created_entity_ids: list[str],
        confirmed_draft: dict[str, Any] | None = None,
        next_stage_draft: dict[str, Any] | None = None,
    ) -> OnboardingState: ...


class InMemoryOnboardingRepository:
    """Deterministic repository used at the storage boundary in service/API tests."""

    def __init__(self) -> None:
        self._states: dict[str, OnboardingState] = {}

    async def get(self, owner_user_id: str) -> OnboardingState | None:
        state = self._states.get(owner_user_id)
        return deepcopy(state) if state is not None else None

    async def start(self, *, owner_user_id: str, session_id: str) -> OnboardingState:
        existing = self._states.get(owner_user_id)
        if existing is None:
            existing = OnboardingState.started(
                owner_user_id=owner_user_id,
                session_id=session_id,
            )
            self._states[owner_user_id] = existing
        return deepcopy(existing)

    async def save_welcome(self, *, owner_user_id: str, locale: str) -> OnboardingState:
        state = self._states[owner_user_id]
        stage = state.stage(OnboardingStep.BASELINE)
        desired = {**stage.draft, "locale": locale}
        if (
            not state.welcome_completed
            or state.locale != locale
            or stage.draft != desired
        ):
            stage.draft = desired
            stage.version += 1
            state.updated_at = datetime.now(UTC)
        state.locale = locale
        state.welcome_completed = True
        return deepcopy(state)

    async def replace_stage_draft(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        draft: dict[str, Any],
        expected_version: int,
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        stage = state.stage(step)
        if state.apply_token is not None:
            raise StageApplicationInProgressError(
                "The current onboarding stage is being confirmed",
                current_step=step.value,
            )
        if stage.version != expected_version:
            raise DraftVersionConflictError(
                "Draft was updated by another request",
                expected_version=expected_version,
                current_version=stage.version,
            )
        stage.draft = deepcopy(draft)
        stage.version += 1
        if (
            state.current_step == OnboardingStep.REVIEW
            and step != OnboardingStep.REVIEW
        ):
            index = ONBOARDING_STEP_ORDER.index(step)
            stage.status = OnboardingStageStatus.DRAFT
            for downstream in state.steps[index + 1 :]:
                downstream.status = OnboardingStageStatus.PENDING
            state.current_step = step
        if step in {OnboardingStep.PROFILE, OnboardingStep.PROFILE_GOALS}:
            state.profile_focus = profile_focus_for_draft(stage.draft)
        state.updated_at = datetime.now(UTC)
        return deepcopy(state)

    async def review_stage(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        next_stage_draft: dict[str, Any] | None = None,
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        stage = state.stage(step)
        if stage.version != expected_version:
            raise DraftVersionConflictError(
                "Draft was updated before review",
                expected_version=expected_version,
                current_version=stage.version,
            )
        if stage.status == OnboardingStageStatus.REVIEWED:
            return deepcopy(state)
        stage.status = OnboardingStageStatus.REVIEWED
        index = ONBOARDING_STEP_ORDER.index(step)
        if index < len(ONBOARDING_STEP_ORDER) - 1:
            next_step = ONBOARDING_STEP_ORDER[index + 1]
            state.current_step = next_step
            next_stage = state.stage(next_step)
            next_stage.status = OnboardingStageStatus.DRAFT
            if next_stage_draft is not None and not next_stage.draft:
                next_stage.draft = deepcopy(next_stage_draft)
        state.updated_at = datetime.now(UTC)
        return deepcopy(state)

    async def claim_completion(
        self,
        *,
        owner_user_id: str,
        stage_versions: dict[OnboardingStep, int],
        claim_token: str,
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        for step, expected_version in stage_versions.items():
            stage = state.stage(step)
            if stage.version != expected_version:
                raise DraftVersionConflictError(
                    "Draft was updated before completion",
                    expected_version=expected_version,
                    current_version=stage.version,
                    step=step.value,
                )
        if state.apply_token is not None:
            raise StageApplicationInProgressError(
                "Onboarding completion is already in progress",
                current_step=OnboardingStep.REVIEW.value,
            )
        state.applying_step = OnboardingStep.REVIEW
        state.apply_token = claim_token
        state.apply_started_at = datetime.now(UTC)
        return deepcopy(state)

    async def finish_completion(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
        entity_ids_by_type: dict[str, list[str]],
        health_snapshot: dict[str, Any],
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        if state.apply_token != claim_token:
            raise StageApplicationInProgressError(
                "The onboarding completion claim is no longer active",
                current_step=OnboardingStep.REVIEW.value,
            )
        timestamp = datetime.now(UTC)
        for stage in state.steps:
            stage.status = OnboardingStageStatus.CONFIRMED
        state.status = OnboardingStatus.COMPLETED
        state.current_step = None
        state.completed_at = timestamp
        state.updated_at = timestamp
        state.completion_entity_ids_by_type = deepcopy(entity_ids_by_type)
        state.initial_health_snapshot = deepcopy(health_snapshot)
        state.applying_step = None
        state.apply_token = None
        state.apply_started_at = None
        return deepcopy(state)

    async def claim_stage_application(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        claim_token: str,
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        stage = state.stage(step)
        if stage.version != expected_version:
            raise DraftVersionConflictError(
                "Draft was updated before confirmation",
                expected_version=expected_version,
                current_version=stage.version,
            )
        now = datetime.now(UTC)
        claim_is_live = (
            state.apply_token is not None
            and state.apply_started_at is not None
            and state.apply_started_at > now - timedelta(minutes=5)
        )
        if claim_is_live:
            raise StageApplicationInProgressError(
                "The current onboarding stage is being confirmed",
                current_step=step.value,
            )
        state.applying_step = step
        state.apply_token = claim_token
        state.apply_started_at = now
        state.updated_at = now
        return deepcopy(state)

    async def release_stage_application(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
    ) -> None:
        state = self._states[owner_user_id]
        if state.apply_token != claim_token:
            return
        state.applying_step = None
        state.apply_token = None
        state.apply_started_at = None
        state.updated_at = datetime.now(UTC)

    async def confirm_stage(
        self,
        *,
        owner_user_id: str,
        step: OnboardingStep,
        expected_version: int,
        claim_token: str,
        created_entity_ids: list[str],
        confirmed_draft: dict[str, Any] | None = None,
        next_stage_draft: dict[str, Any] | None = None,
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        stage = state.stage(step)
        if state.apply_token != claim_token or state.applying_step != step:
            raise StageApplicationInProgressError(
                "The onboarding confirmation claim is no longer active",
                current_step=step.value,
            )
        if stage.version != expected_version:
            raise DraftVersionConflictError(
                "Draft was updated before confirmation",
                expected_version=expected_version,
                current_version=stage.version,
            )
        stage.status = OnboardingStageStatus.CONFIRMED
        stage.confirmed_entity_ids = list(created_entity_ids)
        if confirmed_draft is not None:
            stage.draft = deepcopy(confirmed_draft)
        index = ONBOARDING_STEP_ORDER.index(step)
        timestamp = datetime.now(UTC)
        if index == len(ONBOARDING_STEP_ORDER) - 1:
            state.status = OnboardingStatus.COMPLETED
            state.current_step = None
            state.completed_at = timestamp
        else:
            next_step = ONBOARDING_STEP_ORDER[index + 1]
            state.current_step = next_step
            next_stage = state.stage(next_step)
            next_stage.status = OnboardingStageStatus.DRAFT
            if next_stage_draft is not None:
                next_stage.draft = deepcopy(next_stage_draft)
        state.updated_at = timestamp
        state.applying_step = None
        state.apply_token = None
        state.apply_started_at = None
        return deepcopy(state)
