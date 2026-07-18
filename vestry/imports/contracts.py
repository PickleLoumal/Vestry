"""Public contracts for conversational CSV imports."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Protocol

MAX_CSV_IMPORT_BYTES = 25 * 1024 * 1024
MAX_CSV_IMPORT_ROWS = 100_000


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


@dataclass(frozen=True, slots=True)
class CsvImportCommitClaim:
    session: CsvImportSession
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
