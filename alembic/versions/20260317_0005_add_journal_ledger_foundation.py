"""Add journal ledger foundation and unified FX tables.

Revision ID: 20260317_0005
Revises: 20260316_0004
Create Date: 2026-03-17
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import uuid

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "20260317_0005"
down_revision = "20260316_0004"
branch_labels = None
depends_on = None


def _table_names(inspector) -> set[str]:
    candidate_tables = {
        "journal_entries",
        "postings",
        "fx_execution_contexts",
        "fx_rates",
        "transactions",
        "budgets",
        "piggy_banks",
    }
    return {table_name for table_name in candidate_tables if inspector.has_table(table_name)}


def _column_names(inspector, table_name: str) -> set[str]:
    return {str(column["name"]) for column in inspector.get_columns(table_name)}


def _index_names(inspector, table_name: str) -> set[str]:
    return {str(index["name"]) for index in inspector.get_indexes(table_name)}


def _foreign_key_signatures(inspector, table_name: str) -> set[tuple[tuple[str, ...], str, tuple[str, ...]]]:
    signatures: set[tuple[tuple[str, ...], str, tuple[str, ...]]] = set()
    for foreign_key in inspector.get_foreign_keys(table_name):
        constrained_columns = tuple(str(column) for column in foreign_key.get("constrained_columns") or [])
        referred_table = str(foreign_key.get("referred_table") or "")
        referred_columns = tuple(str(column) for column in foreign_key.get("referred_columns") or [])
        signatures.add((constrained_columns, referred_table, referred_columns))
    return signatures


def _apply_schema_upgrade(operations, bind, *, inspector=None) -> None:
    inspector = inspector or sa.inspect(bind)
    tables = _table_names(inspector)
    columns = {table_name: _column_names(inspector, table_name) for table_name in tables}
    indexes = {table_name: _index_names(inspector, table_name) for table_name in tables}
    foreign_keys = {
        table_name: _foreign_key_signatures(inspector, table_name) for table_name in tables
    }

    def has_table(table_name: str) -> bool:
        return table_name in tables

    def has_column(table_name: str, column_name: str) -> bool:
        return column_name in columns.get(table_name, set())

    def has_index(table_name: str, index_name: str) -> bool:
        return index_name in indexes.get(table_name, set())

    def has_foreign_key(
        table_name: str,
        *,
        constrained_columns: tuple[str, ...],
        referred_table: str,
        referred_columns: tuple[str, ...],
    ) -> bool:
        return (
            constrained_columns,
            referred_table,
            referred_columns,
        ) in foreign_keys.get(table_name, set())

    def record_table(table_name: str, *, column_names: tuple[str, ...]) -> None:
        tables.add(table_name)
        columns[table_name] = set(column_names)
        indexes.setdefault(table_name, set())
        foreign_keys.setdefault(table_name, set())

    def record_column(table_name: str, column_name: str) -> None:
        columns.setdefault(table_name, set()).add(column_name)

    def record_index(table_name: str, index_name: str) -> None:
        indexes.setdefault(table_name, set()).add(index_name)

    def record_foreign_key(
        table_name: str,
        *,
        constrained_columns: tuple[str, ...],
        referred_table: str,
        referred_columns: tuple[str, ...],
    ) -> None:
        foreign_keys.setdefault(table_name, set()).add(
            (constrained_columns, referred_table, referred_columns)
        )

    if not has_table("journal_entries"):
        operations.create_table(
            "journal_entries",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("entry_kind", sa.String(length=32), nullable=False),
            sa.Column("occurred_at", sa.Date(), nullable=False),
            sa.Column("description", sa.Text(), nullable=False, server_default=sa.text("''")),
            sa.Column("primary_category_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("source_type", sa.String(length=64), nullable=True),
            sa.Column("source_id", sa.String(length=255), nullable=True),
            sa.Column("external_ref", sa.String(length=255), nullable=True),
            sa.Column("status", sa.String(length=32), nullable=False, server_default="posted"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["primary_category_id"], ["categories.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        record_table(
            "journal_entries",
            column_names=(
                "id",
                "ledger_id",
                "entry_kind",
                "occurred_at",
                "description",
                "primary_category_id",
                "source_type",
                "source_id",
                "external_ref",
                "status",
                "created_at",
            ),
        )
    for index_name, column_names in (
        ("ix_journal_entries_ledger_id", ["ledger_id"]),
        ("ix_journal_entries_entry_kind", ["entry_kind"]),
        ("ix_journal_entries_occurred_at", ["occurred_at"]),
        ("ix_journal_entries_primary_category_id", ["primary_category_id"]),
        ("ix_journal_entries_external_ref", ["external_ref"]),
    ):
        if not has_index("journal_entries", index_name):
            operations.create_index(index_name, "journal_entries", column_names, unique=False)
            record_index("journal_entries", index_name)

    if not has_table("postings"):
        operations.create_table(
            "postings",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("journal_entry_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("posting_role", sa.String(length=32), nullable=False),
            sa.Column("amount_signed", sa.Numeric(precision=18, scale=2), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False),
            sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.ForeignKeyConstraint(["journal_entry_id"], ["journal_entries.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["category_id"], ["categories.id"], ondelete="SET NULL"),
            sa.PrimaryKeyConstraint("id"),
        )
        record_table(
            "postings",
            column_names=(
                "id",
                "journal_entry_id",
                "account_id",
                "posting_role",
                "amount_signed",
                "currency",
                "category_id",
                "created_at",
            ),
        )
    for index_name, column_names in (
        ("ix_postings_journal_entry_id", ["journal_entry_id"]),
        ("ix_postings_account_id", ["account_id"]),
        ("ix_postings_category_id", ["category_id"]),
    ):
        if not has_index("postings", index_name):
            operations.create_index(index_name, "postings", column_names, unique=False)
            record_index("postings", index_name)

    if not has_table("fx_execution_contexts"):
        operations.create_table(
            "fx_execution_contexts",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("journal_entry_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("original_amount", sa.Numeric(precision=18, scale=6), nullable=False),
            sa.Column("original_currency", sa.String(length=3), nullable=False),
            sa.Column("settled_amount", sa.Numeric(precision=18, scale=6), nullable=False),
            sa.Column("settled_currency", sa.String(length=3), nullable=False),
            sa.Column("executed_rate", sa.Numeric(precision=18, scale=10), nullable=False),
            sa.Column("rate_direction", sa.String(length=32), nullable=False, server_default="settled_per_original"),
            sa.Column("fee_amount", sa.Numeric(precision=18, scale=6), nullable=True),
            sa.Column("fee_currency", sa.String(length=3), nullable=True),
            sa.Column("source", sa.String(length=64), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.ForeignKeyConstraint(["journal_entry_id"], ["journal_entries.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("journal_entry_id"),
        )
        record_table(
            "fx_execution_contexts",
            column_names=(
                "id",
                "journal_entry_id",
                "original_amount",
                "original_currency",
                "settled_amount",
                "settled_currency",
                "executed_rate",
                "rate_direction",
                "fee_amount",
                "fee_currency",
                "source",
                "created_at",
            ),
        )
    if not has_index("fx_execution_contexts", "ix_fx_execution_contexts_journal_entry_id"):
        operations.create_index(
            "ix_fx_execution_contexts_journal_entry_id",
            "fx_execution_contexts",
            ["journal_entry_id"],
            unique=True,
        )
        record_index("fx_execution_contexts", "ix_fx_execution_contexts_journal_entry_id")

    if not has_table("fx_rates"):
        operations.create_table(
            "fx_rates",
            sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("ledger_id", postgresql.UUID(as_uuid=True), nullable=False),
            sa.Column("base_currency", sa.String(length=3), nullable=False),
            sa.Column("quote_currency", sa.String(length=3), nullable=False),
            sa.Column("rate", sa.Numeric(precision=18, scale=10), nullable=False),
            sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
            sa.Column("source", sa.String(length=64), nullable=False, server_default="seed"),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
            sa.ForeignKeyConstraint(["ledger_id"], ["ledgers.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        record_table(
            "fx_rates",
            column_names=(
                "id",
                "ledger_id",
                "base_currency",
                "quote_currency",
                "rate",
                "as_of",
                "source",
                "created_at",
            ),
        )
    for index_name, column_names in (
        ("ix_fx_rates_ledger_id", ["ledger_id"]),
        ("ix_fx_rates_base_currency", ["base_currency"]),
        ("ix_fx_rates_quote_currency", ["quote_currency"]),
        ("ix_fx_rates_as_of", ["as_of"]),
    ):
        if not has_index("fx_rates", index_name):
            operations.create_index(index_name, "fx_rates", column_names, unique=False)
            record_index("fx_rates", index_name)

    if not has_column("transactions", "journal_entry_id"):
        operations.add_column(
            "transactions",
            sa.Column("journal_entry_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        record_column("transactions", "journal_entry_id")
    if not has_foreign_key(
        "transactions",
        constrained_columns=("journal_entry_id",),
        referred_table="journal_entries",
        referred_columns=("id",),
    ):
        operations.create_foreign_key(
            "fk_transactions_journal_entry_id_journal_entries",
            "transactions",
            "journal_entries",
            ["journal_entry_id"],
            ["id"],
            ondelete="SET NULL",
        )
        record_foreign_key(
            "transactions",
            constrained_columns=("journal_entry_id",),
            referred_table="journal_entries",
            referred_columns=("id",),
        )
    if not has_index("transactions", "ix_transactions_journal_entry_id"):
        operations.create_index(
            "ix_transactions_journal_entry_id",
            "transactions",
            ["journal_entry_id"],
            unique=False,
        )
        record_index("transactions", "ix_transactions_journal_entry_id")

    budget_columns = (
        (
            "budget_amount_original",
            sa.Column(
                "budget_amount_original",
                sa.Numeric(precision=18, scale=2),
                nullable=False,
                server_default=sa.text("0"),
            ),
        ),
        (
            "budget_currency_original",
            sa.Column(
                "budget_currency_original",
                sa.String(length=3),
                nullable=False,
                server_default="HKD",
            ),
        ),
        (
            "comparison_amount_base",
            sa.Column(
                "comparison_amount_base",
                sa.Numeric(precision=18, scale=2),
                nullable=False,
                server_default=sa.text("0"),
            ),
        ),
        (
            "comparison_currency",
            sa.Column(
                "comparison_currency",
                sa.String(length=3),
                nullable=False,
                server_default="HKD",
            ),
        ),
        (
            "comparison_fx_rate_id",
            sa.Column("comparison_fx_rate_id", postgresql.UUID(as_uuid=True), nullable=True),
        ),
        (
            "comparison_policy",
            sa.Column(
                "comparison_policy",
                sa.String(length=32),
                nullable=False,
                server_default="fixed_at_create",
            ),
        ),
    )
    for column_name, column in budget_columns:
        if not has_column("budgets", column_name):
            operations.add_column("budgets", column)
            record_column("budgets", column_name)
    if not has_foreign_key(
        "budgets",
        constrained_columns=("comparison_fx_rate_id",),
        referred_table="fx_rates",
        referred_columns=("id",),
    ):
        operations.create_foreign_key(
            "fk_budgets_comparison_fx_rate_id_fx_rates",
            "budgets",
            "fx_rates",
            ["comparison_fx_rate_id"],
            ["id"],
            ondelete="SET NULL",
        )
        record_foreign_key(
            "budgets",
            constrained_columns=("comparison_fx_rate_id",),
            referred_table="fx_rates",
            referred_columns=("id",),
        )
    if not has_index("budgets", "ix_budgets_comparison_fx_rate_id"):
        operations.create_index(
            "ix_budgets_comparison_fx_rate_id",
            "budgets",
            ["comparison_fx_rate_id"],
            unique=False,
        )
        record_index("budgets", "ix_budgets_comparison_fx_rate_id")

    if not has_column("piggy_banks", "target_currency"):
        operations.add_column(
            "piggy_banks",
            sa.Column(
                "target_currency",
                sa.String(length=3),
                nullable=False,
                server_default="HKD",
            ),
        )
        record_column("piggy_banks", "target_currency")


def upgrade() -> None:
    bind = op.get_bind()
    _apply_schema_upgrade(op, bind)
    _seed_initial_fx_rates(bind)
    bind.execute(
        sa.text(
            """
            UPDATE budgets
            SET
                budget_amount_original = amount,
                budget_currency_original = currency,
                comparison_currency = (
                    SELECT ledgers.base_currency
                    FROM ledgers
                    WHERE ledgers.id = budgets.ledger_id
                )
            """
        )
    )
    _backfill_budget_comparison_amounts(bind)
    bind.execute(
        sa.text(
            """
            UPDATE piggy_banks
            SET target_currency = currency
            """
        )
    )

def _seed_initial_fx_rates(bind) -> None:
    ledger_rows = bind.execute(sa.text("SELECT id FROM ledgers")).mappings().all()
    if not ledger_rows:
        return

    seeded_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
    pairs = [
        ("HKD", "HKD", 1.0),
        ("USD", "HKD", 7.8),
        ("HKD", "USD", 1 / 7.8),
        ("JPY", "HKD", 0.051),
        ("HKD", "JPY", 1 / 0.051),
        ("CNY", "HKD", 1.08),
        ("HKD", "CNY", 1 / 1.08),
        ("EUR", "HKD", 8.5),
        ("HKD", "EUR", 1 / 8.5),
        ("GBP", "HKD", 9.8),
        ("HKD", "GBP", 1 / 9.8),
    ]

    for ledger_row in ledger_rows:
        ledger_id = ledger_row["id"]
        existing = bind.execute(
            sa.text("SELECT COUNT(*) FROM fx_rates WHERE ledger_id = :ledger_id"),
            {"ledger_id": ledger_id},
        ).scalar_one()
        if int(existing or 0) > 0:
            continue

        for base_currency, quote_currency, rate in pairs:
            bind.execute(
                sa.text(
                    """
                    INSERT INTO fx_rates (
                        id,
                        ledger_id,
                        base_currency,
                        quote_currency,
                        rate,
                        as_of,
                        source
                    )
                    VALUES (
                        :id,
                        :ledger_id,
                        :base_currency,
                        :quote_currency,
                        :rate,
                        :as_of,
                        :source
                    )
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "ledger_id": ledger_id,
                    "base_currency": base_currency,
                    "quote_currency": quote_currency,
                    "rate": rate,
                    "as_of": seeded_at,
                    "source": "seed.default_rates",
                },
            )


