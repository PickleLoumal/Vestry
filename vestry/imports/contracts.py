"""Public contracts for conversational CSV imports."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, NotRequired, Protocol, TypedDict

from vestry.imports.review_actions import (
    CSV_REVIEW_ACTION_CONTRACT_VERSION,
    CsvReviewAction,
    ReviewBasis,
    ReviewRequiredInput,
    ReviewScope,
    parse_csv_review_action,
)
from vestry.imports.review_signal_contracts import (
    CSV_REVIEW_CAPABILITY_VALUES,
    CsvRecurringReviewSignalCode,
    CsvReviewCapabilityValue,
    CsvReviewIssueCode,
)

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
    provider_mode: str,
    prompt_version: str,
) -> str:
    payload = {
        "session_id": str(session_id),
        "version": version,
        "row_ids": sorted(str(row_id) for row_id in row_ids),
        "provider": provider,
        "model": model,
        "provider_mode": provider_mode,
        "prompt_version": prompt_version,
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


class CsvReviewResolutionBatchUnitStatus(str, Enum):
    ACCEPTED = "accepted"
    ALREADY_ACCEPTED = "already_accepted"
    STALE = "stale"
    NOT_ACTIONABLE = "not_actionable"
    REQUIRES_INDIVIDUAL_ACTION = "requires_individual_action"


@dataclass(frozen=True, slots=True)
class CsvImportProgress:
    stage: str
    completed: int
    total: int


class CsvImportRowIssue(TypedDict):
    """Structured issue carried by a staged row and routed by code."""

    code: CsvReviewIssueCode | CsvRecurringReviewSignalCode
    message: str
    field: NotRequired[str]
    owner: NotRequired[str]
    reason_code: NotRequired[str]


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
    issues: tuple[CsvImportRowIssue, ...]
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
    row_id: uuid.UUID | None
    capability_id: CsvReviewCapabilityValue
    scope: ReviewScope
    action: CsvReviewAction | None
    required_input: ReviewRequiredInput | None
    source: str
    confidence: float | None
    evidence: str | None
    basis: ReviewBasis
    contract_version: str
    idempotency_key: str
    atomic_group_id: str | None
    status: CsvReviewResolutionItemStatus
    created_at: datetime
    updated_at: datetime

    def __post_init__(self) -> None:
        if self.capability_id not in CSV_REVIEW_CAPABILITY_VALUES:
            raise ValueError(
                f"Unsupported CSV review capability: {self.capability_id!r}"
            )
        if self.contract_version != CSV_REVIEW_ACTION_CONTRACT_VERSION:
            raise ValueError(
                "Unsupported CSV review action contract version: "
                f"{self.contract_version!r}"
            )
        if (self.action is None) == (self.required_input is None):
            raise ValueError(
                "CSV review outcomes require exactly one action or required input"
            )
        if self.action is not None:
            parsed_action = parse_csv_review_action(self.action)
            if parsed_action is not self.action:
                raise TypeError(
                    "CSV review actions must be constructed as typed action models"
                )
        if self.required_input is not None and not isinstance(
            self.required_input,
            ReviewRequiredInput,
        ):
            raise TypeError("CSV review required input must use its typed model")
        if not isinstance(self.scope, ReviewScope):
            raise TypeError("CSV review scope must use its typed model")
        if not isinstance(self.basis, ReviewBasis):
            raise TypeError("CSV review basis must use its typed model")
        if (self.scope.kind == "session") != (self.row_id is None):
            raise ValueError(
                "Session review outcomes must not identify a row; all other "
                "review outcomes must identify one"
            )
        if self.source not in {"deterministic", "resolution_agent"}:
            raise ValueError("Unsupported CSV review resolution source")


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionRun:
    id: uuid.UUID
    session_id: uuid.UUID
    owner_user_id: str
    base_session_version: int
    selection_hash: str
    selected_row_ids: tuple[uuid.UUID, ...]
    status: CsvReviewResolutionRunStatus
    provider: str
    model: str
    provider_mode: str
    prompt_version: str
    stage: str
    row_statuses: dict[str, str]
    resolution_status_counts: dict[str, int]
    token_usage: dict[str, int]
    task_id: str | None
    error: str | None
    created_at: datetime
    updated_at: datetime
    items: tuple[CsvReviewResolutionItem, ...] = ()
    trajectory: tuple[dict[str, Any], ...] = ()
    lease_owner: str | None = None
    lease_expires_at: datetime | None = None
    heartbeat_at: datetime | None = None

    def __post_init__(self) -> None:
        pinned_model = {
            "provider": self.provider,
            "model": self.model,
            "provider_mode": self.provider_mode,
            "prompt_version": self.prompt_version,
        }
        blank_fields = [
            name
            for name, value in pinned_model.items()
            if not isinstance(value, str) or not value.strip()
        ]
        if blank_fields:
            raise ValueError(
                "CSV review resolution runs require pinned model fields: "
                + ", ".join(blank_fields)
            )
        if self.stage not in {
            "queued",
            "routing",
            "model",
            "persisting",
            "ready",
            "failed",
            "transport_failed",
        }:
            raise ValueError(f"Unsupported CSV review resolution stage: {self.stage!r}")


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionUpdate:
    """Durable incremental result published after its transaction commits."""

    run_id: uuid.UUID
    session_id: uuid.UUID
    affected_row_ids: tuple[uuid.UUID, ...]
    items: tuple[CsvReviewResolutionItem, ...]
    row_statuses: dict[str, str]
    resolution_status_counts: dict[str, int]
    provider: str
    model: str
    persisted_at: datetime


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionBatchUnit:
    """One independently accepted item or atomic item group."""

    key: str
    item_ids: tuple[uuid.UUID, ...]
    status: CsvReviewResolutionBatchUnitStatus
    result: CsvReviewResolutionUpdate | None
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class CsvReviewResolutionBatchReceipt:
    """Idempotent, truthful receipt for a page-level apply operation."""

    id: uuid.UUID
    session_id: uuid.UUID
    idempotency_key: str
    requested_item_ids: tuple[uuid.UUID, ...]
    before_version: int
    after_version: int
    units: tuple[CsvReviewResolutionBatchUnit, ...]
    created_at: datetime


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
