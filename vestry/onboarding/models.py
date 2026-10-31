"""Domain values for the form-driven onboarding lifecycle."""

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
    """Recoverable screens in the production onboarding flow."""

    PROFILE_SETUP = "profile-setup"
    API_KEYS = "api-keys"
    SOURCE = "source"
    UPLOAD = "upload"
    ACCOUNTS = "accounts"
    MANUAL_ACCOUNT = "manual-account"
    CATEGORIES = "categories"
    FINANCIAL_PICTURE = "financial-picture"
    REVIEW = "review"


@dataclass(slots=True)
class OnboardingState:
    owner_user_id: str
    status: OnboardingStatus
    current_step: OnboardingStep | None
    version: int
    draft: dict[str, Any] = field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    apply_token: str | None = None
    apply_started_at: datetime | None = None
    completion_entity_ids_by_type: dict[str, list[str]] = field(default_factory=dict)
    initial_health_snapshot: dict[str, Any] | None = None

    @classmethod
    def not_started(cls, owner_user_id: str) -> OnboardingState:
        return cls(
            owner_user_id=owner_user_id,
            status=OnboardingStatus.NOT_STARTED,
            current_step=OnboardingStep.PROFILE_SETUP,
            version=0,
        )

    @classmethod
    def started(
        cls,
        *,
        owner_user_id: str,
        now: datetime | None = None,
    ) -> OnboardingState:
        timestamp = now or datetime.now(UTC)
        return cls(
            owner_user_id=owner_user_id,
            status=OnboardingStatus.IN_PROGRESS,
            current_step=OnboardingStep.PROFILE_SETUP,
            version=0,
            created_at=timestamp,
            updated_at=timestamp,
        )

    def to_dict(self) -> dict[str, Any]:
        def timestamp(value: datetime | None) -> str | None:
            return value.isoformat() if value is not None else None

        step = self.current_step
        if step == OnboardingStep.API_KEYS:
            step = (
                OnboardingStep.UPLOAD
                if self.draft.get("source") == "csv"
                else OnboardingStep.MANUAL_ACCOUNT
            )
        return {
            "status": self.status.value,
            "current_step": step.value if step else None,
            "version": self.version,
            "draft": self.draft,
            "created_at": timestamp(self.created_at),
            "updated_at": timestamp(self.updated_at),
            "completed_at": timestamp(self.completed_at),
            "completion_entity_ids_by_type": {
                key: list(values)
                for key, values in self.completion_entity_ids_by_type.items()
            },
            "initial_health_snapshot": self.initial_health_snapshot,
        }
