"""HTTP contracts for conversational onboarding."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vestry.onboarding.models import (
    OnboardingStageStatus,
    OnboardingStatus,
    OnboardingStep,
)


class OnboardingStageResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    step: OnboardingStep
    status: OnboardingStageStatus
    draft: dict[str, Any]
    version: int
    confirmed_entity_ids: list[str]


class OnboardingStateResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    status: OnboardingStatus
    current_step: OnboardingStep | None
    session_id: str | None
    steps: list[OnboardingStageResponse]
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None


class OnboardingDraftReplaceRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    draft: dict[str, Any]
    expected_version: int = Field(ge=0)


class OnboardingConfirmRequest(BaseModel):
    model_config = ConfigDict(strict=False)

    expected_version: int = Field(ge=0)


class OnboardingConfirmResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    state: OnboardingStateResponse
    confirmed_step: OnboardingStep
    created_entity_ids: list[str]
    idempotent_retry: bool
