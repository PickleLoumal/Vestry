"""Stable state-machine errors shared by HTTP and runtime adapters."""

from __future__ import annotations

from typing import Any


class OnboardingError(RuntimeError):
    code = "onboarding_error"

    def __init__(self, message: str, **context: Any) -> None:
        self.message = message
        self.context = context
        super().__init__(message)

    def to_detail(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, **self.context}


class OnboardingNotStartedError(OnboardingError):
    code = "onboarding_not_started"


class OnboardingCompletedError(OnboardingError):
    code = "onboarding_completed"


class StageOutOfOrderError(OnboardingError):
    code = "stage_out_of_order"


class DraftVersionConflictError(OnboardingError):
    code = "draft_version_conflict"


class StageApplicationInProgressError(OnboardingError):
    code = "stage_application_in_progress"


class InvalidStageDraftError(OnboardingError):
    code = "invalid_stage_draft"


class StageApplicationError(OnboardingError):
    code = "stage_application_failed"
