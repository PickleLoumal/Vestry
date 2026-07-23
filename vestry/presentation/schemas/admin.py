"""
Schemas for admin API endpoints.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ReconcileOpeningTarget(BaseModel):
    """One explicit account target for opening-balance reconciliation."""

    model_config = ConfigDict(strict=False)

    account_id: UUID
    amount: Decimal
    currency: str = Field(min_length=3, max_length=3)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("currency must be a three-letter ISO code")
        return normalized


class ReconcileOpeningRequest(BaseModel):
    """Tenant-scoped request for changing account opening balances."""

    model_config = ConfigDict(strict=False)

    owner_user_id: str = Field(min_length=1, max_length=64)
    ledger_id: UUID
    targets: list[ReconcileOpeningTarget] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def reject_duplicate_accounts(self) -> ReconcileOpeningRequest:
        account_ids = [target.account_id for target in self.targets]
        if len(account_ids) != len(set(account_ids)):
            raise ValueError("targets must contain each account exactly once")
        return self


class ReconcileOpeningResponse(BaseModel):
    """Response for opening-balance reconciliation."""

    model_config = ConfigDict(strict=False)

    updated: list[dict]
    errors: list[str]


class ImportCookieResponse(BaseModel):
    """Response for Cookie CSV import."""

    model_config = ConfigDict(strict=False)

    path: str | None = None
    rows_total: int | None = None
    transactions_created: int | None = None
    skipped: int | None = None
    ledgers: int | None = None
    accounts: int | None = None
    errors: list[str] = Field(default_factory=list)
    error: str | None = None


class ResetLedgerResponse(BaseModel):
    """Response for destructive reset command."""

    model_config = ConfigDict(strict=False)

    dry_run: bool
    owner_user_id: str | None = None
    ledger_id: UUID | None = None
    rows_total: int
    month_counts: dict[str, int]
    normal_transactions: int
    transfer_transactions: int
    total_insert_rows: int
    categories_count: int
    source_ledger_tags: list[str]
    opening_balances: dict
    deleted_counts: dict[str, int] | None = None
    ledger_created: str | None = None
    accounts_created: int | None = None
    categories_created: int | None = None
    transactions_inserted: int | None = None
    transactions_skipped: int | None = None


class DiagMonthResponse(BaseModel):
    """Response for diagnostic month summary."""

    model_config = ConfigDict(strict=False)

    year: int
    month: int
    window: dict
    per_type: list[dict]
    net: float
    per_ledger: list[dict]
    per_currency: list[dict]
    quant_ssot: dict


# ---------------------------------------------------------------------------
# Admin auth (PR A)
# ---------------------------------------------------------------------------


class LoginRequest(BaseModel):
    """Body for ``POST /admin/auth/login``."""

    model_config = ConfigDict(strict=False)

    token: str = Field(
        min_length=1,
        max_length=4096,
        description="The admin bearer token.",
    )


class AuthMeResponse(BaseModel):
    """Response for ``GET /admin/auth/me``.

    Carries enough flag state for the SPA to gate its UI without
    needing a separate ``/admin/flags`` endpoint.
    """

    model_config = ConfigDict(strict=False)

    authenticated: bool
    via: str | None = None
    expires_in_seconds: int | None = None
    curated_enabled: bool
    default_user_id: str = Field(
        default="default",
        description=(
            "Canonical user_id this single-tenant deployment owns. "
            "MemoryManagerPage pre-selects this in the user combobox so "
            "operators don't have to guess the magic string."
        ),
    )


# ---------------------------------------------------------------------------
# Curated memory (PR B)
# ---------------------------------------------------------------------------


class CuratedMemoryItem(BaseModel):
    """A single curated-memory row exposed via the admin API.

    Matches the dict shape historically returned by
    ``admin_list_curated_memory`` so the existing operator tooling and
    the new orval-generated frontend can share one type.
    """

    model_config = ConfigDict(strict=False)

    id: UUID
    user_id: str
    memory_type: str
    title: str
    body: str
    source: str
    source_session_id: str | None = None
    confidence: float
    superseded_by: UUID | None = None
    last_referenced_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CuratedMemoryListResponse(BaseModel):
    """Envelope returned by ``GET /admin/memory/curated``."""

    model_config = ConfigDict(strict=False)

    user_id: str
    memory_type: str | None = None
    count: int
    memories: list[CuratedMemoryItem]


class CreateCuratedRequest(BaseModel):
    """Body for ``POST /admin/memory/curated``."""

    model_config = ConfigDict(strict=False)

    memory_type: str = Field(description="One of MEMORY_TYPES.")
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    source_session_id: str | None = None
    force: bool = Field(
        default=False,
        description=(
            "Override safety guards. Required to create a "
            "`financial_state` row from the UI — financial numbers "
            "should normally come from tools, not from operators."
        ),
    )


class CreateCuratedResponse(BaseModel):
    """Response for ``POST /admin/memory/curated``."""

    model_config = ConfigDict(strict=False)

    memory: CuratedMemoryItem


class EditCuratedRequest(BaseModel):
    """Body for ``PATCH /admin/memory/curated/{memory_id}``.

    Edits never UPDATE in place — they call ``curated.supersede`` which
    inserts a new row and points the old row's ``superseded_by`` at it,
    preserving the audit chain.
    """

    model_config = ConfigDict(strict=False)

    new_title: str = Field(min_length=1, max_length=200)
    new_body: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


class EditCuratedResponse(BaseModel):
    """Response for ``PATCH /admin/memory/curated/{memory_id}``."""

    model_config = ConfigDict(strict=False)

    old_id: UUID
    new: CuratedMemoryItem


class CuratedUserSummary(BaseModel):
    """Per-user roll-up surfaced in the user combobox."""

    model_config = ConfigDict(strict=False)

    user_id: str
    count: int


class CuratedMemoryUsersResponse(BaseModel):
    """Response for ``GET /admin/memory/users``."""

    model_config = ConfigDict(strict=False)

    users: list[CuratedUserSummary]


class SupersedeChainResponse(BaseModel):
    """Response for ``GET /admin/memory/curated/{memory_id}/history``."""

    model_config = ConfigDict(strict=False)

    chain: list[CuratedMemoryItem]


# ---------------------------------------------------------------------------
# Dream financial profile block
# ---------------------------------------------------------------------------


class DreamProfileResponse(BaseModel):
    """Current user's independent Dream financial profile block."""

    model_config = ConfigDict(strict=False)

    id: UUID | None = None
    user_id: str
    title: str
    current_revision_id: UUID | None = None
    current_revision_no: int | None = Field(default=None, ge=1)
    exists: bool = False
    content_markdown: str
    source: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class DreamProfileWriteRequest(BaseModel):
    """Replace the current-user Dream profile Markdown document."""

    model_config = ConfigDict(strict=False)

    base_revision_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    content_markdown: str = Field(max_length=100_000)


