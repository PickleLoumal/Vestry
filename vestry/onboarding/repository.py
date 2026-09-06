"""Persistence boundary for owner-scoped onboarding state."""

from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from vestry.onboarding.errors import (
    DraftVersionConflictError,
    StageApplicationInProgressError,
)
from vestry.onboarding.models import OnboardingState, OnboardingStatus, OnboardingStep


class OnboardingRepository(Protocol):
    async def get(self, owner_user_id: str) -> OnboardingState | None: ...

    async def start(self, *, owner_user_id: str) -> OnboardingState: ...

    async def replace_draft(
        self,
        *,
        owner_user_id: str,
        current_step: OnboardingStep,
        draft: dict[str, Any],
        expected_version: int,
    ) -> OnboardingState: ...

    async def claim_completion(
        self,
        *,
        owner_user_id: str,
        expected_version: int,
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

    async def release_completion(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
    ) -> None: ...


class InMemoryOnboardingRepository:
    """Deterministic repository used by service and API tests."""

    def __init__(self) -> None:
        self._states: dict[str, OnboardingState] = {}

    async def get(self, owner_user_id: str) -> OnboardingState | None:
        state = self._states.get(owner_user_id)
        return deepcopy(state) if state is not None else None

    async def start(self, *, owner_user_id: str) -> OnboardingState:
        state = self._states.get(owner_user_id)
        if state is None:
            state = OnboardingState.started(owner_user_id=owner_user_id)
            self._states[owner_user_id] = state
        elif state.status == OnboardingStatus.NOT_STARTED:
            state.status = OnboardingStatus.IN_PROGRESS
            state.current_step = OnboardingStep.PROFILE_SETUP
            state.updated_at = datetime.now(UTC)
        return deepcopy(state)

    async def replace_draft(
        self,
        *,
        owner_user_id: str,
        current_step: OnboardingStep,
        draft: dict[str, Any],
        expected_version: int,
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        if state.apply_token is not None:
            raise StageApplicationInProgressError(
                "Onboarding completion is in progress"
            )
        if state.version != expected_version:
            raise DraftVersionConflictError(
                "Onboarding was updated by another request",
                expected_version=expected_version,
                current_version=state.version,
                state=state.to_dict(),
            )
        state.draft = deepcopy(draft)
        state.current_step = current_step
        state.version += 1
        state.updated_at = datetime.now(UTC)
        return deepcopy(state)

    async def claim_completion(
        self,
        *,
        owner_user_id: str,
        expected_version: int,
        claim_token: str,
    ) -> OnboardingState:
        state = self._states[owner_user_id]
        if state.version != expected_version:
            raise DraftVersionConflictError(
                "Onboarding changed before completion",
                expected_version=expected_version,
                current_version=state.version,
                state=state.to_dict(),
            )
        now = datetime.now(UTC)
        if (
            state.apply_token is not None
            and state.apply_started_at is not None
            and state.apply_started_at > now - timedelta(minutes=5)
        ):
            raise StageApplicationInProgressError(
                "Onboarding completion is in progress"
            )
        state.apply_token = claim_token
        state.apply_started_at = now
        state.updated_at = now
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
                "The onboarding completion claim is no longer active"
            )
        now = datetime.now(UTC)
        state.status = OnboardingStatus.COMPLETED
        state.current_step = None
        state.completed_at = now
        state.updated_at = now
        state.apply_token = None
        state.apply_started_at = None
        state.completion_entity_ids_by_type = deepcopy(entity_ids_by_type)
        state.initial_health_snapshot = deepcopy(health_snapshot)
        return deepcopy(state)

    async def release_completion(
        self,
        *,
        owner_user_id: str,
        claim_token: str,
    ) -> None:
        state = self._states[owner_user_id]
        if state.apply_token != claim_token:
            return
        state.apply_token = None
        state.apply_started_at = None
        state.updated_at = datetime.now(UTC)
