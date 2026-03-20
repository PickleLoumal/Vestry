"""Add exclusion flags for transaction and installment analytics semantics.

Revision ID: 20260320_0006
Revises: 20260317_0005
Create Date: 2026-03-20
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20260320_0006"
down_revision = "20260317_0005"
branch_labels = None
depends_on = None


def _column_names(inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def _apply_schema_upgrade(operations, bind, *, inspector=None) -> None:
    inspector = inspector or sa.inspect(bind)
    columns = {
        "transactions": _column_names(inspector, "transactions"),
        "installments": _column_names(inspector, "installments"),
    }

    def has_column(table_name: str, column_name: str) -> bool:
        return column_name in columns.get(table_name, set())

    def add_bool_column(table_name: str, column_name: str) -> None:
        if has_column(table_name, column_name):
            return
        operations.add_column(
            table_name,
            sa.Column(
                column_name,
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
            ),
        )
        columns.setdefault(table_name, set()).add(column_name)

    add_bool_column("transactions", "exclude_from_budget")
    add_bool_column("transactions", "exclude_from_ei")
    add_bool_column("installments", "exclude_from_budget")
    add_bool_column("installments", "exclude_from_ei")


def upgrade() -> None:
    bind = op.get_bind()
    _apply_schema_upgrade(op, bind)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    transaction_columns = _column_names(inspector, "transactions")
    installment_columns = _column_names(inspector, "installments")

    if "exclude_from_ei" in installment_columns:
        op.drop_column("installments", "exclude_from_ei")
    if "exclude_from_budget" in installment_columns:
        op.drop_column("installments", "exclude_from_budget")
    if "exclude_from_ei" in transaction_columns:
        op.drop_column("transactions", "exclude_from_ei")
    if "exclude_from_budget" in transaction_columns:
        op.drop_column("transactions", "exclude_from_budget")
