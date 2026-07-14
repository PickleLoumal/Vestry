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


class OnboardingFormFieldProgressResponse(BaseModel):
    key: str
    step: OnboardingStep
    status: Literal["completed", "current", "pending", "locked"]


class OnboardingFormProgressResponse(BaseModel):
    current_field: str | None
    completed: int = Field(ge=0)
    total: int = Field(ge=0)
    current_step_index: int | None = Field(default=None, ge=0)
    fields: list[OnboardingFormFieldProgressResponse]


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
    form_progress: OnboardingFormProgressResponse
    completion_entity_ids_by_type: dict[str, list[str]] = Field(default_factory=dict)
    initial_health_snapshot: dict[str, Any] | None = None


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


class OnboardingStageReviewResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    state: OnboardingStateResponse
    reviewed_step: OnboardingStep
    idempotent_retry: bool


class OnboardingCompleteRequest(BaseModel):
    stage_versions: dict[OnboardingStep, int]


class OnboardingCompleteResponse(BaseModel):
    state: OnboardingStateResponse
    entity_ids_by_type: dict[str, list[str]]
    health_snapshot: dict[str, Any]
    idempotent_retry: bool


class OnboardingReviewProjectionResponse(BaseModel):
    state: OnboardingStateResponse
    stage_versions: dict[OnboardingStep, int]
    drafts: dict[OnboardingStep, dict[str, Any]]
    health_preview: dict[str, Any]
    warnings: list[dict[str, Any]]
