"""Reconcile legacy installment basis from posted payment evidence.

Revision ID: 20260726_0071
Revises: 20260726_0070
Create Date: 2026-07-26
"""

from __future__ import annotations

from alembic import op

revision = "20260726_0071"
down_revision = "20260726_0070"
branch_labels = None
depends_on = None

_MINOR_UNITS_SQL = """
CASE
  WHEN installment.currency IN (
    'BIF', 'CLP', 'DJF', 'GNF', 'ISK', 'JPY', 'KMF', 'KRW', 'PYG',
    'RWF', 'UGX', 'UYI', 'VND', 'VUV', 'XAF', 'XOF', 'XPF'
  ) THEN 0
  WHEN installment.currency IN (
    'BHD', 'IQD', 'JOD', 'KWD', 'LYD', 'OMR', 'TND'
  ) THEN 3
  WHEN installment.currency IN ('CLF', 'UYW') THEN 4
  ELSE 2
END
"""


def upgrade() -> None:
    op.execute(
        f"""
        WITH principal_basis_evidence AS MATERIALIZED (
          SELECT DISTINCT installment.id
          FROM installments AS installment
          JOIN installment_payment_requests AS request
            ON request.installment_id = installment.id
          JOIN transactions AS transaction
            ON transaction.id = request.transaction_id
           AND transaction.ledger_id = installment.ledger_id
          WHERE installment.origin = 'legacy_import'
            AND installment.amount_basis = 'repayment_total'
            AND installment.fee_basis = 'per_period'
            AND installment.input_amount > 0
            AND COALESCE(installment.fee_per_period, 0) > 0
            AND transaction.source_type = 'installment'
            AND transaction.amount = round(
              (
                installment.input_amount
                + installment.fee_per_period * installment.installments_total
              ) / installment.installments_total,
              {_MINOR_UNITS_SQL}
            )
            AND transaction.amount <> installment.installment_amount
        )
        UPDATE installments AS installment
        SET
          amount_basis = 'principal_total',
          total_amount = round(
            installment.input_amount
              + installment.fee_per_period * installment.installments_total,
            {_MINOR_UNITS_SQL}
          ),
          original_amount = installment.input_amount,
          fee_total = round(
            installment.fee_per_period * installment.installments_total,
            {_MINOR_UNITS_SQL}
          ),
          installment_amount = round(
            (
              installment.input_amount
              + installment.fee_per_period * installment.installments_total
            ) / installment.installments_total,
            {_MINOR_UNITS_SQL}
          ),
          origin_metadata = installment.origin_metadata || jsonb_build_object(
            'migration_basis_evidence',
            'posted_payment_matches_principal_plus_fee'
          )
        FROM principal_basis_evidence AS evidence
        WHERE installment.id = evidence.id
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE installments AS installment
        SET
          amount_basis = 'repayment_total',
          total_amount = installment.input_amount,
          original_amount = round(
            installment.input_amount - installment.fee_total,
            {_MINOR_UNITS_SQL}
          ),
          installment_amount = round(
            installment.input_amount / installment.installments_total,
            {_MINOR_UNITS_SQL}
          ),
          origin_metadata = installment.origin_metadata
            - 'migration_basis_evidence'
        WHERE installment.origin_metadata ->> 'migration_basis_evidence'
              = 'posted_payment_matches_principal_plus_fee'
        """
    )