class DreamProfileStatusResponse(BaseModel):
    """Current Dream revision and the authenticated user's durable view cursor."""

    model_config = ConfigDict(strict=False)

    exists: bool = False
    current_revision_id: UUID | None = None
    current_revision_no: int | None = Field(default=None, ge=1)
    last_seen_revision_id: UUID | None = None
    last_seen_revision_no: int | None = Field(default=None, ge=1)
    has_unseen_changes: bool = False
    updated_at: datetime | None = None


class DreamProfileReadStateUpdate(BaseModel):
    """Advance the Dream view cursor through one rendered revision."""

    # FastAPI decodes JSON into a Python dict before Pydantic validation. UUIDs
    # therefore arrive as strings on every browser request and must be coerced
    # at this wire boundary; unknown fields remain forbidden.
    model_config = ConfigDict(strict=False, extra="forbid")

    through_revision_id: UUID


class DreamProfileSnapshotResponse(BaseModel):
    """Renderer-neutral Dream document snapshot."""

    model_config = ConfigDict(strict=False)

    revision_id: UUID | None = None
    revision_no: int = Field(ge=0)
    title: str
    content_markdown: str
    source: str | None = None
    created_at: datetime | None = None
    evaluation_id: UUID | None = None
    evaluation_decision: str | None = None
    automation_id: str | None = None
    automation_run_id: str | None = None
    automation_attempt_id: str | None = None


class DreamProfileEvaluationResponse(BaseModel):
    """Auditable decision and provenance behind one Dream evaluation."""

    model_config = ConfigDict(strict=False)

    evaluation_id: UUID
    base_revision_id: UUID | None = None
    base_revision_no: int = Field(ge=0)
    decision: Literal["update", "no_change", "blocked"]
    status: Literal["planned", "recorded", "committed"]
    evaluated_claims: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    stale_claims: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    automation_id: str | None = None
    automation_run_id: str | None = None
    automation_attempt_id: str | None = None
    committed_revision_id: UUID | None = None
    created_at: datetime
    committed_at: datetime | None = None


class DreamProfileComparisonResponse(BaseModel):
    """Two Dream snapshots suitable for any future diff renderer."""

    model_config = ConfigDict(strict=False)

    base: DreamProfileSnapshotResponse
    head: DreamProfileSnapshotResponse
