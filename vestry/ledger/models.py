"""
SQLAlchemy models for self-hosted single-entry ledger.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import ClassVar

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    backref,
    mapped_column,
    relationship,
)


class Base(DeclarativeBase):
    """Base class for all ledger models."""


class ProviderCredentialModel(Base):
    """Encrypted BYOK credential owned by exactly one authenticated user."""

    __tablename__ = "provider_credentials"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id",
            "provider",
            name="uq_provider_credentials_owner_provider",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    encrypted_secret: Mapped[str] = mapped_column(Text, nullable=False)
    key_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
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


class AutomationEventOutboxModel(Base):
    """Durable ledger-side handoff to the Automation event relay."""

    __tablename__ = "automation_event_outbox"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    source_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LedgerMutationFrontierModel(Base):
    """Commit-ordered revision frontier for one owner Ledger."""

    __tablename__ = "ledger_mutation_frontiers"
    __table_args__ = (
        CheckConstraint(
            "revision >= 0",
            name="ck_ledger_mutation_frontiers_revision_nonnegative",
        ),
    )

    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
    )
    revision: Mapped[int] = mapped_column(
        BigInteger,
        nullable=False,
        default=0,
        server_default="0",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class MissionLedgerEventOutboxModel(Base):
    """Durable Ledger-to-Mission invalidation handoff."""

    __tablename__ = "mission_ledger_event_outbox"
    __table_args__ = (
        CheckConstraint(
            "frontier_revision > 0",
            name="ck_mission_ledger_event_outbox_revision_positive",
        ),
        CheckConstraint(
            "attempt_count >= 0",
            name="ck_mission_ledger_event_outbox_attempts_nonnegative",
        ),
        CheckConstraint(
            "jsonb_typeof(payload) = 'object'",
            name="ck_mission_ledger_event_outbox_payload_object",
        ),
        UniqueConstraint(
            "ledger_id",
            "frontier_revision",
            name="uq_mission_ledger_event_outbox_revision",
        ),
        UniqueConstraint(
            "ledger_id",
            "origin_xid",
            name="uq_mission_ledger_event_outbox_origin_xid",
        ),
        Index(
            "ix_mission_ledger_event_outbox_pending",
            "lease_expires_at",
            "frontier_revision",
            postgresql_where=text("delivered_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    frontier_revision: Mapped[int] = mapped_column(BigInteger, nullable=False)
    origin_xid: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LedgerModel(Base):
    __tablename__ = "ledgers"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id",
            name="uq_ledgers_owner_user_id_singleton",
            postgresql_nulls_not_distinct=True,
        ),
        CheckConstraint(
            "reporting_currency ~ '^[A-Z]{3}$'",
            name="ck_ledgers_reporting_currency_iso",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    reporting_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    owner_user_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    accounts: Mapped[list[AccountModel]] = relationship(
        back_populates="ledger",
        cascade="save-update, merge",
        passive_deletes="all",
    )
    categories: Mapped[list[CategoryModel]] = relationship(
        back_populates="ledger",
        cascade="save-update, merge",
        passive_deletes="all",
    )
    journal_entries: Mapped[list[JournalEntryModel]] = relationship(
        back_populates="ledger",
        cascade="save-update, merge",
        passive_deletes="all",
    )
    fx_rates: Mapped[list[FxRateModel]] = relationship(
        back_populates="ledger",
        cascade="save-update, merge",
        passive_deletes="all",
    )
    transactions: Mapped[list[TransactionAggregateModel]] = relationship(
        back_populates="ledger",
        cascade="save-update, merge",
        passive_deletes="all",
    )


class AccountModel(Base):
    __tablename__ = "accounts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False, default="asset")
    liquidity_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    debt_class: Mapped[str | None] = mapped_column(String(32), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    opening_balance: Mapped[Decimal] = mapped_column(
        Numeric(24, 4), nullable=False, default=Decimal("0")
    )
    opening_balance_as_of: Mapped[date | None] = mapped_column(Date, nullable=True)
    opening_balance_recorded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )
    include_in_net_worth: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    card_network: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="generic",
        server_default="generic",
    )
    card_last4: Mapped[str | None] = mapped_column(String(4), nullable=True)
    is_system: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    system_purpose: Mapped[str | None] = mapped_column(String(64), nullable=True)
    linked_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    __table_args__ = (
        UniqueConstraint("ledger_id", "id", name="uq_accounts_ledger_id_id"),
        CheckConstraint(
            "type IN ('asset', 'liability', 'credit_card')",
            name="ck_accounts_type_valid",
        ),
        CheckConstraint(
            "(type = 'asset' AND liquidity_class IN "
            "('cash', 'marketable', 'restricted', 'illiquid', 'unclassified') "
            "AND debt_class IS NULL) OR "
            "(type = 'liability' AND liquidity_class IS NULL AND debt_class IN "
            "('mortgage', 'other', 'unclassified')) OR "
            "(type = 'credit_card' AND liquidity_class IS NULL AND debt_class IS NULL)",
            name="ck_accounts_financial_classification",
        ),
        CheckConstraint(
            "opening_balance = 0 OR opening_balance_as_of IS NOT NULL",
            name="ck_accounts_opening_balance_has_date",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_accounts_currency_iso",
        ),
        Index(
            "ux_accounts_ledger_normalized_name",
            "ledger_id",
            text("lower(btrim(name))"),
            unique=True,
            postgresql_where=text("is_system = false"),
        ),
    )

    ledger: Mapped[LedgerModel] = relationship(back_populates="accounts")
    credit_card_profile: Mapped[CreditCardProfileModel | None] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        foreign_keys="CreditCardProfileModel.account_id",
        uselist=False,
    )
    credit_card_statements: Mapped[list[CreditCardStatementModel]] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        foreign_keys="CreditCardStatementModel.account_id",
    )


class CreditCardProfileModel(Base):
    __tablename__ = "credit_card_profiles"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    issuer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    credit_limit: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    statement_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payment_due_day: Mapped[int | None] = mapped_column(Integer, nullable=True)
    repayment_behavior: Mapped[str | None] = mapped_column(String(16), nullable=True)
    apr: Mapped[Decimal | None] = mapped_column(Numeric(7, 4), nullable=True)
    planned_monthly_payment: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 4), nullable=True
    )
    default_funding_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    account: Mapped[AccountModel] = relationship(
        back_populates="credit_card_profile",
        foreign_keys=[account_id],
    )
    default_funding_account: Mapped[AccountModel | None] = relationship(
        foreign_keys=[default_funding_account_id]
    )


class CreditCardStatementModel(Base):
    __tablename__ = "credit_card_statements"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "closing_date",
            name="ux_credit_card_statements_account_closing_date",
        ),
        CheckConstraint(
            "statement_balance >= 0 AND minimum_payment_due >= 0 "
            "AND minimum_payment_due <= statement_balance",
            name="ck_credit_card_statements_amounts_valid",
        ),
        CheckConstraint(
            "paid_amount >= 0 AND cash_paid_amount >= 0 "
            "AND statement_credit_amount >= 0",
            name="ck_credit_card_statements_payment_amounts_non_negative",
        ),
        CheckConstraint(
            "due_date > closing_date",
            name="ck_credit_card_statements_due_after_close",
        ),
        CheckConstraint(
            "status IN "
            "('open', 'closed', 'unpaid', 'partially_paid', 'paid', 'overdue')",
            name="ck_credit_card_statements_status_valid",
        ),
        CheckConstraint(
            "reminder_disposition IN ('active', 'user_suppressed')",
            name="ck_credit_card_statements_reminder_disposition_valid",
        ),
    )

    def __init__(self, **kwargs):
        kwargs.setdefault("new_charges", Decimal("0"))
        kwargs.setdefault("payments_credits", Decimal("0"))
        kwargs.setdefault("paid_amount", Decimal("0"))
        kwargs.setdefault("cash_paid_amount", kwargs.get("paid_amount", Decimal("0")))
        kwargs.setdefault("statement_credit_amount", Decimal("0"))
        kwargs.setdefault("balance_correction_amount", Decimal("0"))
        kwargs.setdefault("status", "closed")
        kwargs.setdefault("source", "derived")
        kwargs.setdefault("is_confirmed", False)
        kwargs.setdefault("carry_forward_disabled", False)
        kwargs.setdefault("reminder_disposition", "active")
        super().__init__(**kwargs)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cycle_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    closing_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    previous_balance: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    confirmed_balance: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    confirmed_minimum_payment_due: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 4)
    )
    new_charges: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    payments_credits: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    statement_balance: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    minimum_payment_due: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    paid_amount: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    cash_paid_amount: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    statement_credit_amount: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    balance_correction_amount: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
        server_default="0",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="closed",
        server_default="closed",
    )
    source: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="derived",
        server_default="derived",
    )
    is_confirmed: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    carry_forward_disabled: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="false",
    )
    carry_forward_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    carry_forward_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    manual_close_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    manual_close_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    manual_close_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    reminder_disposition: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default="active",
    )
    reminder_suppression_reason: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    reminder_disposition_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    reminder_suppressed_by_actor: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    account: Mapped[AccountModel] = relationship(
        back_populates="credit_card_statements",
        foreign_keys=[account_id],
    )
    ledger: Mapped[LedgerModel] = relationship(foreign_keys=[ledger_id])
    payments: Mapped[list[CreditCardStatementPaymentModel]] = relationship(
        back_populates="statement",
        cascade="all, delete-orphan",
    )


class CreditCardStatementPaymentModel(Base):
    __tablename__ = "credit_card_statement_payments"
    __table_args__ = (
        CheckConstraint(
            "amount > 0",
            name="ck_credit_card_statement_payments_amount_positive",
        ),
        UniqueConstraint(
            "transaction_id",
            name="uq_credit_card_statement_payments_transaction_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    statement_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("credit_card_statements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    request_payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    statement: Mapped[CreditCardStatementModel] = relationship(
        back_populates="payments"
    )
    transaction: Mapped[TransactionAggregateModel] = relationship(
        foreign_keys=[transaction_id]
    )


class CategoryModel(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("ledger_id", "id", name="uq_categories_ledger_id_id"),
        UniqueConstraint(
            "ledger_id",
            "id",
            "type",
            name="uq_categories_ledger_id_id_type",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "parent_id", "type"],
            ["categories.ledger_id", "categories.id", "categories.type"],
            name="fk_categories_ledger_parent_type",
            ondelete="RESTRICT",
        ),
        CheckConstraint("btrim(name) <> ''", name="ck_categories_name_not_blank"),
        Index(
            "ux_categories_root_name_per_type",
            "ledger_id",
            "type",
            text("lower(btrim(name))"),
            unique=True,
            postgresql_where=text("parent_id IS NULL AND archived_at IS NULL"),
        ),
        Index(
            "ux_categories_child_name_per_parent",
            "ledger_id",
            "type",
            "parent_id",
            text("lower(btrim(name))"),
            unique=True,
            postgresql_where=text("parent_id IS NOT NULL AND archived_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    type: Mapped[str] = mapped_column(String(32), nullable=False, default="expense")
    is_budgetable: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    icon_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    color: Mapped[str | None] = mapped_column(String(7), nullable=True)
    sort_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    ledger: Mapped[LedgerModel] = relationship(back_populates="categories")
    parent: Mapped[CategoryModel | None] = relationship(
        remote_side=[id],
        backref=backref("children", viewonly=True),
        viewonly=True,
    )


class CategoryDeletionReceiptModel(Base):
    """Server-owned snapshot for undoing one category removal atomically."""

    __tablename__ = "category_deletion_receipts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    restored_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class JournalEntryModel(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('posted', 'superseded', 'voided')",
            name="ck_journal_entries_status_valid",
        ),
        CheckConstraint(
            "entry_kind IN ("
            "'expense', 'income', 'transfer', 'foreign_purchase', "
            "'fx_exchange', 'subscription_charge', 'installment_charge', "
            "'adjustment', 'reconciliation'"
            ")",
            name="ck_journal_entries_entry_kind_valid",
        ),
        CheckConstraint(
            "jsonb_typeof(tags) = 'array'",
            name="ck_journal_entries_tags_array",
        ),
        CheckConstraint(
            "((status = 'posted' AND status_changed_at IS NULL "
            "AND status_change_reason IS NULL) OR "
            "(status IN ('superseded', 'voided') "
            "AND status_changed_at IS NOT NULL "
            "AND COALESCE(btrim(status_change_reason), '') <> ''))",
            name="ck_journal_entries_lifecycle_audit",
        ),
        Index(
            "ux_journal_entries_single_successor",
            "supersedes_journal_entry_id",
            unique=True,
            postgresql_where=text("supersedes_journal_entry_id IS NOT NULL"),
        ),
        Index(
            "ux_journal_entries_current_transaction",
            "transaction_id",
            unique=True,
            postgresql_where=text("status = 'posted'"),
        ),
        UniqueConstraint(
            "ledger_id",
            "id",
            name="uq_journal_entries_ledger_id_id",
        ),
        UniqueConstraint(
            "ledger_id",
            "transaction_id",
            "id",
            name="uq_journal_entries_ledger_transaction_id",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_journal_entries_ledger_transaction",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "primary_category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_journal_entries_ledger_category",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id", "supersedes_journal_entry_id"],
            [
                "journal_entries.ledger_id",
                "journal_entries.transaction_id",
                "journal_entries.id",
            ],
            name="fk_journal_entries_same_transaction_predecessor",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    entry_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    occurred_at: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    primary_category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    external_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True
    )
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    exclude_from_budget: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    exclude_from_ei: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="posted")
    supersedes_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    status_changed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status_change_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    ledger: Mapped[LedgerModel] = relationship(back_populates="journal_entries")
    primary_category: Mapped[CategoryModel | None] = relationship(
        foreign_keys=[primary_category_id]
    )
    postings: Mapped[list[PostingModel]] = relationship(
        back_populates="journal_entry",
        viewonly=True,
    )
    fx_execution_context: Mapped[FxExecutionContextModel | None] = relationship(
        back_populates="journal_entry",
        viewonly=True,
        uselist=False,
    )
    transaction: Mapped[TransactionAggregateModel] = relationship(
        back_populates="journal_entries",
        viewonly=True,
    )
    supersedes: Mapped[JournalEntryModel | None] = relationship(
        remote_side=[id],
        foreign_keys=[supersedes_journal_entry_id],
        back_populates="successor",
    )
    successor: Mapped[JournalEntryModel | None] = relationship(
        foreign_keys=[supersedes_journal_entry_id],
        back_populates="supersedes",
        uselist=False,
    )


class PostingModel(Base):
    __tablename__ = "postings"
    __table_args__ = (
        CheckConstraint(
            "amount_signed <> 0",
            name="ck_postings_amount_non_zero",
        ),
        CheckConstraint(
            "posting_role IN "
            "('settlement', 'primary', 'fx_fee', 'source', 'destination', "
            "'transfer_fee')",
            name="ck_postings_role_valid",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_postings_currency_iso",
        ),
        UniqueConstraint(
            "journal_entry_id",
            "posting_role",
            name="uq_postings_journal_role",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "journal_entry_id"],
            ["journal_entries.ledger_id", "journal_entries.id"],
            name="fk_postings_ledger_journal",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "account_id"],
            ["accounts.ledger_id", "accounts.id"],
            name="fk_postings_ledger_account",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "category_id"],
            ["categories.ledger_id", "categories.id"],
            name="fk_postings_ledger_category",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    posting_role: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_signed: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    category_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    journal_entry: Mapped[JournalEntryModel] = relationship(
        back_populates="postings",
        viewonly=True,
    )
    account: Mapped[AccountModel] = relationship(foreign_keys=[account_id])
    category: Mapped[CategoryModel | None] = relationship(foreign_keys=[category_id])


class FxExecutionContextModel(Base):
    __tablename__ = "fx_execution_contexts"
    __table_args__ = (
        CheckConstraint(
            "original_currency ~ '^[A-Z]{3}$' "
            "AND settled_currency ~ '^[A-Z]{3}$' "
            "AND (fee_currency IS NULL OR fee_currency ~ '^[A-Z]{3}$') "
            "AND (gain_loss_currency IS NULL "
            "OR gain_loss_currency ~ '^[A-Z]{3}$')",
            name="ck_fx_execution_currency_iso",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "journal_entry_id"],
            ["journal_entries.ledger_id", "journal_entries.id"],
            name="fk_fx_execution_ledger_journal",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, unique=True, index=True
    )
    original_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    original_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    settled_amount: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    settled_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    executed_rate: Mapped[Decimal] = mapped_column(Numeric(18, 10), nullable=False)
    rate_direction: Mapped[str] = mapped_column(
        String(32), nullable=False, default="settled_per_original"
    )
    fee_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 6), nullable=True)
    fee_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reference_rate: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 10), nullable=True
    )
    reference_rate_source: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gain_loss_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(18, 6), nullable=True
    )
    gain_loss_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    journal_entry: Mapped[JournalEntryModel] = relationship(
        back_populates="fx_execution_context",
        viewonly=True,
    )


class FxRateModel(Base):
    __tablename__ = "fx_rates"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    base_currency: Mapped[str] = mapped_column(String(3), nullable=False, index=True)
    quote_currency: Mapped[str] = mapped_column(String(3), nullable=False, index=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 10), nullable=False)
    as_of: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    source: Mapped[str] = mapped_column(String(64), nullable=False, default="seed")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    ledger: Mapped[LedgerModel] = relationship(back_populates="fx_rates")


class TransactionAggregateModel(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint(
            "idempotency_key IS NULL OR btrim(idempotency_key) <> ''",
            name="ck_transactions_idempotency_key_not_blank",
        ),
        UniqueConstraint(
            "ledger_id",
            "idempotency_key",
            name="uq_transactions_ledger_idempotency_key",
        ),
        UniqueConstraint(
            "ledger_id",
            "id",
            name="uq_transactions_ledger_id_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    ledger: Mapped[LedgerModel] = relationship(back_populates="transactions")
    journal_entries: Mapped[list[JournalEntryModel]] = relationship(
        back_populates="transaction",
        viewonly=True,
    )
    source_identities: Mapped[list[TransactionSourceIdentityModel]] = relationship(
        back_populates="transaction",
        viewonly=True,
    )


class TransactionSourceIdentityModel(Base):
    __tablename__ = "transaction_source_identities"
    __table_args__ = (
        CheckConstraint(
            "btrim(provider) <> ''",
            name="ck_transaction_source_provider",
        ),
        CheckConstraint(
            "provider = lower(btrim(provider))",
            name="ck_transaction_source_provider_canonical",
        ),
        CheckConstraint(
            "provider <> 'transaction'",
            name="ck_transaction_source_provider_not_manual",
        ),
        CheckConstraint(
            "btrim(external_id) <> ''",
            name="ck_transaction_source_external_id",
        ),
        CheckConstraint(
            "external_id = btrim(external_id)",
            name="ck_transaction_source_external_id_canonical",
        ),
        CheckConstraint(
            "entity_id IS NULL OR "
            "(btrim(entity_id) <> '' AND entity_id = btrim(entity_id))",
            name="ck_transaction_source_entity_id_canonical",
        ),
        Index(
            "ux_transaction_source_scope",
            "ledger_id",
            "provider",
            "source_account_id",
            "external_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        Index(
            "ux_transaction_source_primary",
            "transaction_id",
            unique=True,
            postgresql_where=text("is_primary = true"),
        ),
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_transaction_source_ledger_transaction",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "source_account_id"],
            ["accounts.ledger_id", "accounts.id"],
            name="fk_transaction_source_ledger_account",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    source_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True, index=True
    )
    entity_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    is_primary: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    transaction: Mapped[TransactionAggregateModel] = relationship(
        back_populates="source_identities",
        viewonly=True,
    )


class CurrentTransactionModel(Base):
    """Read-only projection of the single posted Journal revision."""

    __tablename__ = "current_transactions"
    __table_args__: ClassVar[dict[str, object]] = {"info": {"is_view": True}}

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    counter_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    category_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    entry_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_type: Mapped[str] = mapped_column(String(64), nullable=False)
    source_id: Mapped[str] = mapped_column(String(255), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    exclude_from_budget: Mapped[bool] = mapped_column(Boolean, nullable=False)
    exclude_from_ei: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class AccountReconciliationModel(Base):
    __tablename__ = "account_reconciliations"
    __table_args__ = (
        Index(
            "ux_account_reconciliations_ledger_idempotency",
            "ledger_id",
            "idempotency_key",
            unique=True,
        ),
    )

    statement_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("credit_card_statements.id", ondelete="RESTRICT"),
        index=True,
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    balance_before: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    target_balance: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    difference_amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    correction_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    request_payload: Mapped[dict[str, object]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="posted",
        server_default="posted",
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    trigger_source: Mapped[str] = mapped_column(
        String(64),
        nullable=False,
        default="account_detail_inline_edit",
        server_default="account_detail_inline_edit",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class BudgetModel(Base):
    __tablename__ = "budgets"
    __table_args__ = (
        CheckConstraint(
            "scope_type IN ('total', 'category', 'tag')",
            name="ck_budgets_scope_type_valid",
        ),
        CheckConstraint(
            "amount > 0 AND budget_amount_original > 0 AND comparison_amount_base > 0",
            name="ck_budgets_amounts_positive",
        ),
        CheckConstraint(
            """
            (
                scope_type = 'total'
                AND scope_value IS NULL
                AND scope_ref_id IS NULL
                AND category_id IS NULL
            ) OR (
                scope_type = 'category'
                AND scope_ref_id IS NOT NULL
                AND scope_value IS NULL
                AND (category_id IS NULL OR category_id = scope_ref_id)
            ) OR (
                scope_type = 'tag'
                AND scope_value IS NOT NULL
                AND btrim(scope_value) <> ''
                AND scope_ref_id IS NULL
                AND category_id IS NULL
            )
            """,
            name="ck_budgets_scope_shape_valid",
        ),
        Index(
            "ux_budgets_scope_identity",
            "ledger_id",
            "period_type",
            "period_value",
            "scope_type",
            "scope_value",
            "scope_ref_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    period_type: Mapped[str] = mapped_column(String(16), nullable=False)
    period_value: Mapped[str] = mapped_column(String(16), nullable=False)
    category_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSONB)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
    )
    scope_type: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=lambda context: (
            "category"
            if (
                context.get_current_parameters().get("category_id") is not None
                or context.get_current_parameters().get("scope_ref_id") is not None
            )
            else "total"
        ),
    )
    scope_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    scope_ref_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
        default=lambda context: context.get_current_parameters().get("category_id"),
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    budget_amount_original: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
    )
    budget_currency_original: Mapped[str] = mapped_column(String(3), nullable=False)
    comparison_amount_base: Mapped[Decimal] = mapped_column(
        Numeric(24, 4),
        nullable=False,
        default=Decimal("0"),
    )
    comparison_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    comparison_fx_rate_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("fx_rates.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    comparison_policy: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="fixed_at_create",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class SubscriptionModel(Base):
    __tablename__ = "subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    icon_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    icon_key: Mapped[str | None] = mapped_column(String(96), nullable=True)
    icon_url: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    auto_post: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class SubscriptionScheduleRevisionModel(Base):
    __tablename__ = "subscription_schedule_revisions"
    __table_args__ = (
        Index(
            "uq_subscription_schedule_open_revision",
            "subscription_id",
            unique=True,
            postgresql_where=text("effective_until IS NULL"),
        ),
        CheckConstraint(
            "effective_until IS NULL OR effective_until >= effective_from",
            name="ck_subscription_schedule_revision_window",
        ),
        CheckConstraint(
            "frequency IN ('weekly', 'monthly', 'quarterly', 'yearly')",
            name="ck_subscription_schedule_revision_rule_shape",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("subscriptions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    frequency: Mapped[str] = mapped_column(String(16), nullable=False)
    subscription_date: Mapped[date] = mapped_column(Date, nullable=False)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SubscriptionOccurrenceBindingModel(Base):
    __tablename__ = "subscription_occurrence_bindings"
    __table_args__ = (
        UniqueConstraint(
            "schedule_revision_id",
            "due_date",
            name="uq_subscription_occurrence_revision_due",
        ),
        UniqueConstraint(
            "transaction_id",
            name="uq_subscription_occurrence_transaction",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("subscriptions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    schedule_revision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("subscription_schedule_revisions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    occurrence_key: Mapped[str] = mapped_column(
        String(255), nullable=False, unique=True
    )
    due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SubscriptionPauseModel(Base):
    __tablename__ = "subscription_pauses"
    __table_args__ = (
        Index(
            "uq_subscription_open_pause",
            "subscription_id",
            unique=True,
            postgresql_where=text("resumed_on IS NULL"),
        ),
        CheckConstraint(
            "resumed_on IS NULL OR resumed_on >= paused_from",
            name="ck_subscription_pause_window",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    subscription_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("subscriptions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    paused_from: Mapped[date] = mapped_column(Date, nullable=False)
    resumed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class InstallmentModel(Base):
    __tablename__ = "installments"
    __table_args__ = (
        CheckConstraint(
            "total_amount > 0 AND installment_amount > 0 "
            "AND (status = 'needs_repair' OR "
            "(original_amount > 0 AND COALESCE(fee_total, 0) >= 0 "
            "AND COALESCE(fee_per_period, 0) >= 0))",
            name="ck_installments_amounts_valid",
        ),
        CheckConstraint(
            "status = 'needs_repair' OR "
            "total_amount = original_amount + COALESCE(fee_total, 0)",
            name="ck_installments_contract_total",
        ),
        CheckConstraint(
            "installments_total > 0 AND installments_paid >= 0 "
            "AND installments_paid <= installments_total",
            name="ck_installments_progress_valid",
        ),
        CheckConstraint(
            "frequency IN ('weekly', 'monthly', 'yearly')",
            name="ck_installments_frequency_valid",
        ),
        CheckConstraint(
            "status IN ('active', 'completed', 'cancelled', 'needs_repair')",
            name="ck_installments_status_valid",
        ),
        CheckConstraint(
            "(status = 'active' AND installments_paid < installments_total "
            "AND next_due_date IS NOT NULL) OR "
            "(status = 'completed' AND installments_paid = installments_total "
            "AND next_due_date IS NULL) OR "
            "(status = 'cancelled' AND next_due_date IS NULL) OR "
            "(status = 'needs_repair' AND installments_paid < installments_total "
            "AND next_due_date IS NOT NULL)",
            name="ck_installments_status_progress_consistent",
        ),
        CheckConstraint(
            "amount_basis IN ('repayment_total', 'repayment_per_period', "
            "'principal_total', 'principal_per_period', 'legacy_unclassified')",
            name="ck_installments_amount_basis_valid",
        ),
        CheckConstraint(
            "fee_basis IN ('none', 'total', 'per_period', 'legacy_unclassified')",
            name="ck_installments_fee_basis_valid",
        ),
        CheckConstraint(
            "progress_basis IN ('posted_transactions', 'historical_reported')",
            name="ck_installments_progress_basis_valid",
        ),
        CheckConstraint(
            "contract_version >= 2",
            name="ck_installments_contract_version_valid",
        ),
        CheckConstraint(
            "idempotency_key IS NULL OR btrim(idempotency_key) <> ''",
            name="ck_installments_idempotency_key_not_blank",
        ),
        Index(
            "ux_installments_ledger_idempotency",
            "ledger_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    total_amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    original_amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    frequency: Mapped[str] = mapped_column(
        String(16), nullable=False, default="monthly"
    )
    installments_total: Mapped[int] = mapped_column(Integer, nullable=False)
    installments_paid: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    installment_amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    fee_total: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 4), nullable=True, default=Decimal("0")
    )
    fee_per_period: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 4), nullable=True, default=Decimal("0")
    )
    amount_basis: Mapped[str] = mapped_column(
        String(32), nullable=False, default="repayment_total"
    )
    input_amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    fee_basis: Mapped[str] = mapped_column(String(24), nullable=False, default="none")
    fee_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    contract_version: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    edit_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    schedule_snapshot: Mapped[list[dict] | None] = mapped_column(JSONB, nullable=True)
    repair_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    progress_basis: Mapped[str] = mapped_column(
        String(32), nullable=False, default="posted_transactions"
    )
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    next_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
    )
    source_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=True,
    )
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    auto_post: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    exclude_from_budget: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    exclude_from_ei: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class InstallmentPaymentRequestModel(Base):
    """Request-level idempotency record for one installment payment."""

    __tablename__ = "installment_payment_requests"
    __table_args__ = (
        UniqueConstraint(
            "ledger_id",
            "idempotency_key",
            name="uq_installment_payment_requests_ledger_key",
        ),
        UniqueConstraint(
            "installment_id",
            "payment_number",
            name="uq_installment_payment_requests_plan_number",
        ),
        CheckConstraint(
            "payment_number > 0 AND btrim(idempotency_key) <> ''",
            name="ck_installment_payment_requests_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    installment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("installments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    payment_number: Mapped[int] = mapped_column(Integer, nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False)
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class InstallmentConfirmationModel(Base):
    __tablename__ = "installment_confirmations"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    installment_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("installments.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


class GoalModel(Base):
    __tablename__ = "goals"
    __table_args__ = (
        UniqueConstraint("id", "ledger_id", name="uq_goals_id_ledger_id"),
        CheckConstraint(
            "lifecycle_state IN ('draft', 'active', 'paused', 'archived')",
            name="ck_goals_lifecycle_state_valid",
        ),
        ForeignKeyConstraint(
            ["current_definition_revision_id", "id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.goal_id"],
            name="fk_goals_current_definition_owned",
            ondelete="RESTRICT",
            use_alter=True,
            deferrable=True,
            initially="DEFERRED",
        ),
        Index("ix_goals_ledger_lifecycle", "ledger_id", "lifecycle_state"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    lifecycle_state: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="active",
        server_default="active",
        index=True,
    )
    current_definition_revision_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class GoalDefinitionRevisionModel(Base):
    """Immutable, effective-dated definition of what a Goal means."""

    __tablename__ = "goal_definition_revisions"
    __table_args__ = (
        UniqueConstraint(
            "id",
            "goal_id",
            name="uq_goal_definition_revisions_id_goal_id",
        ),
        UniqueConstraint(
            "id",
            "ledger_id",
            name="uq_goal_definition_revisions_id_ledger_id",
        ),
        UniqueConstraint(
            "goal_id",
            "revision_number",
            name="uq_goal_definition_revisions_goal_number",
        ),
        CheckConstraint(
            "priority IN ('none', 'urgent', 'high', 'medium', 'low')",
            name="ck_goal_definition_revisions_priority_valid",
        ),
        CheckConstraint(
            "revision_number > 0",
            name="ck_goal_definition_revisions_number_positive",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_definition_revisions_goal_ledger",
            ondelete="CASCADE",
        ),
        Index(
            "ix_goal_definition_revisions_goal_effective", "goal_id", "effective_from"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(
        String(32), nullable=False, default="none", server_default="none"
    )
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GoalLifecycleEventModel(Base):
    """Append-only lifecycle transition history."""

    __tablename__ = "goal_lifecycle_events"
    __table_args__ = (
        CheckConstraint(
            "from_state IS NULL OR "
            "from_state IN ('draft', 'active', 'paused', 'archived')",
            name="ck_goal_lifecycle_events_from_state_valid",
        ),
        CheckConstraint(
            "to_state IN ('draft', 'active', 'paused', 'archived')",
            name="ck_goal_lifecycle_events_to_state_valid",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_lifecycle_events_goal_ledger",
            ondelete="CASCADE",
        ),
        Index("ix_goal_lifecycle_events_goal_occurred", "goal_id", "occurred_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ledger_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    from_state: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GoalFactorRuleModel(Base):
    """One immutable factor boundary inside a Goal definition revision."""

    __tablename__ = "goal_factor_rules"
    __table_args__ = (
        CheckConstraint(
            "presentation_role IN ('primary', 'supporting')",
            name="ck_goal_factor_rules_presentation_role_valid",
        ),
        CheckConstraint(
            "health_effect IN ('required', 'informational')",
            name="ck_goal_factor_rules_health_effect_valid",
        ),
        CheckConstraint(
            "direction IN ('at_least', 'at_most')",
            name="ck_goal_factor_rules_direction_valid",
        ),
        CheckConstraint(
            "metric_key IN ("
            "'net_worth', 'liquid_assets', 'monthly_income', "
            "'monthly_expense', 'monthly_net_cash_flow', "
            "'savings_rate_percent', 'liquidity_coverage_months', "
            "'survival_runway_months')",
            name="ck_goal_factor_rules_metric_catalog_valid",
        ),
        CheckConstraint(
            'scope = \'{"type":"ledger"}\'::jsonb',
            name="ck_goal_factor_rules_scope_canonical",
        ),
        CheckConstraint(
            "direction = CASE WHEN metric_key = 'monthly_expense' "
            "THEN 'at_most' ELSE 'at_least' END",
            name="ck_goal_factor_rules_catalog_direction",
        ),
        CheckConstraint(
            "(direction = 'at_least' AND critical_boundary < healthy_boundary) "
            "OR (direction = 'at_most' AND critical_boundary > healthy_boundary)",
            name="ck_goal_factor_rules_boundaries_ordered",
        ),
        CheckConstraint(
            "position >= 0",
            name="ck_goal_factor_rules_position_nonnegative",
        ),
        ForeignKeyConstraint(
            ["definition_revision_id", "ledger_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.ledger_id"],
            name="fk_goal_factor_rules_revision_ledger",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "definition_revision_id",
            "position",
            name="uq_goal_factor_rules_revision_position",
        ),
        UniqueConstraint(
            "definition_revision_id",
            "identity_key",
            name="uq_goal_factor_rules_revision_identity",
        ),
        Index(
            "ux_goal_factor_rules_revision_primary",
            "definition_revision_id",
            unique=True,
            postgresql_where=text("enabled = true AND presentation_role = 'primary'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    definition_revision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    metric_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    identity_key: Mapped[str] = mapped_column(String(160), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    label: Mapped[str] = mapped_column(String(255), nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    scope_json: Mapped[dict] = mapped_column(
        "scope", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    window_json: Mapped[dict] = mapped_column(
        "window",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    presentation_role: Mapped[str] = mapped_column(String(32), nullable=False)
    health_effect: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)
    healthy_boundary: Mapped[Decimal] = mapped_column(Numeric(24, 6), nullable=False)
    critical_boundary: Mapped[Decimal] = mapped_column(Numeric(24, 6), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GoalFundingBindingModel(Base):
    """Operational account binding for Goals that hold real funds."""

    __tablename__ = "goal_funding_bindings"
    __table_args__ = (
        CheckConstraint(
            "funding_mode IN ('existing', 'virtual')",
            name="ck_goal_funding_bindings_funding_mode_valid",
        ),
        CheckConstraint(
            "revision_number > 0",
            name="ck_goal_funding_bindings_revision_positive",
        ),
        CheckConstraint(
            "(active_binding = true AND closed_at IS NULL) OR "
            "(active_binding = false AND closed_at IS NOT NULL)",
            name="ck_goal_funding_bindings_active_closed_consistent",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_goal_funding_bindings_currency_valid",
        ),
        CheckConstraint(
            "funding_mode = 'existing' OR include_account_balance = false",
            name="ck_goal_funding_bindings_balance_inclusion_valid",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_funding_bindings_goal_ledger",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "funding_account_id"],
            ["accounts.ledger_id", "accounts.id"],
            name="fk_goal_funding_bindings_account_ledger",
            ondelete="RESTRICT",
        ),
        Index(
            "ux_goal_funding_bindings_active_account",
            "funding_account_id",
            unique=True,
            postgresql_where=text("active_binding = true"),
        ),
    )

    goal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    funding_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    funding_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    include_account_balance: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
    )
    revision_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    active_binding: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    closed_at: Mapped[datetime | None] = mapped_column(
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


class GoalFundingBindingEventModel(Base):
    """Append-only audit event for bind, unbind, and rebind commands."""

    __tablename__ = "goal_funding_binding_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('bound', 'unbound', 'rebound', 'archived', "
            "'balance_inclusion_changed')",
            name="ck_goal_funding_binding_events_type_valid",
        ),
        CheckConstraint(
            "revision_number > 0",
            name="ck_goal_funding_binding_events_revision_positive",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_funding_binding_events_goal_ledger",
            ondelete="CASCADE",
        ),
        UniqueConstraint(
            "goal_id",
            "revision_number",
            name="uq_goal_funding_binding_events_goal_revision",
        ),
        Index(
            "ix_goal_funding_binding_events_goal_occurred",
            "goal_id",
            "occurred_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ledger_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    revision_number: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_binding_json: Mapped[dict | None] = mapped_column(
        "previous_binding", JSONB, nullable=True
    )
    current_binding_json: Mapped[dict | None] = mapped_column(
        "current_binding", JSONB, nullable=True
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GoalCommandReceiptModel(Base):
    """Ledger-scoped, exactly-once receipt for terminal Goal commands."""

    __tablename__ = "goal_command_receipts"
    __table_args__ = (
        CheckConstraint(
            "command_kind IN ('create', 'definition_revision', "
            "'lifecycle_transition', 'funding_bind', 'funding_rebind', "
            "'funding_unbind', 'funding_balance_inclusion', 'funded_archive')",
            name="ck_goal_command_receipts_kind_valid",
        ),
        CheckConstraint(
            "(goal_id IS NULL AND result IS NULL AND completed_at IS NULL) OR "
            "(goal_id IS NOT NULL AND result IS NOT NULL AND completed_at IS NOT NULL)",
            name="ck_goal_command_receipts_completion_consistent",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_command_receipts_goal_ledger",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "ledger_id",
            "idempotency_key",
            name="uq_goal_command_receipts_ledger_key",
        ),
        Index(
            "ix_goal_command_receipts_goal_completed",
            "goal_id",
            "completed_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    command_kind: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    goal_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    result_json: Mapped[dict | None] = mapped_column("result", JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class GoalFundingRuleModel(Base):
    """Revisioned funding target; absence of a target means open-ended funding."""

    __tablename__ = "goal_funding_rules"
    __table_args__ = (
        CheckConstraint(
            "target_amount IS NULL OR target_amount > 0",
            name="ck_goal_funding_rules_target_positive",
        ),
        CheckConstraint(
            "currency ~ '^[A-Z]{3}$'",
            name="ck_goal_funding_rules_currency_valid",
        ),
        CheckConstraint(
            "(start_date IS NULL AND target_date IS NULL "
            "AND monthly_contribution IS NULL) OR "
            "(start_date IS NOT NULL AND target_date IS NOT NULL "
            "AND monthly_contribution IS NOT NULL AND target_amount IS NOT NULL "
            "AND target_date > start_date AND monthly_contribution > 0)",
            name="ck_goal_funding_rules_contribution_plan",
        ),
        ForeignKeyConstraint(
            ["definition_revision_id", "ledger_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.ledger_id"],
            name="fk_goal_funding_rules_revision_ledger",
            ondelete="CASCADE",
        ),
    )

    definition_revision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    target_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    monthly_contribution: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 4), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GoalAssessmentSnapshotModel(Base):
    """Immutable closed-period Goal assessment."""

    __tablename__ = "goal_assessment_snapshots"
    __table_args__ = (
        CheckConstraint(
            "availability IN ('available', 'partial', 'unavailable')",
            name="ck_goal_assessment_snapshots_availability_valid",
        ),
        CheckConstraint(
            "period_end >= period_start",
            name="ck_goal_assessment_snapshots_period_valid",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_assessment_snapshots_goal_ledger",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["definition_revision_id", "ledger_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.ledger_id"],
            name="fk_goal_assessment_snapshots_revision_ledger",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["definition_revision_id", "goal_id"],
            ["goal_definition_revisions.id", "goal_definition_revisions.goal_id"],
            name="fk_goal_assessment_snapshots_revision_goal",
            ondelete="CASCADE",
        ),
        Index(
            "ux_goal_assessment_snapshots_identity",
            "goal_id",
            "definition_revision_id",
            "period_end",
            "evaluator_version",
            "scope_fingerprint",
            "source_revision",
            unique=True,
        ),
        Index(
            "ix_goal_assessment_snapshots_goal_period",
            "goal_id",
            "period_end",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    ledger_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    definition_revision_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    evaluator_version: Mapped[str] = mapped_column(String(64), nullable=False)
    scope_payload_json: Mapped[dict] = mapped_column(
        "scope_payload", JSONB, nullable=False
    )
    scope_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_revision: Mapped[str] = mapped_column(String(128), nullable=False)
    source_identity_json: Mapped[dict] = mapped_column(
        "source_identity", JSONB, nullable=False
    )
    availability: Mapped[str] = mapped_column(String(32), nullable=False)
    assessment_json: Mapped[dict] = mapped_column("assessment", JSONB, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class GoalFundingSourceModel(Base):
    """Outstanding Goal-attributed balance grouped by its real source account."""

    __tablename__ = "goal_funding_sources"
    __table_args__ = (
        UniqueConstraint(
            "goal_id",
            "source_account_id",
            name="uq_goal_funding_sources_goal_account",
        ),
        CheckConstraint(
            "contributed_amount >= 0 AND outstanding_amount >= 0",
            name="ck_goal_funding_sources_amounts_non_negative",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_funding_sources_goal_ledger",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "source_account_id"],
            ["accounts.ledger_id", "accounts.id"],
            name="fk_goal_funding_sources_account_ledger",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    source_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        nullable=True,
        index=True,
    )
    source_account_name: Mapped[str] = mapped_column(String(255), nullable=False)
    contributed_amount: Mapped[Decimal] = mapped_column(
        Numeric(24, 4), nullable=False, default=Decimal("0"), server_default="0"
    )
    outstanding_amount: Mapped[Decimal] = mapped_column(
        Numeric(24, 4), nullable=False, default=Decimal("0"), server_default="0"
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


class GoalFundingOccurrenceBindingModel(Base):
    """Immutable semantic binding between one Goal funding event and a transaction."""

    __tablename__ = "goal_funding_occurrence_bindings"
    __table_args__ = (
        CheckConstraint(
            "movement_kind IN ('contribution', 'release', 'migration', 'return')",
            name="ck_goal_funding_occurrences_kind_valid",
        ),
        CheckConstraint(
            "binding_revision > 0 AND btrim(occurrence_key) <> ''",
            name="ck_goal_funding_occurrences_identity_valid",
        ),
        ForeignKeyConstraint(
            ["goal_id", "ledger_id"],
            ["goals.id", "goals.ledger_id"],
            name="fk_goal_funding_occurrences_goal_ledger",
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["ledger_id", "transaction_id"],
            ["transactions.ledger_id", "transactions.id"],
            name="fk_goal_funding_occurrences_transaction_ledger",
            ondelete="RESTRICT",
        ),
        UniqueConstraint(
            "goal_id",
            "occurrence_key",
            name="uq_goal_funding_occurrences_goal_key",
        ),
        UniqueConstraint(
            "transaction_id",
            name="uq_goal_funding_occurrences_transaction",
        ),
        Index(
            "ix_goal_funding_occurrences_goal_created",
            "goal_id",
            "created_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    occurrence_key: Mapped[str] = mapped_column(String(255), nullable=False)
    movement_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    binding_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# --- Approval-gated proposal groups -------------------------------------------


class ProposalGroupORM(Base):
    __tablename__ = "proposal_groups"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'partially_approved', "
            "'rejected', 'expired', 'failed')",
            name="ck_proposal_groups_status",
        ),
        CheckConstraint("version >= 1", name="ck_proposal_groups_version_positive"),
        Index("ix_proposal_groups_session_created", "session_id", "created_at"),
    )

    group_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor: Mapped[str] = mapped_column(String(256), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    executed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    items: Mapped[list[ProposalItemORM]] = relationship(
        "ProposalItemORM",
        back_populates="group",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ProposalItemORM(Base):
    __tablename__ = "proposal_items"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'failed', 'superseded')",
            name="ck_proposal_items_status",
        ),
        CheckConstraint(
            "display_order >= 1",
            name="ck_proposal_items_display_order_positive",
        ),
        UniqueConstraint(
            "group_id", "display_order", name="uq_proposal_items_group_display_order"
        ),
        ForeignKeyConstraint(
            ["item_id", "current_revision_id"],
            ["proposal_revisions.item_id", "proposal_revisions.revision_id"],
            name="fk_proposal_items_current_revision_owner",
            deferrable=True,
            initially="DEFERRED",
        ),
    )

    item_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    group_id: Mapped[str] = mapped_column(
        String(80),
        ForeignKey("proposal_groups.group_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    display_order: Mapped[int] = mapped_column(Integer, nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    current_revision_id: Mapped[str] = mapped_column(String(80), nullable=False)
    execution_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    group: Mapped[ProposalGroupORM] = relationship(back_populates="items")
    revisions: Mapped[list[ProposalRevisionORM]] = relationship(
        "ProposalRevisionORM",
        back_populates="item",
        cascade="all, delete-orphan",
        passive_deletes=True,
        foreign_keys="ProposalRevisionORM.item_id",
    )


class ProposalRevisionORM(Base):
    __tablename__ = "proposal_revisions"

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'failed', 'superseded')",
            name="ck_proposal_revisions_status",
        ),
        UniqueConstraint(
            "item_id",
            "revision_id",
            name="uq_proposal_revisions_item_revision",
        ),
        ForeignKeyConstraint(
            ["item_id", "supersedes_revision_id"],
            ["proposal_revisions.item_id", "proposal_revisions.revision_id"],
            name="fk_proposal_revisions_supersedes_owner",
            deferrable=True,
            initially="DEFERRED",
        ),
        Index("ix_proposal_revisions_item_created", "item_id", "created_at"),
    )

    revision_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    item_id: Mapped[str] = mapped_column(
        String(80),
        ForeignKey("proposal_items.item_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    details: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    impact_snapshot: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    payload: Mapped[dict] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    supersedes_revision_id: Mapped[str | None] = mapped_column(
        String(80), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    item: Mapped[ProposalItemORM] = relationship(
        back_populates="revisions",
        foreign_keys=[item_id],
    )


# --- Public landing-page access requests (waitlist leads) ----------------------


class LandingAccessRequestModel(Base):
    """Public marketing-site "Request access" leads.

    Deliberately a **global**, non-owner-scoped table: the public submit
    endpoint inserts rows without an authenticated principal, and the
    admin list endpoint reads them. Submission is idempotent on the
    normalized email (lower-cased, trimmed) via a unique constraint, so a
    repeated address quietly returns the existing row instead of 409-ing.
    """

    __tablename__ = "landing_access_requests"

    __table_args__ = (
        UniqueConstraint(
            "email_normalized",
            name="uq_landing_access_requests_email_normalized",
        ),
        Index("ix_landing_access_requests_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    email_normalized: Mapped[str] = mapped_column(String(320), nullable=False)
    source: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="landing"
    )
    user_agent: Mapped[str | None] = mapped_column(Text, nullable=True)
    referrer: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


# --- Authenticated beta feedback and notification outbox ---------------------


class BetaFeedbackModel(Base):
    """User-authored feedback stored by Vestry's hosted API."""

    __tablename__ = "beta_feedback"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id",
            "idempotency_key",
            name="uq_beta_feedback_owner_idempotency",
        ),
        CheckConstraint(
            "category IN ('bug', 'idea', 'question', 'ai_response', 'other')",
            name="ck_beta_feedback_category",
        ),
        CheckConstraint(
            "source IN ('help_menu', 'settings', 'thumbs_down')",
            name="ck_beta_feedback_source",
        ),
        CheckConstraint(
            "reasons <@ ARRAY['incorrect', 'unclear', 'missing_context', "
            "'tool_data_problem', 'other']::varchar[] AND cardinality(reasons) <= 5",
            name="ck_beta_feedback_reasons",
        ),
        CheckConstraint(
            "status IN ('new', 'acknowledged', 'investigating', 'resolved', 'closed')",
            name="ck_beta_feedback_status",
        ),
        Index("ix_beta_feedback_owner_created", "owner_user_id", "created_at"),
        Index("ix_beta_feedback_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False
    )
    short_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    reasons: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), nullable=False, default=list, server_default=text("'{}'")
    )
    context: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    allow_contact: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    diagnostics_included: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="new", server_default="new"
    )
    app_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    build_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    platform: Mapped[str | None] = mapped_column(String(32), nullable=True)
    architecture: Mapped[str | None] = mapped_column(String(32), nullable=True)
    locale: Mapped[str | None] = mapped_column(String(32), nullable=True)
    installation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delete_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class BetaFeedbackDiagnosticsModel(Base):
    """Explicitly consented, allowlisted diagnostics for one feedback item."""

    __tablename__ = "beta_feedback_diagnostics"
    __table_args__ = (
        CheckConstraint(
            "schema_version = 1", name="ck_beta_feedback_diagnostics_version"
        ),
    )

    feedback_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("beta_feedback.id", ondelete="CASCADE"),
        primary_key=True,
    )
    schema_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BetaFeedbackNotificationOutboxModel(Base):
    """Durable Slack-delivery state written in the feedback transaction."""

    __tablename__ = "beta_feedback_notification_outbox"
    __table_args__ = (
        CheckConstraint(
            "state IN ('pending', 'processing', 'delivered', 'failed')",
            name="ck_beta_feedback_outbox_state",
        ),
        CheckConstraint("attempts >= 0", name="ck_beta_feedback_outbox_attempts"),
        Index(
            "ix_beta_feedback_outbox_due",
            "state",
            "next_attempt_at",
            postgresql_where=text(
                "attempts < 8 AND state IN ('pending', 'processing')"
            ),
        ),
    )

    feedback_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("beta_feedback.id", ondelete="CASCADE"),
        primary_key=True,
    )
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
