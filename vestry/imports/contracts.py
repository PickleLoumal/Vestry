"""Public contracts for conversational CSV imports."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Protocol

MAX_CSV_IMPORT_BYTES = 25 * 1024 * 1024
MAX_CSV_IMPORT_ROWS = 100_000
MAX_CSV_REVIEW_RESOLUTION_ROWS = 500


def csv_review_resolution_selection_hash(
    *,
    session_id: uuid.UUID,
    version: int,
    row_ids: tuple[uuid.UUID, ...],
    provider: str,
    model: str,
) -> str:
    payload = {
        "session_id": str(session_id),
        "version": version,
        "row_ids": sorted(str(row_id) for row_id in row_ids),
        "provider": provider,
        "model": model,
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class CsvImportStatus(str, Enum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PARSING = "parsing"
    ANALYZING = "analyzing"
    NEEDS_INPUT = "needs_input"
    READY = "ready"
    COMMITTING = "committing"
    COMMITTED = "committed"
    FAILED = "failed"


class CsvReviewResolutionRunStatus(str, Enum):
    QUEUED = "queued"
    WORKING = "working"
    READY = "ready"
    FAILED = "failed"


class CsvReviewResolutionItemStatus(str, Enum):
    RESOLVED = "resolved"
    NEEDS_USER = "needs_user"
    ACCEPTED = "accepted"
    REJECTED = "rejected"
    STALE = "stale"


@dataclass(frozen=True, slots=True)
class CsvImportProgress:
    stage: str
    completed: int
    total: int


@dataclass(frozen=True, slots=True)
class CsvImportSession:
    id: uuid.UUID
    owner_user_id: str
    ledger_id: uuid.UUID
    status: CsvImportStatus
    filename: str
    content_type: str | None
    file_size_bytes: int
    file_sha256: str
    schema_fingerprint: str | None
    encoding: str | None
    delimiter: str | None
    header_row: int | None
    version: int
    progress: CsvImportProgress
    task_id: str | None
    counts: dict[str, int]
    mapping: dict
    account_matches: tuple[dict, ...]
    category_matches: tuple[dict, ...]
    allowed_actions: tuple[str, ...]
    last_error: str | None
    raw_expires_at: datetime
    created_at: datetime
    updated_at: datetime
    entity_setup: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CsvImportRow:
    id: uuid.UUID
    row_number: int
    raw_data: dict[str, Any]
    normalized_data: dict[str, Any]
    confidence: float | None
    decision: str
    issues: tuple[dict[str, Any], ...]
    duplicate: dict[str, Any] | None
    relationship: dict[str, Any] | None
    fingerprint: str | None
    transaction_id: uuid.UUID | None


@dataclass(frozen=True, slots=True)
class CsvImportRowPage:
    items: tuple[CsvImportRow, ...]
    page: int
    page_size: int
    total: int
    pages: int
    transaction_type_counts: dict[str, int]
    recurring_count: int = 0
    resolution_status_counts: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionItem:
    id: uuid.UUID
    run_id: uuid.UUID
    session_id: uuid.UUID
    row_id: uuid.UUID
    checklist_id: str
    field: str
    proposed_value: dict[str, Any]
    source: str
    confidence: float | None
    evidence: str | None
    basis_fingerprint: str
    atomic_group_id: str | None
    status: CsvReviewResolutionItemStatus
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionRun:
    id: uuid.UUID
    session_id: uuid.UUID
    owner_user_id: str
    base_session_version: int
    selected_row_ids: tuple[uuid.UUID, ...]
    status: CsvReviewResolutionRunStatus
    provider: str | None
    model: str | None
    row_statuses: dict[str, str]
    token_usage: dict[str, int]
    task_id: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    items: tuple[CsvReviewResolutionItem, ...] = ()
    trajectory: tuple[dict[str, Any], ...] = ()
    prompt_version: str | None = None
    selection_hash: str | None = None


@dataclass(frozen=True, slots=True)
class CsvImportCommitClaim:
    session: CsvImportSession
    should_dispatch: bool


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionDispatchClaim:
    run: CsvReviewResolutionRun
    should_dispatch: bool


class CsvImportTaskDispatcher(Protocol):
    async def prepare(self) -> None: ...

    async def enqueue_analysis(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
    ) -> str: ...

    async def enqueue_commit(
        self,
        session_id: str,
        version: int,
        owner_user_id: str,
        idempotency_key: str,
    ) -> str: ...

    async def enqueue_review_resolution(
        self,
        run_id: str,
        session_id: str,
        owner_user_id: str,
        task_id: str,
    ) -> str: ...
