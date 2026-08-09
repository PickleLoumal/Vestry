"""SQLAlchemy persistence models for CSV import sessions."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from vestry.ledger.models import Base


class CsvImportSessionModel(Base):
    __tablename__ = "csv_import_sessions"
    __table_args__ = (
        Index("ix_csv_import_sessions_owner_status", "owner_user_id", "status"),
        Index("ix_csv_import_sessions_file_sha256", "file_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    filename: Mapped[str] = mapped_column(String(512), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    schema_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    encoding: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delimiter: Mapped[str | None] = mapped_column(String(8), nullable=True)
    header_row: Mapped[int | None] = mapped_column(Integer, nullable=True)
    mapping: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    source_profile: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    counts: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    account_matches: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    category_matches: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    entity_setup: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default="{}"
    )
    allowed_actions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    progress_stage: Mapped[str] = mapped_column(
        String(64), nullable=False, default="queued"
    )
    progress_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    task_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    commit_idempotency_key: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    raw_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    committed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CsvImportBlobModel(Base):
    __tablename__ = "csv_import_blobs"

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_import_sessions.id", ondelete="CASCADE"),
        primary_key=True,
    )
    payload: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CsvImportRowModel(Base):
    __tablename__ = "csv_import_rows"
    __table_args__ = (
        UniqueConstraint("session_id", "row_number", name="uq_csv_import_row_number"),
        UniqueConstraint(
            "id",
            "session_id",
            name="uq_csv_import_rows_id_session",
        ),
        Index("ix_csv_import_rows_session_decision", "session_id", "decision"),
        Index("ix_csv_import_rows_session_confidence", "session_id", "confidence"),
        Index(
            "ix_csv_import_rows_session_review",
            "session_id",
            "review_complete",
            "row_number",
        ),
        Index(
            "ix_csv_import_rows_attention_incomplete",
            "session_id",
            "row_number",
            postgresql_where=text(
                "review_complete = false AND transaction_id IS NULL "
                "AND decision <> 'exclude'"
            ),
        ),
        Index(
            "ix_csv_import_rows_session_type",
            "session_id",
            "review_transaction_type",
        ),
        Index(
            "ix_csv_import_rows_session_resolution",
            "session_id",
            "ai_resolution_status",
            "row_number",
        ),
        CheckConstraint(
            "ai_resolution_status IS NULL OR ai_resolution_status IN "
            "('queued', 'working', 'ready', 'needs_user', 'failed', "
            "'accepted', 'stale', 'unprocessed')",
            name="ck_csv_import_rows_ai_resolution_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_import_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_data: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    normalized_data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    decision: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", index=True
    )
    issues: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    duplicate: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    relationship: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    review_complete: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    review_transaction_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="expense"
    )
    ai_resolution_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_review_resolution_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    ai_resolution_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CsvReviewResolutionRunModel(Base):
    __tablename__ = "csv_review_resolution_runs"
    __table_args__ = (
        UniqueConstraint(
            "id",
            "session_id",
            "owner_user_id",
            name="uq_csv_review_resolution_runs_identity",
        ),
        Index("ix_csv_review_resolution_runs_session_status", "session_id", "status"),
        Index(
            "uq_csv_review_resolution_runs_active_selection",
            "session_id",
            "owner_user_id",
            "selection_hash",
            unique=True,
            postgresql_where=text("status IN ('queued', 'working', 'ready')"),
        ),
        CheckConstraint(
            "stage IN ('queued', 'routing', 'model', 'persisting', 'ready', "
            "'failed', 'transport_failed')",
            name="ck_csv_review_resolution_runs_stage",
        ),
        CheckConstraint(
            "status IN ('queued', 'working', 'ready', 'failed')",
            name="ck_csv_review_resolution_runs_status",
        ),
        CheckConstraint(
            "char_length(btrim(provider)) > 0 "
            "AND char_length(btrim(model)) > 0 "
            "AND char_length(btrim(provider_mode)) > 0 "
            "AND char_length(btrim(prompt_version)) > 0",
            name="ck_csv_review_resolution_runs_pinned_model",
        ),
        CheckConstraint(
            "jsonb_typeof(resolution_status_counts) = 'object'",
            name="ck_csv_review_resolution_runs_resolution_counts",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_import_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    base_session_version: Mapped[int] = mapped_column(Integer, nullable=False)
    selection_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    stage: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    lease_owner: Mapped[str | None] = mapped_column(String(255), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    token_usage: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    resolution_status_counts: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    trajectory: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    prompt_version: Mapped[str] = mapped_column(String(128), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CsvReviewResolutionRowModel(Base):
    __tablename__ = "csv_review_resolution_rows"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "session_id", "owner_user_id"],
            [
                "csv_review_resolution_runs.id",
                "csv_review_resolution_runs.session_id",
                "csv_review_resolution_runs.owner_user_id",
            ],
            name="fk_csv_review_resolution_rows_run_identity",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["row_id", "session_id"],
            ["csv_import_rows.id", "csv_import_rows.session_id"],
            name="fk_csv_review_resolution_rows_row_identity",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "status IN ('queued', 'working', 'ready', 'needs_user', 'failed', "
            "'accepted', 'stale', 'unprocessed')",
            name="ck_csv_review_resolution_rows_status",
        ),
        UniqueConstraint(
            "run_id",
            "position",
            name="uq_csv_review_resolution_rows_run_position",
        ),
        Index(
            "ix_csv_review_resolution_rows_session_row_created",
            "session_id",
            "row_id",
            "created_at",
        ),
        Index(
            "ix_csv_review_resolution_rows_run_status",
            "run_id",
            "status",
        ),
        Index("ix_csv_review_resolution_rows_row_id", "row_id"),
    )

    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
    )
    row_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CsvReviewResolutionItemModel(Base):
    __tablename__ = "csv_review_resolution_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "session_id", "owner_user_id"],
            [
                "csv_review_resolution_runs.id",
                "csv_review_resolution_runs.session_id",
                "csv_review_resolution_runs.owner_user_id",
            ],
            name="fk_csv_review_resolution_items_run_identity",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["row_id", "session_id"],
            ["csv_import_rows.id", "csv_import_rows.session_id"],
            name="fk_csv_review_resolution_items_row_identity",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["run_id", "row_id"],
            [
                "csv_review_resolution_rows.run_id",
                "csv_review_resolution_rows.row_id",
            ],
            name="fk_csv_review_resolution_items_run_row_identity",
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "(action IS NOT NULL) <> (required_input IS NOT NULL)",
            name="ck_csv_review_resolution_items_outcome",
        ),
        CheckConstraint(
            "source IN ('deterministic', 'resolution_agent')",
            name="ck_csv_review_resolution_items_source",
        ),
        CheckConstraint(
            "status IN ('resolved', 'needs_user', 'accepted', 'rejected', 'stale')",
            name="ck_csv_review_resolution_items_status",
        ),
        CheckConstraint(
            "contract_version = 'csv-review-action-v1'",
            name="ck_csv_review_resolution_items_contract_version",
        ),
        CheckConstraint(
            "capability_id IN ("
            "'mapping_parser', 'source_account_currency', 'type_semantic', "
            "'category', 'transfer_relationship', 'fx_settlement', "
            "'duplicate', 'recurring', 'ledger_precision', "
            "'unsupported_review_capability')",
            name="ck_csv_review_resolution_items_capability",
        ),
        CheckConstraint(
            "jsonb_typeof(scope) = 'object' AND scope ? 'kind' "
            "AND jsonb_typeof(scope->'kind') = 'string' AND "
            "((scope->>'kind' = 'session' AND row_id IS NULL) OR "
            "(scope->>'kind' IN ('row', 'row_group', 'duplicate_match', "
            "'recurring_candidate') AND row_id IS NOT NULL))",
            name="ck_csv_review_resolution_items_scope_row",
        ),
        CheckConstraint(
            "action IS NULL OR (jsonb_typeof(action) = 'object' "
            "AND action ? 'kind' "
            "AND jsonb_typeof(action->'kind') = 'string' "
            "AND action->>'kind' IN ("
            "'classify_row', 'set_disposition', 'set_currency', "
            "'set_settlement', 'decide_duplicate', 'review_recurring', "
            "'update_mapping', 'confirm_entities'))",
            name="ck_csv_review_resolution_items_action_kind",
        ),
        CheckConstraint(
            "required_input IS NULL OR ("
            "jsonb_typeof(required_input) = 'object' "
            "AND required_input ? 'reason_code' "
            "AND jsonb_typeof(required_input->'reason_code') = 'string' "
            "AND required_input ? 'fields' "
            "AND jsonb_typeof(required_input->'fields') = 'array' "
            "AND required_input ? 'prompt' "
            "AND jsonb_typeof(required_input->'prompt') = 'string')",
            name="ck_csv_review_resolution_items_required_input_shape",
        ),
        UniqueConstraint(
            "run_id",
            "idempotency_key",
            name="uq_csv_review_resolution_items_idempotency",
        ),
        Index("ix_csv_review_resolution_items_run_status", "run_id", "status"),
        Index("ix_csv_review_resolution_items_session_row", "session_id", "row_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_review_resolution_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_import_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    row_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_import_rows.id", ondelete="CASCADE"),
        nullable=True,
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    capability_id: Mapped[str] = mapped_column(String(64), nullable=False)
    scope: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # These two columns form an SQL-NULL XOR contract. PostgreSQL JSONB's
    # default binding turns Python ``None`` into the JSON value ``null``, which
    # is still SQL NOT NULL and breaks that invariant. Bind absent outcomes as
    # real SQL NULL at the sole ORM boundary.
    action: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )
    required_input: Mapped[dict | None] = mapped_column(
        JSONB(none_as_null=True),
        nullable=True,
    )
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    evidence: Mapped[str | None] = mapped_column(Text, nullable=True)
    basis_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    basis_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    contract_version: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    atomic_group_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CsvReviewResolutionBatchReceiptModel(Base):
    __tablename__ = "csv_review_resolution_batch_receipts"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "owner_user_id",
            "idempotency_key",
            name="uq_csv_review_batch_receipt_idempotency",
        ),
        CheckConstraint(
            "jsonb_typeof(requested_item_ids) = 'array'",
            name="ck_csv_review_batch_receipt_item_ids",
        ),
        CheckConstraint(
            "jsonb_typeof(units) = 'array'",
            name="ck_csv_review_batch_receipt_units",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_import_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    requested_item_ids: Mapped[list] = mapped_column(JSONB, nullable=False)
    before_version: Mapped[int] = mapped_column(Integer, nullable=False)
    after_version: Mapped[int] = mapped_column(Integer, nullable=False)
    units: Mapped[list] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class CsvImportProfileModel(Base):
    __tablename__ = "csv_import_profiles"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id",
            "ledger_id",
            "schema_fingerprint",
            name="uq_csv_import_profile_owner_schema",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    schema_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    mapping: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    account_aliases: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    category_aliases: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    merchant_aliases: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    source_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CsvImportAuditModel(Base):
    __tablename__ = "csv_import_audit"
    __table_args__ = (
        UniqueConstraint(
            "session_id", "row_number", name="uq_csv_import_audit_row_number"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("csv_import_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    mapping_version: Mapped[int] = mapped_column(Integer, nullable=False)
    target_refs: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
