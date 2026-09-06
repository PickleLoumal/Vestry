"""HTTP contracts for form-driven onboarding."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from vestry.onboarding.models import OnboardingStatus, OnboardingStep


class OnboardingStateResponse(BaseModel):
    model_config = ConfigDict(strict=False)

    status: OnboardingStatus
    current_step: OnboardingStep | None
    version: int = Field(ge=0)
    draft: dict[str, Any]
    created_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    completion_entity_ids_by_type: dict[str, list[str]] = Field(default_factory=dict)
    initial_health_snapshot: dict[str, Any] | None = None


class OnboardingDraftReplaceRequest(BaseModel):
    current_step: OnboardingStep
    draft: dict[str, Any]
    expected_version: int = Field(ge=0)


class OnboardingCompleteRequest(BaseModel):
    expected_version: int = Field(ge=0)


class OnboardingCompleteResponse(BaseModel):
    state: OnboardingStateResponse
    entity_ids_by_type: dict[str, list[str]]
    health_snapshot: dict[str, Any]
    idempotent_retry: bool
