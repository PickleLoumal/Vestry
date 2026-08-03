"""
SQLAlchemy models for self-hosted single-entry ledger.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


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


class LedgerModel(Base):
    __tablename__ = "ledgers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    reporting_currency: Mapped[str] = mapped_column(String(3), nullable=False)
    owner_user_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    accounts: Mapped[list["AccountModel"]] = relationship(
        back_populates="ledger", cascade="all, delete-orphan"
    )
    categories: Mapped[list["CategoryModel"]] = relationship(
        back_populates="ledger", cascade="all, delete-orphan"
    )
    journal_entries: Mapped[list["JournalEntryModel"]] = relationship(
        back_populates="ledger",
        cascade="all, delete-orphan",
    )
    fx_rates: Mapped[list["FxRateModel"]] = relationship(
        back_populates="ledger",
        cascade="all, delete-orphan",
    )
    transactions: Mapped[list["TransactionModel"]] = relationship(
        back_populates="ledger", cascade="all, delete-orphan"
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
        CheckConstraint(
            "type IN ('asset', 'liability', 'credit_card')",
            name="ck_accounts_type_valid",
        ),
        CheckConstraint(
            "opening_balance = 0 OR opening_balance_as_of IS NOT NULL",
            name="ck_accounts_opening_balance_has_date",
        ),
        Index(
            "ux_accounts_ledger_normalized_name",
            "ledger_id",
            text("lower(btrim(name))"),
            unique=True,
            postgresql_where=text("is_system = false"),
        ),
    )

    ledger: Mapped["LedgerModel"] = relationship(back_populates="accounts")
    owned_transactions: Mapped[list["TransactionModel"]] = relationship(
        "TransactionModel",
        foreign_keys="TransactionModel.account_id",
        back_populates="account",
    )
    counter_transactions: Mapped[list["TransactionModel"]] = relationship(
        "TransactionModel",
        foreign_keys="TransactionModel.counter_account_id",
        back_populates="counter_account",
    )
    credit_card_profile: Mapped["CreditCardProfileModel | None"] = relationship(
        back_populates="account",
        cascade="all, delete-orphan",
        foreign_keys="CreditCardProfileModel.account_id",
        uselist=False,
    )
    credit_card_statements: Mapped[list["CreditCardStatementModel"]] = relationship(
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
    autopay_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    minimum_payment_rule: Mapped[str | None] = mapped_column(String(64), nullable=True)
    minimum_payment_fixed_amount: Mapped[Decimal | None] = mapped_column(
        Numeric(24, 4), nullable=True
    )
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

    account: Mapped["AccountModel"] = relationship(
        back_populates="credit_card_profile",
        foreign_keys=[account_id],
    )
    default_funding_account: Mapped["AccountModel | None"] = relationship(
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

    account: Mapped["AccountModel"] = relationship(
        back_populates="credit_card_statements",
        foreign_keys=[account_id],
    )
    ledger: Mapped["LedgerModel"] = relationship(foreign_keys=[ledger_id])
    payments: Mapped[list["CreditCardStatementPaymentModel"]] = relationship(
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    statement: Mapped["CreditCardStatementModel"] = relationship(
        back_populates="payments"
    )
    transaction: Mapped["TransactionModel"] = relationship(
        foreign_keys=[transaction_id]
    )


class CategoryModel(Base):
    __tablename__ = "categories"
    __table_args__ = (
        CheckConstraint("btrim(name) <> ''", name="ck_categories_name_not_blank"),
        Index(
            "ux_categories_root_name_per_type",
            "ledger_id",
            "type",
            text("lower(btrim(name))"),
            unique=True,
            postgresql_where=text("parent_id IS NULL"),
        ),
        Index(
            "ux_categories_child_name_per_parent",
            "ledger_id",
            "type",
            "parent_id",
            text("lower(btrim(name))"),
            unique=True,
            postgresql_where=text("parent_id IS NOT NULL"),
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
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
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

    ledger: Mapped["LedgerModel"] = relationship(back_populates="categories")
    parent: Mapped["CategoryModel | None"] = relationship(
        remote_side=[id], backref="children"
    )
    transactions: Mapped[list["TransactionModel"]] = relationship(
        back_populates="category"
    )


class JournalEntryModel(Base):
    __tablename__ = "journal_entries"
    __table_args__ = (
        CheckConstraint(
            "status IN ('posted', 'superseded', 'voided')",
            name="ck_journal_entries_status_valid",
        ),
        Index(
            "ux_journal_entries_single_successor",
            "supersedes_journal_entry_id",
            unique=True,
            postgresql_where=text("supersedes_journal_entry_id IS NOT NULL"),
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
    entry_kind: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    occurred_at: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    primary_category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    source_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    external_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="posted")
    supersedes_journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="SET NULL"),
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

    ledger: Mapped["LedgerModel"] = relationship(back_populates="journal_entries")
    primary_category: Mapped["CategoryModel | None"] = relationship(
        foreign_keys=[primary_category_id]
    )
    postings: Mapped[list["PostingModel"]] = relationship(
        back_populates="journal_entry",
        cascade="all, delete-orphan",
    )
    fx_execution_context: Mapped["FxExecutionContextModel | None"] = relationship(
        back_populates="journal_entry",
        cascade="all, delete-orphan",
        uselist=False,
    )
    transaction_projection: Mapped["TransactionModel | None"] = relationship(
        back_populates="journal_entry",
        uselist=False,
    )
    supersedes: Mapped["JournalEntryModel | None"] = relationship(
        remote_side=[id],
        foreign_keys=[supersedes_journal_entry_id],
        back_populates="successor",
    )
    successor: Mapped["JournalEntryModel | None"] = relationship(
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
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    posting_role: Mapped[str] = mapped_column(String(32), nullable=False)
    amount_signed: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    journal_entry: Mapped["JournalEntryModel"] = relationship(back_populates="postings")
    account: Mapped["AccountModel"] = relationship(foreign_keys=[account_id])
    category: Mapped["CategoryModel | None"] = relationship(foreign_keys=[category_id])


class FxExecutionContextModel(Base):
    __tablename__ = "fx_execution_contexts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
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

    journal_entry: Mapped["JournalEntryModel"] = relationship(
        back_populates="fx_execution_context"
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

    ledger: Mapped["LedgerModel"] = relationship(back_populates="fx_rates")


class TransactionModel(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_transactions_amount_positive"),
        CheckConstraint(
            "idempotency_key IS NULL OR btrim(idempotency_key) <> ''",
            name="ck_transactions_idempotency_key_not_blank",
        ),
        UniqueConstraint(
            "ledger_id",
            "idempotency_key",
            name="uq_transactions_ledger_idempotency_key",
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
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    counter_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("categories.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("journal_entries.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(24, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False, default="expense")
    date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    external_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    ledger: Mapped["LedgerModel"] = relationship(back_populates="transactions")
    account: Mapped["AccountModel"] = relationship(
        foreign_keys=[account_id], back_populates="owned_transactions"
    )
    counter_account: Mapped["AccountModel | None"] = relationship(
        foreign_keys=[counter_account_id],
        back_populates="counter_transactions",
    )
    category: Mapped["CategoryModel | None"] = relationship(
        back_populates="transactions"
    )
    journal_entry: Mapped["JournalEntryModel | None"] = relationship(
        back_populates="transaction_projection"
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
        CheckConstraint(
            "effective_until IS NULL OR effective_until > effective_from",
            name="ck_subscription_schedule_revision_window",
        ),
        CheckConstraint(
            "(frequency = 'weekly' AND weekday BETWEEN 0 AND 6 "
            "AND day_mode IS NULL AND day_of_month IS NULL "
            "AND month_of_year IS NULL AND quarter_phase_month IS NULL) OR "
            "(frequency = 'monthly' AND weekday IS NULL "
            "AND day_mode IN ('day_of_month', 'end_of_month') "
            "AND month_of_year IS NULL AND quarter_phase_month IS NULL) OR "
            "(frequency = 'quarterly' AND weekday IS NULL "
            "AND day_mode IN ('day_of_month', 'end_of_month') "
            "AND month_of_year IS NULL AND quarter_phase_month BETWEEN 1 AND 3) OR "
            "(frequency = 'yearly' AND weekday IS NULL "
            "AND day_mode IN ('day_of_month', 'end_of_month') "
            "AND month_of_year BETWEEN 1 AND 12 AND quarter_phase_month IS NULL)",
            name="ck_subscription_schedule_revision_rule_shape",
        ),
        CheckConstraint(
            "(day_mode = 'day_of_month' AND day_of_month BETWEEN 1 AND 31) OR "
            "(day_mode = 'end_of_month' AND day_of_month IS NULL) OR "
            "(frequency = 'weekly' AND day_mode IS NULL AND day_of_month IS NULL)",
            name="ck_subscription_schedule_revision_day_shape",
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
    weekday: Mapped[int | None] = mapped_column(Integer, nullable=True)
    day_mode: Mapped[str | None] = mapped_column(String(16), nullable=True)
    day_of_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    month_of_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    quarter_phase_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
            "origin IN ('manual', 'conversation', 'statement_conversion', "
            "'onboarding', 'csv_import', 'legacy_import')",
            name="ck_installments_origin_valid",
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
    fee_basis: Mapped[str] = mapped_column(
        String(24), nullable=False, default="none"
    )
    fee_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    contract_version: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    repair_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    origin: Mapped[str] = mapped_column(
        String(32), nullable=False, default="manual"
    )
    origin_metadata: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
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
    idempotency_key: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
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
        CheckConstraint(
            "status IN ('draft', 'active', 'paused', 'completed', 'archived')",
            name="ck_goals_status_valid",
        ),
        CheckConstraint(
            "priority IN ('critical', 'standard', 'aspirational')",
            name="ck_goals_priority_valid",
        ),
        CheckConstraint(
            "kind IN ('quantified', 'savings')",
            name="ck_goals_kind_valid",
        ),
        CheckConstraint(
            "scope_type IN ('ledger', 'account', 'category', 'tag')",
            name="ck_goals_scope_type_valid",
        ),
        Index("ix_goals_ledger_status_priority", "ledger_id", "status", "priority"),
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
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    template_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="quantified",
        server_default="quantified",
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="draft", server_default="draft", index=True
    )
    priority: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="standard",
        server_default="standard",
        index=True,
    )
    scope_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="ledger", server_default="ledger"
    )
    scope_ref_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    scope_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    primary_metric: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    guardrails: Mapped[list[dict]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    target_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(
        "metadata",
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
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


class GoalSavingsProfileModel(Base):
    """Funding account and target configuration for a savings Goal."""

    __tablename__ = "goal_savings_profiles"
    __table_args__ = (
        CheckConstraint(
            "funding_mode IN ('existing', 'virtual')",
            name="ck_goal_savings_profiles_funding_mode_valid",
        ),
        CheckConstraint(
            "target_amount IS NULL OR target_amount > 0",
            name="ck_goal_savings_profiles_target_positive",
        ),
        Index(
            "ux_goal_savings_profiles_active_account",
            "funding_account_id",
            unique=True,
            postgresql_where=text("active_binding = true"),
        ),
    )

    goal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("goals.id", ondelete="CASCADE"),
        primary_key=True,
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    funding_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    funding_mode: Mapped[str] = mapped_column(String(32), nullable=False)
    target_amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4), nullable=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    active_binding: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="true",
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


class GoalFundingSourceModel(Base):
    """Outstanding virtual-Goal balance attributed to one real source account."""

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
    goal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("accounts.id", ondelete="SET NULL"),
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


class GoalEvaluationSnapshotModel(Base):
    __tablename__ = "goal_evaluation_snapshots"
    __table_args__ = (
        Index(
            "ix_goal_evaluation_snapshots_goal_evaluated",
            "goal_id",
            "evaluated_at",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    goal_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("goals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    ledger_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ledgers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    primary_metric_value: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    guardrail_values: Mapped[list[dict]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    health_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    blockers: Mapped[list[dict]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    quant_meta: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )


# --- Approval-gated proposals (legacy single + grouped batches) ----------------


class ProposalLegacyRecordModel(Base):
    """Single-proposal rows retained for the legacy proposal-id alias."""

    __tablename__ = "proposal_legacy_records"

    proposal_id: Mapped[str] = mapped_column(String(80), primary_key=True)
    session_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(256), nullable=False)
    action_type: Mapped[str] = mapped_column(String(64), nullable=False)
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
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    executed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    execution_result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)


class ProposalGroupORM(Base):
    __tablename__ = "proposal_groups"

    __table_args__ = (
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

    items: Mapped[list["ProposalItemORM"]] = relationship(
        "ProposalItemORM",
        back_populates="group",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ProposalItemORM(Base):
    __tablename__ = "proposal_items"

    __table_args__ = (
        UniqueConstraint(
            "group_id", "display_order", name="uq_proposal_items_group_display_order"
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
    legacy_proposal_id: Mapped[str | None] = mapped_column(String(80), nullable=True)

    group: Mapped["ProposalGroupORM"] = relationship(back_populates="items")
    revisions: Mapped[list["ProposalRevisionORM"]] = relationship(
        "ProposalRevisionORM",
        back_populates="item",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )


class ProposalRevisionORM(Base):
    __tablename__ = "proposal_revisions"

    __table_args__ = (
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

    item: Mapped["ProposalItemORM"] = relationship(back_populates="revisions")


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