def _backfill_budget_comparison_amounts(bind) -> None:
    budget_rows = bind.execute(
        sa.text(
            """
            SELECT
                budgets.id,
                budgets.ledger_id,
                budgets.amount,
                budgets.currency,
                ledgers.base_currency
            FROM budgets
            JOIN ledgers ON ledgers.id = budgets.ledger_id
            """
        )
    ).mappings().all()
    if not budget_rows:
        return

    rate_rows = bind.execute(
        sa.text(
            """
            SELECT ledger_id, base_currency, quote_currency, rate
            FROM fx_rates
            """
        )
    ).mappings().all()
    snapshots: dict[object, dict[tuple[str, str], Decimal]] = {}
    for row in rate_rows:
        snapshots.setdefault(row["ledger_id"], {})[
            (str(row["base_currency"]).upper(), str(row["quote_currency"]).upper())
        ] = Decimal(str(row["rate"]))

    for row in budget_rows:
        amount = Decimal(str(row["amount"]))
        currency = str(row["currency"]).upper()
        base_currency = str(row["base_currency"]).upper()
        if currency == base_currency:
            comparison_amount = amount
        else:
            comparison_amount = (
                amount
                * _resolve_rate_from_snapshot(
                    from_currency=currency,
                    to_currency=base_currency,
                    ledger_base_currency=base_currency,
                    rate_snapshot=snapshots.get(row["ledger_id"], {}),
                )
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        bind.execute(
            sa.text(
                """
                UPDATE budgets
                SET comparison_amount_base = :comparison_amount_base
                WHERE id = :budget_id
                """
            ),
            {
                "budget_id": row["id"],
                "comparison_amount_base": comparison_amount,
            },
        )


def _resolve_rate_from_snapshot(
    *,
    from_currency: str,
    to_currency: str,
    ledger_base_currency: str,
    rate_snapshot: dict[tuple[str, str], Decimal],
) -> Decimal:
    return _resolve_rate(
        from_currency=from_currency.upper(),
        to_currency=to_currency.upper(),
        ledger_base_currency=ledger_base_currency.upper(),
        rate_snapshot=rate_snapshot,
        visited=set(),
        allow_alternatives=True,
    )


def _resolve_rate(
    *,
    from_currency: str,
    to_currency: str,
    ledger_base_currency: str,
    rate_snapshot: dict[tuple[str, str], Decimal],
    visited: set[str],
    allow_alternatives: bool,
) -> Decimal:
    if from_currency == to_currency:
        return Decimal("1")

    direct = rate_snapshot.get((from_currency, to_currency))
    if direct is not None:
        return direct

    inverse = rate_snapshot.get((to_currency, from_currency))
    if inverse is not None:
        return (Decimal("1") / inverse).quantize(
            Decimal("0.0000000001"),
            rounding=ROUND_HALF_UP,
        )

    candidates: list[str] = []
    if ledger_base_currency not in {from_currency, to_currency}:
        candidates.append(ledger_base_currency)
    if allow_alternatives:
        all_currencies = {
            currency
            for pair in rate_snapshot.keys()
            for currency in pair
            if currency not in {from_currency, to_currency, ledger_base_currency}
        }
        candidates.extend(sorted(all_currencies))

    next_visited = set(visited)
    next_visited.add(from_currency)
    for intermediary in candidates:
        if intermediary in next_visited:
            continue
        try:
            left = _resolve_rate(
                from_currency=from_currency,
                to_currency=intermediary,
                ledger_base_currency=ledger_base_currency,
                rate_snapshot=rate_snapshot,
                visited=next_visited,
                allow_alternatives=False,
            )
            right = _resolve_rate(
                from_currency=intermediary,
                to_currency=to_currency,
                ledger_base_currency=ledger_base_currency,
                rate_snapshot=rate_snapshot,
                visited=next_visited | {intermediary},
                allow_alternatives=False,
            )
            return (left * right).quantize(
                Decimal("0.0000000001"),
                rounding=ROUND_HALF_UP,
            )
        except ValueError:
            continue

    raise ValueError(f"Missing FX rate for migrated budget {from_currency}/{to_currency}")


def downgrade() -> None:
    op.drop_column("piggy_banks", "target_currency")

    op.drop_index("ix_budgets_comparison_fx_rate_id", table_name="budgets")
    op.drop_constraint(
        "fk_budgets_comparison_fx_rate_id_fx_rates",
        "budgets",
        type_="foreignkey",
    )
    op.drop_column("budgets", "comparison_policy")
    op.drop_column("budgets", "comparison_fx_rate_id")
    op.drop_column("budgets", "comparison_currency")
    op.drop_column("budgets", "comparison_amount_base")
    op.drop_column("budgets", "budget_currency_original")
    op.drop_column("budgets", "budget_amount_original")

    op.drop_index("ix_transactions_journal_entry_id", table_name="transactions")
    op.drop_constraint(
        "fk_transactions_journal_entry_id_journal_entries",
        "transactions",
        type_="foreignkey",
    )
    op.drop_column("transactions", "journal_entry_id")

    op.drop_index("ix_fx_rates_as_of", table_name="fx_rates")
    op.drop_index("ix_fx_rates_quote_currency", table_name="fx_rates")
    op.drop_index("ix_fx_rates_base_currency", table_name="fx_rates")
    op.drop_index("ix_fx_rates_ledger_id", table_name="fx_rates")
    op.drop_table("fx_rates")

    op.drop_index(
        "ix_fx_execution_contexts_journal_entry_id",
        table_name="fx_execution_contexts",
    )
    op.drop_table("fx_execution_contexts")

    op.drop_index("ix_postings_category_id", table_name="postings")
    op.drop_index("ix_postings_account_id", table_name="postings")
    op.drop_index("ix_postings_journal_entry_id", table_name="postings")
    op.drop_table("postings")

    op.drop_index("ix_journal_entries_external_ref", table_name="journal_entries")
    op.drop_index("ix_journal_entries_primary_category_id", table_name="journal_entries")
    op.drop_index("ix_journal_entries_occurred_at", table_name="journal_entries")
    op.drop_index("ix_journal_entries_entry_kind", table_name="journal_entries")
    op.drop_index("ix_journal_entries_ledger_id", table_name="journal_entries")
    op.drop_table("journal_entries")
