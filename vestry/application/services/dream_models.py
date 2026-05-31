"""Application-layer Dream run DTOs shared by runtime and presentation."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class DreamRunEventItem(BaseModel):
    """Replayable event emitted during a persistent Dream run."""

    model_config = ConfigDict(strict=False)

    run_id: UUID
    seq: int
    event: str
    phase: str | None = None
    message: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class DreamRunSummary(BaseModel):
    """Summary row for Dream run history and status use cases."""

    model_config = ConfigDict(strict=False)

    id: UUID
    user_id: str
    trigger: str
    force: bool = False
    retry_of_run_id: UUID | None = None
    status: str
    current_phase: str | None = None
    gate_status: str | None = None
    gate_detail: str | None = None
    sessions_since_last: int = 0
    inventory_size: int = 0
    profile_candidate_count: int = 0
    ops_proposed: int = 0
    ops_applied: int = 0
    deleted_ids: list[UUID] = Field(default_factory=list)
    superseded_ids: list[UUID] = Field(default_factory=list)
    rewritten_ids: list[UUID] = Field(default_factory=list)
    validated_ops: list[dict[str, Any]] = Field(default_factory=list)
    usage: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    cancel_requested_at: datetime | None = None
    cancel_reason: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
