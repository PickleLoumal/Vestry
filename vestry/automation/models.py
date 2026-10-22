"""Domain records shared by Automation persistence, scheduling, and HTTP seams."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vestry.application.services.session_read_state import SessionReadState
from vestry.attribution.tool_evidence import EvidenceObservation
from vestry.automation.publication import (
    AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
    AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
)


class AutomationStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"


class AutomationRunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    NEEDS_APPROVAL = "needs_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AutomationRunTrigger(StrEnum):
    SCHEDULED = "scheduled"
    EVENT = "event"
    MANUAL = "manual"


class AutomationAttemptStatus(StrEnum):
    RUNNING = "running"
    NEEDS_APPROVAL = "needs_approval"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class AutomationMemoryStatus(StrEnum):
    PENDING = "pending"
    STAGED = "staged"
    APPENDED = "appended"
    FAILED = "failed"


class AutomationRunResult(BaseModel):
    """Versioned result projected from verified answer and publication outputs."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    schema_version: Literal[2] = 2
    title: str | None = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_TITLE_MAX_CHARS,
    )
    summary: str | None = Field(
        min_length=1,
        max_length=AUTOMATION_PUBLICATION_SUMMARY_MAX_CHARS,
    )
    publication_availability: Literal["available", "unavailable"]
    publication_verification_status: Literal["passed", "flagged", "unavailable"]
    full_text: str = Field(min_length=1)
    document_id: str = Field(min_length=1)
    document_digest: str = Field(min_length=64, max_length=64)
    source: Literal["verified_answer_output"] = "verified_answer_output"

    @model_validator(mode="after")
    def validate_publication_availability(self) -> AutomationRunResult:
        has_publication = self.title is not None and self.summary is not None
        if (self.title is None) != (self.summary is None):
            raise ValueError("publication title and summary must be present together")
        expected = "available" if has_publication else "unavailable"
        if self.publication_availability != expected:
            raise ValueError(
                "publication_availability must match title and summary presence"
            )
        status_available = self.publication_verification_status != "unavailable"
        if status_available != has_publication:
            raise ValueError(
                "publication_verification_status must match publication availability"
            )
        return self


class AutomationInsightResult(BaseModel):
    """One lightweight system Automation output; no Chat/attribution document."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    schema_version: Literal[3] = 3
    title: str = Field(min_length=1, max_length=32)
    text: str = Field(min_length=1, max_length=1600)


@dataclass(frozen=True, slots=True)
class Automation:
    id: UUID
    user_id: str
    name: str
    instruction: str
    status: AutomationStatus
    triggers: dict[str, Any]
    kind: Literal["user", "system"] = "user"
    meta: dict[str, Any] = field(default_factory=dict)
    execution_config: dict[str, Any] = field(default_factory=dict)
    grants: tuple[dict[str, Any], ...] = ()
    version: int = 1
    next_run_at: datetime | None = None
    consecutive_failures: int = 0
    pause_reason: str | None = None
    event_cursor_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AutomationRun:
    id: UUID
    automation_id: UUID
    user_id: str
    trigger: AutomationRunTrigger
    status: AutomationRunStatus
    occurrence_key: str
    scheduled_for: datetime | None
    available_at: datetime
    instruction_snapshot: str
    config_snapshot: dict[str, Any] = field(default_factory=dict)
    grants_snapshot: tuple[dict[str, Any], ...] = ()
    trigger_evidence_snapshot: tuple[EvidenceObservation, ...] = ()
    contributing_event_ids: tuple[str, ...] = ()
    definition_version: int = 1
    attempt_count: int = 0
    coalesced_count: int = 0
    read_state: SessionReadState | None = None
    error: str | None = None
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    attempts: tuple[AutomationRunAttempt, ...] = ()
    result: AutomationRunResult | AutomationInsightResult | None = None


@dataclass(frozen=True, slots=True)
class AutomationRunAttempt:
    id: UUID
    run_id: UUID
    user_id: str
    attempt_no: int
    chat_run_id: str
    session_id: str
    status: AutomationAttemptStatus
    lease_owner: str
    lease_expires_at: datetime
    heartbeat_at: datetime
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    memory_status: AutomationMemoryStatus = AutomationMemoryStatus.PENDING
    memory_error: str | None = None
    pending_memory_bullets: tuple[str, ...] = ()
    memory_entry_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class ClaimedAutomationRun:
    run: AutomationRun
    attempt: AutomationRunAttempt
    automation_name: str
    automation_kind: Literal["user", "system"] = "user"


@dataclass(frozen=True, slots=True)
class AutomationAttemptContext:
    automation: Automation
    run: AutomationRun
    attempt: AutomationRunAttempt
