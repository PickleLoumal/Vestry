"""Validated API contracts for authenticated beta feedback."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FeedbackCategory = Literal["bug", "idea", "question", "ai_response", "other"]
FeedbackSource = Literal["help_menu", "settings", "thumbs_down"]
FeedbackReason = Literal[
    "incorrect", "unclear", "missing_context", "tool_data_problem", "other"
]


class FeedbackContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str | None = Field(default=None, max_length=128)
    interaction_id: str | None = Field(default=None, max_length=128)
    message_id: str | None = Field(default=None, max_length=128)

    @field_validator("session_id", "interaction_id", "message_id")
    @classmethod
    def _clean_optional_string(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class FeedbackRecentEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Literal[
        "app_started",
        "app_ready",
        "app_start_failed",
        "auth_started",
        "auth_completed",
        "auth_failed",
        "onboarding_started",
        "onboarding_completed",
        "account_created",
        "import_started",
        "import_completed",
        "import_failed",
        "chat_run_started",
        "chat_run_completed",
        "chat_run_failed",
        "chat_run_cancelled",
        "proposal_reviewed",
        "feedback_opened",
        "feedback_submitted",
        "feedback_queued",
        "feedback_failed",
        "sidecar_start_failed",
        "sidecar_restarted",
        "update_available",
        "update_installed",
        "update_failed",
        "telemetry_preference_changed",
    ]
    occurred_at: datetime
    result: str | None = Field(default=None, max_length=64)
    error_code: str | None = Field(
        default=None, max_length=64, pattern=r"^[a-zA-Z0-9_.:-]+$"
    )


class FeedbackDiagnostics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    app_version: str | None = Field(default=None, max_length=64)
    backend_version: str | None = Field(default=None, max_length=64)
    database_schema_version: str | None = Field(default=None, max_length=64)
    os_version: str | None = Field(default=None, max_length=64)
    architecture: str | None = Field(default=None, max_length=32)
    locale: str | None = Field(default=None, max_length=32)
    sidecar_state: str | None = Field(default=None, max_length=32)
    error_codes: list[str] = Field(default_factory=list, max_length=20)
    recent_events: list[FeedbackRecentEvent] = Field(
        default_factory=list, max_length=20
    )
    sentry_event_id: str | None = Field(default=None, max_length=64)

    @field_validator("error_codes")
    @classmethod
    def _validate_error_codes(cls, values: list[str]) -> list[str]:
        for value in values:
            if (
                not value
                or len(value) > 64
                or not all(char.isalnum() or char in "_.:-" for char in value)
            ):
                raise ValueError("Invalid diagnostic error code")
        return values


class FeedbackCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    idempotency_key: UUID
    category: FeedbackCategory
    source: FeedbackSource
    reasons: list[FeedbackReason] = Field(default_factory=list, max_length=5)
    # Existing seven-day desktop outboxes can contain this field during rollout.
    reason: FeedbackReason | None = None
    message: str = Field(min_length=1, max_length=5000)
    allow_contact: bool = False
    installation_id: UUID | None = None
    app_version: str | None = Field(default=None, max_length=64)
    build_sha: str | None = Field(default=None, max_length=64)
    platform: str | None = Field(default=None, max_length=32)
    architecture: str | None = Field(default=None, max_length=32)
    locale: str | None = Field(default=None, max_length=32)
    diagnostics: FeedbackDiagnostics | None = None
    context: FeedbackContext | None = None

    @field_validator("message")
    @classmethod
    def _clean_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Feedback message is required")
        return cleaned

    @model_validator(mode="after")
    def _validate_feedback_relationships(self) -> FeedbackCreate:
        combined = list(
            dict.fromkeys([*self.reasons, *([self.reason] if self.reason else [])])
        )
        self.reasons = combined
        if combined and self.category != "ai_response":
            raise ValueError("Feedback reasons require an AI response")
        if self.source == "thumbs_down" and self.category != "ai_response":
            raise ValueError("Thumbs-down feedback must reference an AI response")
        return self


class FeedbackReceipt(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: UUID
    short_id: str = Field(serialization_alias="shortId")
    state: Literal["received", "queued_for_notification"]
    created_at: datetime = Field(serialization_alias="createdAt")
