"""HTTP contracts for conversational onboarding."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from vestry.onboarding.models import (
    OnboardingProfileFocus,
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
    locale: str | None = None
    welcome_completed: bool = False
    profile_focus: OnboardingProfileFocus = OnboardingProfileFocus.ABOUT_ME
    section_completion: dict[str, float] = Field(default_factory=dict)


class OnboardingWelcomeRequest(BaseModel):
    locale: Literal["en", "zh-Hans", "zh-Hant", "es", "fr", "de", "pt", "ja", "ko"]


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
