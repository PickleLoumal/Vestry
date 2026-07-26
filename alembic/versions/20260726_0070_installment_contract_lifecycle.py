"""Canonicalize installment contracts and payment idempotency.

Revision ID: 20260726_0070
Revises: 20260726_0069
Create Date: 2026-07-26
"""

from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "20260726_0070"
down_revision = "20260726_0069"
branch_labels = None
depends_on = None

_MINOR_UNITS_SQL = """
CASE
  WHEN currency IN (
    'BIF', 'CLP', 'DJF', 'GNF', 'ISK', 'JPY', 'KMF', 'KRW', 'PYG',
    'RWF', 'UGX', 'UYI', 'VND', 'VUV', 'XAF', 'XOF', 'XPF'
  ) THEN 0
  WHEN currency IN ('BHD', 'IQD', 'JOD', 'KWD', 'LYD', 'OMR', 'TND') THEN 3
  WHEN currency IN ('CLF', 'UYW') THEN 4
  ELSE 2
END
"""


def upgrade() -> None:
    op.drop_index(
        "ux_installments_ledger_onboarding_idempotency",
        table_name="installments",
    )
    op.alter_column(
        "installments",
        "onboarding_idempotency_key",
        new_column_name="idempotency_key",
        existing_type=sa.String(length=255),
        existing_nullable=True,
    )
    op.add_column(
        "installments",
        sa.Column("amount_basis", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("input_amount", sa.Numeric(24, 4), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("fee_basis", sa.String(length=24), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column("fee_amount", sa.Numeric(24, 4), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column(
            "contract_version",
            sa.Integer(),
            nullable=False,
            server_default="2",
        ),
    )
    op.add_column(
        "installments",
        sa.Column("repair_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "installments",
        sa.Column(
            "origin",
            sa.String(length=32),
            nullable=False,
            server_default="legacy_import",
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "origin_metadata",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "installments",
        sa.Column(
            "progress_basis",
            sa.String(length=32),
            nullable=False,
            server_default="posted_transactions",
        ),
    )
    for constraint in (
        "ck_installments_amounts_valid",
        "ck_installments_contract_total",
        "ck_installments_status_valid",
        "ck_installments_status_progress_consistent",
    ):
        op.drop_constraint(constraint, "installments", type_="check")

    op.execute(
        """
        UPDATE installments
        SET progress_basis = CASE
          WHEN installments_paid > 0 THEN 'historical_reported'
          ELSE 'posted_transactions'
        END
        """
    )

    op.execute(
        """
        UPDATE installments
        SET
          amount_basis = 'repayment_total',
          input_amount = total_amount,
          fee_basis = CASE
            WHEN COALESCE(fee_per_period, 0) > 0
                 AND (
                   COALESCE(fee_total, 0) = 0
                   OR fee_total = fee_per_period * installments_total
                 )
              THEN 'per_period'
            WHEN COALESCE(fee_total, 0) > 0 THEN 'total'
            ELSE 'none'
          END,
          fee_amount = CASE
            WHEN COALESCE(fee_per_period, 0) > 0
                 AND (
                   COALESCE(fee_total, 0) = 0
                   OR fee_total = fee_per_period * installments_total
                 )
              THEN fee_per_period
            WHEN COALESCE(fee_total, 0) > 0 THEN fee_total
            ELSE NULL
          END
        """
    )

    op.execute(
        f"""
        UPDATE installments
        SET
          fee_basis = CASE
            WHEN COALESCE(fee_per_period, 0) > 0 THEN 'per_period'
            WHEN COALESCE(fee_total, 0) > 0 THEN 'total'
            ELSE 'none'
          END,
          fee_amount = CASE
            WHEN COALESCE(fee_per_period, 0) > 0 THEN fee_per_period
            WHEN COALESCE(fee_total, 0) > 0 THEN fee_total
            ELSE NULL
          END,
          fee_total = CASE
            WHEN COALESCE(fee_per_period, 0) > 0
              THEN fee_per_period * installments_total
            ELSE COALESCE(fee_total, 0)
          END,
          original_amount = total_amount - CASE
            WHEN COALESCE(fee_per_period, 0) > 0
              THEN fee_per_period * installments_total
            ELSE COALESCE(fee_total, 0)
          END,
          installment_amount = round(
            total_amount / installments_total,
            {_MINOR_UNITS_SQL}
          )
        WHERE (
            total_amount <> original_amount + COALESCE(fee_total, 0)
            OR installment_amount <> round(
              total_amount / installments_total,
              {_MINOR_UNITS_SQL}
            )
          )
          AND installments_total IN (3, 6, 12, 24)
          AND total_amount > CASE
            WHEN COALESCE(fee_per_period, 0) > 0
              THEN fee_per_period * installments_total
            ELSE COALESCE(fee_total, 0)
          END
        """
    )

    op.execute(
        """
        UPDATE installments
        SET
          status = 'needs_repair',
          auto_post = false,
          amount_basis = COALESCE(amount_basis, 'legacy_unclassified'),
          input_amount = COALESCE(input_amount, total_amount),
          fee_basis = COALESCE(fee_basis, 'legacy_unclassified'),
          repair_reason = 'legacy_contract_cannot_be_reconciled'
        WHERE installments_total NOT IN (3, 6, 12, 24)
           OR total_amount <= 0
           OR installment_amount <= 0
           OR original_amount <= 0
           OR total_amount <> original_amount + COALESCE(fee_total, 0)
        """
    )

    op.alter_column("installments", "amount_basis", nullable=False)
    op.alter_column("installments", "input_amount", nullable=False)
    op.alter_column("installments", "fee_basis", nullable=False)
    op.create_index(
        "ux_installments_ledger_idempotency",
        "installments",
        ["ledger_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_installments_amounts_valid",
        "installments",
        "total_amount > 0 AND installment_amount > 0 "
        "AND (status = 'needs_repair' OR "
        "(original_amount > 0 AND COALESCE(fee_total, 0) >= 0 "
        "AND COALESCE(fee_per_period, 0) >= 0))",
    )
    op.create_check_constraint(
        "ck_installments_contract_total",
        "installments",
        "status = 'needs_repair' OR "
        "total_amount = original_amount + COALESCE(fee_total, 0)",
    )
    op.create_check_constraint(
        "ck_installments_status_valid",
        "installments",
        "status IN ('active', 'completed', 'cancelled', 'needs_repair')",
    )
    op.create_check_constraint(
        "ck_installments_status_progress_consistent",
        "installments",
        "(status = 'active' AND installments_paid < installments_total "
        "AND next_due_date IS NOT NULL) OR "
        "(status = 'completed' AND installments_paid = installments_total "
        "AND next_due_date IS NULL) OR "
        "(status = 'cancelled' AND next_due_date IS NULL) OR "
        "(status = 'needs_repair' AND installments_paid < installments_total "
        "AND next_due_date IS NOT NULL)",
    )
    op.create_check_constraint(
        "ck_installments_amount_basis_valid",
        "installments",
        "amount_basis IN ('repayment_total', 'repayment_per_period', "
        "'principal_total', 'principal_per_period', 'legacy_unclassified')",
    )
    op.create_check_constraint(
        "ck_installments_fee_basis_valid",
        "installments",
        "fee_basis IN ('none', 'total', 'per_period', 'legacy_unclassified')",
    )
    op.create_check_constraint(
        "ck_installments_origin_valid",
        "installments",
        "origin IN ('manual', 'conversation', 'statement_conversion', "
        "'onboarding', 'csv_import', 'legacy_import')",
    )
    op.create_check_constraint(
        "ck_installments_progress_basis_valid",
        "installments",
        "progress_basis IN ('posted_transactions', 'historical_reported')",
    )
    op.create_check_constraint(
        "ck_installments_contract_version_valid",
        "installments",
        "contract_version >= 2",
    )
    op.create_check_constraint(
        "ck_installments_idempotency_key_not_blank",
        "installments",
        "idempotency_key IS NULL OR btrim(idempotency_key) <> ''",
    )

    op.create_table(
        "installment_payment_requests",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("ledger_id", sa.UUID(), nullable=False),
        sa.Column("installment_id", sa.UUID(), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("payment_number", sa.Integer(), nullable=False),
        sa.Column("payment_date", sa.Date(), nullable=False),
        sa.Column("transaction_id", sa.UUID(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "payment_number > 0 AND btrim(idempotency_key) <> ''",
            name="ck_installment_payment_requests_valid",
        ),
        sa.ForeignKeyConstraint(
            ["installment_id"],
            ["installments.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["transactions.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "ledger_id",
            "idempotency_key",
            name="uq_installment_payment_requests_ledger_key",
        ),
        sa.UniqueConstraint(
            "installment_id",
            "payment_number",
            name="uq_installment_payment_requests_plan_number",
        ),
    )
    op.create_index(
        "ix_installment_payment_requests_ledger_id",
        "installment_payment_requests",
        ["ledger_id"],
    )
    op.create_index(
        "ix_installment_payment_requests_installment_id",
        "installment_payment_requests",
        ["installment_id"],
    )
    op.execute(
        """
        WITH eligible_payment AS MATERIALIZED (
          SELECT
            transaction.id AS transaction_id,
            transaction.ledger_id,
            installment.id AS installment_id,
            split_part(transaction.external_ref, ':', 3) AS payment_number_text,
            transaction.date AS payment_date,
            transaction.created_at,
            installment.installments_paid
          FROM installments AS installment
          JOIN transactions AS transaction
            ON transaction.ledger_id = installment.ledger_id
           AND transaction.source_type = 'installment'
           AND transaction.source_id = installment.id::text
          WHERE transaction.external_ref ~ (
            '^installment:' || installment.id::text || ':[0-9]+$'
          )
        )
        INSERT INTO installment_payment_requests (
          id,
          ledger_id,
          installment_id,
          idempotency_key,
          payment_number,
          payment_date,
          transaction_id,
          created_at
        )
        SELECT
          transaction_id,
          ledger_id,
          installment_id,
          'migrated:installment:' || installment_id::text || ':'
            || payment_number_text,
          payment_number_text::integer,
          payment_date,
          transaction_id,
          created_at
        FROM eligible_payment
        WHERE payment_number_text::integer BETWEEN 1 AND installments_paid
        ON CONFLICT DO NOTHING
        """
    )
    op.execute(
        """
        UPDATE installments AS installment
        SET progress_basis = 'posted_transactions'
        WHERE installment.installments_paid = 0
           OR (
             SELECT count(*)
             FROM installment_payment_requests AS request
             WHERE request.installment_id = installment.id
               AND request.payment_number <= installment.installments_paid
           ) = installment.installments_paid
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_installment_payment_requests_installment_id",
        table_name="installment_payment_requests",
    )
    op.drop_index(
        "ix_installment_payment_requests_ledger_id",
        table_name="installment_payment_requests",
    )
    op.drop_table("installment_payment_requests")

    for constraint in (
        "ck_installments_idempotency_key_not_blank",
        "ck_installments_contract_version_valid",
        "ck_installments_progress_basis_valid",
        "ck_installments_origin_valid",
        "ck_installments_fee_basis_valid",
        "ck_installments_amount_basis_valid",
        "ck_installments_status_progress_consistent",
        "ck_installments_status_valid",
        "ck_installments_contract_total",
        "ck_installments_amounts_valid",
    ):
        op.drop_constraint(constraint, "installments", type_="check")

    op.execute(
        """
        UPDATE installments
        SET status = 'cancelled', next_due_date = NULL
        WHERE status = 'needs_repair'
        """
    )
    op.create_check_constraint(
        "ck_installments_amounts_valid",
        "installments",
        "total_amount > 0 AND original_amount > 0 "
        "AND installment_amount > 0 AND COALESCE(fee_total, 0) >= 0 "
        "AND COALESCE(fee_per_period, 0) >= 0",
    )
    op.create_check_constraint(
        "ck_installments_contract_total",
        "installments",
        "total_amount = original_amount + COALESCE(fee_total, 0)",
    )
    op.create_check_constraint(
        "ck_installments_status_valid",
        "installments",
        "status IN ('active', 'completed', 'cancelled')",
    )
    op.create_check_constraint(
        "ck_installments_status_progress_consistent",
        "installments",
        "(status = 'active' AND installments_paid < installments_total "
        "AND next_due_date IS NOT NULL) OR "
        "(status = 'completed' AND installments_paid = installments_total "
        "AND next_due_date IS NULL) OR "
        "(status = 'cancelled' AND next_due_date IS NULL)",
    )
    op.drop_index("ux_installments_ledger_idempotency", table_name="installments")
    op.drop_column("installments", "progress_basis")
    op.drop_column("installments", "origin_metadata")
    op.drop_column("installments", "origin")
    op.drop_column("installments", "repair_reason")
    op.drop_column("installments", "contract_version")
    op.drop_column("installments", "fee_amount")
    op.drop_column("installments", "fee_basis")
    op.drop_column("installments", "input_amount")
    op.drop_column("installments", "amount_basis")
    op.alter_column(
        "installments",
        "idempotency_key",
        new_column_name="onboarding_idempotency_key",
        existing_type=sa.String(length=255),
        existing_nullable=True,
    )
    op.create_index(
        "ux_installments_ledger_onboarding_idempotency",
        "installments",
        ["ledger_id", "onboarding_idempotency_key"],
        unique=True,
        postgresql_where=sa.text("onboarding_idempotency_key IS NOT NULL"),
    )
