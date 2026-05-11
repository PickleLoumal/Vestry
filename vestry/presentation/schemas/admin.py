"""
Schemas for admin API endpoints.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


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

    token: str = Field(min_length=1, description="The admin bearer token.")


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
    dream_enabled: bool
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
    last_consolidated_at: datetime | None = None


class CuratedMemoryUsersResponse(BaseModel):
    """Response for ``GET /admin/memory/users``."""

    model_config = ConfigDict(strict=False)

    users: list[CuratedUserSummary]


class SupersedeChainResponse(BaseModel):
    """Response for ``GET /admin/memory/curated/{memory_id}/history``."""

    model_config = ConfigDict(strict=False)

    chain: list[CuratedMemoryItem]


class ProfileSignalAuditItem(BaseModel):
    """Auditable signal row that can feed Dream user_profile synthesis."""

    model_config = ConfigDict(strict=False)

    id: UUID | None = None
    user_id: str
    signal_key: str
    signal_type: str
    source_kind: str
    source_id: str
    observed_at: datetime
    label: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    confidence: float
    consolidated_at: datetime | None = None
    created_at: datetime | None = None


class ProfileClaimCandidateItem(BaseModel):
    """Thresholded evidence bundle Dream may fold into its financial profile."""

    model_config = ConfigDict(strict=False)

    signal_key: str
    signal_type: str
    label: str
    wording: str
    evidence_ids: list[str]
    evidence_count: int
    source_scope: str
    confidence: float
    metadata: dict[str, Any] = Field(default_factory=dict)


class ProfileSignalsAuditResponse(BaseModel):
    """Response for ``GET /admin/memory/profile-signals``."""

    model_config = ConfigDict(strict=False)

    user_id: str
    signals: list[ProfileSignalAuditItem]
    candidates: list[ProfileClaimCandidateItem]


# ---------------------------------------------------------------------------
# Dream financial profile block
# ---------------------------------------------------------------------------


class DreamProfileSectionItem(BaseModel):
    """One section in the independent Dream financial profile block."""

    model_config = ConfigDict(strict=False)

    key: str
    title: str
    content: str = ""
    order: int = 0


class DreamProfilePatchItem(BaseModel):
    """Section-level patch for a Dream financial profile block."""

    model_config = ConfigDict(strict=False)

    key: str
    action: str = Field(description="One of replace|clear|keep.")
    content: str | None = None
    reason: str | None = None


class DreamProfileResponse(BaseModel):
    """Current user's independent Dream financial profile block."""

    model_config = ConfigDict(strict=False)

    id: UUID | None = None
    user_id: str
    title: str
    current_revision_id: UUID | None = None
    exists: bool = False
    sections: list[DreamProfileSectionItem] = Field(default_factory=list)
    rendered_markdown: str
    source: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class DreamProfilePatchRequest(BaseModel):
    """Current-user Dream profile update request."""

    model_config = ConfigDict(strict=False)

    base_revision_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    patches: list[DreamProfilePatchItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Dream run observability
# ---------------------------------------------------------------------------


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
    """Summary row for Dream run history and status endpoints."""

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


class DreamStatusResponse(BaseModel):
    """Current-user Dream scheduler and gate status."""

    model_config = ConfigDict(strict=False)

    user_id: str
    enabled: bool
    mode: str
    mode_options: list[str] = Field(default_factory=list)
    provider: str
    provider_model: str
    model: str | None = None
    min_hours: int
    min_sessions: int
    loop_interval_seconds: int
    last_consolidated_at: datetime | None = None
    next_eligible_at: datetime | None = None
    gate_status: str
    gate_detail: str | None = None
    sessions_since_last: int = 0
    inventory_size: int = 0
    profile_candidate_count: int = 0
    pending_signal_count: int = 0
    pending_candidate_count: int = 0


class DreamPreferencesUpdateRequest(BaseModel):
    """Current-user Dream preference update."""

    model_config = ConfigDict(strict=False)

    mode: str | None = None
    model: str | None = None


class DreamPreferencesUpdateResponse(BaseModel):
    """Current-user Dream preference update response."""

    model_config = ConfigDict(strict=False)

    user_id: str
    mode: str
    mode_options: list[str] = Field(default_factory=list)
    provider: str
    provider_model: str
    model: str


class DreamRunCreateResponse(BaseModel):
    """Response for creating or attaching to a Dream run."""

    model_config = ConfigDict(strict=False)

    run: DreamRunSummary


class DreamRunListResponse(BaseModel):
    """Response envelope for listing Dream runs."""

    model_config = ConfigDict(strict=False)

    user_id: str
    count: int
    runs: list[DreamRunSummary]


class DreamRunStatusResponse(BaseModel):
    """Response envelope for a single Dream run status."""

    model_config = ConfigDict(strict=False)

    run: DreamRunSummary


class DreamRunEvidenceTransactionItem(BaseModel):
    """Transaction evidence used by one Dream run."""

    model_config = ConfigDict(strict=False)

    id: str
    description: str
    amount: str | None = None
    currency: str | None = None
    type: str | None = None
    date: datetime | str | None = None
    account: str | None = None
    category: str | None = None
    tags: list[str] = Field(default_factory=list)
    source_signal_ids: list[UUID] = Field(default_factory=list)


class DreamRunEvidenceSessionItem(BaseModel):
    """Session evidence used by one Dream run."""

    model_config = ConfigDict(strict=False)

    session_id: str
    interaction_id: str | None = None
    title: str | None = None
    query: str | None = None
    response_summary: str | None = None
    created_at: datetime | str | None = None
    source_signal_ids: list[UUID] = Field(default_factory=list)


class DreamRunEvidenceResponse(BaseModel):
    """Run detail with replay events and evidence rows."""

    model_config = ConfigDict(strict=False)

    run: DreamRunSummary
    events: list[DreamRunEventItem] = Field(default_factory=list)
    signals: list[ProfileSignalAuditItem] = Field(default_factory=list)
    transactions: list[DreamRunEvidenceTransactionItem] = Field(default_factory=list)
    sessions: list[DreamRunEvidenceSessionItem] = Field(default_factory=list)


class DreamRunCancelResponse(BaseModel):
    """Response envelope after requesting Dream run cancellation."""

    model_config = ConfigDict(strict=False)

    run: DreamRunSummary
