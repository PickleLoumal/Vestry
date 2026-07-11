"""Domain values for the four-step onboarding state machine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class OnboardingStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"


class OnboardingStep(StrEnum):
    PROFILE_GOALS = "profile_goals"
    ACCOUNTS = "accounts"
    CATEGORIES = "categories"
    BUDGET = "budget"


ONBOARDING_STEP_ORDER: tuple[OnboardingStep, ...] = (
    OnboardingStep.PROFILE_GOALS,
    OnboardingStep.ACCOUNTS,
    OnboardingStep.CATEGORIES,
    OnboardingStep.BUDGET,
)


class OnboardingStageStatus(StrEnum):
    PENDING = "pending"
    DRAFT = "draft"
    CONFIRMED = "confirmed"


@dataclass(slots=True)
class OnboardingStage:
    step: OnboardingStep
    status: OnboardingStageStatus = OnboardingStageStatus.PENDING
    draft: dict[str, Any] = field(default_factory=dict)
    version: int = 0
    confirmed_entity_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "step": self.step.value,
            "status": self.status.value,
            "draft": self.draft,
            "version": self.version,
            "confirmed_entity_ids": list(self.confirmed_entity_ids),
        }


@dataclass(slots=True)
class OnboardingState:
    owner_user_id: str
    status: OnboardingStatus
    current_step: OnboardingStep | None
    session_id: str | None
    steps: list[OnboardingStage]
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    applying_step: OnboardingStep | None = None
    apply_token: str | None = None
    apply_started_at: datetime | None = None

    @classmethod
    def not_started(cls, owner_user_id: str) -> OnboardingState:
        return cls(
            owner_user_id=owner_user_id,
            status=OnboardingStatus.NOT_STARTED,
            current_step=OnboardingStep.PROFILE_GOALS,
            session_id=None,
            steps=[OnboardingStage(step=step) for step in ONBOARDING_STEP_ORDER],
        )

    @classmethod
    def started(
        cls,
        *,
        owner_user_id: str,
        session_id: str,
        now: datetime | None = None,
    ) -> OnboardingState:
        timestamp = now or datetime.now(UTC)
        stages = [OnboardingStage(step=step) for step in ONBOARDING_STEP_ORDER]
        stages[0].status = OnboardingStageStatus.DRAFT
        return cls(
            owner_user_id=owner_user_id,
            status=OnboardingStatus.IN_PROGRESS,
            current_step=OnboardingStep.PROFILE_GOALS,
            session_id=session_id,
            steps=stages,
            created_at=timestamp,
            updated_at=timestamp,
        )

    def stage(self, step: OnboardingStep) -> OnboardingStage:
        return next(stage for stage in self.steps if stage.step == step)

    def to_dict(self) -> dict[str, Any]:
        def serialize_timestamp(value: datetime | None) -> str | None:
            return value.isoformat() if value is not None else None

        return {
            "status": self.status.value,
            "current_step": self.current_step.value if self.current_step else None,
            "session_id": self.session_id,
            "steps": [stage.to_dict() for stage in self.steps],
            "created_at": serialize_timestamp(self.created_at),
            "updated_at": serialize_timestamp(self.updated_at),
            "completed_at": serialize_timestamp(self.completed_at),
        }
