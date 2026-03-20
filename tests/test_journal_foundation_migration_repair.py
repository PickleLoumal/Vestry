from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_migration_module():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/20260317_0005_add_journal_ledger_foundation.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_20260317_0005_add_journal_ledger_foundation",
        migration_path,
    )
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple] = []

    def create_table(self, table_name: str, *_args, **_kwargs) -> None:
        self.calls.append(("create_table", table_name))

    def create_index(
        self,
        name: str,
        table_name: str,
        columns: list[str],
        unique: bool = False,
        **_kwargs,
    ) -> None:
        self.calls.append(("create_index", name, table_name, tuple(columns), unique))

    def add_column(self, table_name: str, column) -> None:
        self.calls.append(("add_column", table_name, column.name))

    def create_foreign_key(
        self,
        name: str,
        source_table: str,
        referent_table: str,
        local_cols: list[str],
        remote_cols: list[str],
        **kwargs,
    ) -> None:
        self.calls.append(
            (
                "create_foreign_key",
                name,
                source_table,
                referent_table,
                tuple(local_cols),
                tuple(remote_cols),
                kwargs.get("ondelete"),
            )
        )


class _Inspector:
    def __init__(
        self,
        *,
        tables: set[str],
        columns: dict[str, set[str]],
        indexes: dict[str, set[str]] | None = None,
        foreign_keys: dict[str, list[dict[str, object]]] | None = None,
        unique_constraints: dict[str, list[dict[str, object]]] | None = None,
    ) -> None:
        self._tables = tables
        self._columns = columns
        self._indexes = indexes or {}
        self._foreign_keys = foreign_keys or {}
        self._unique_constraints = unique_constraints or {}

    def has_table(self, table_name: str, schema: str | None = None) -> bool:
        del schema
        return table_name in self._tables

    def get_columns(self, table_name: str, schema: str | None = None) -> list[dict[str, str]]:
        del schema
        return [{"name": column} for column in sorted(self._columns.get(table_name, set()))]

    def get_indexes(self, table_name: str, schema: str | None = None) -> list[dict[str, object]]:
        del schema
        return [
            {"name": index_name, "column_names": []}
            for index_name in sorted(self._indexes.get(table_name, set()))
        ]

    def get_foreign_keys(
        self, table_name: str, schema: str | None = None
    ) -> list[dict[str, object]]:
        del schema
        return list(self._foreign_keys.get(table_name, []))

    def get_unique_constraints(
        self, table_name: str, schema: str | None = None
    ) -> list[dict[str, object]]:
        del schema
        return list(self._unique_constraints.get(table_name, []))


def test_upgrade_repairs_partial_schema_without_recreating_existing_journal_tables():
    migration = _load_migration_module()
    recorder = _Recorder()
    inspector = _Inspector(
        tables={
            "transactions",
            "budgets",
            "piggy_banks",
            "journal_entries",
            "postings",
            "fx_execution_contexts",
            "fx_rates",
        },
        columns={
            "transactions": {
                "id",
                "ledger_id",
                "account_id",
                "counter_account_id",
                "category_id",
                "amount",
                "currency",
                "type",
                "date",
                "description",
                "tags",
                "external_ref",
                "created_at",
            },
            "budgets": {"id", "ledger_id", "amount", "currency"},
            "piggy_banks": {"id", "ledger_id", "currency"},
            "journal_entries": {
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
            },
            "postings": {
                "id",
                "journal_entry_id",
                "account_id",
                "posting_role",
                "amount_signed",
                "currency",
                "category_id",
                "created_at",
            },
            "fx_execution_contexts": {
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
            },
            "fx_rates": {
                "id",
                "ledger_id",
                "base_currency",
                "quote_currency",
                "rate",
                "as_of",
                "source",
                "created_at",
            },
        },
        indexes={
            "journal_entries": {
                "ix_journal_entries_ledger_id",
                "ix_journal_entries_entry_kind",
                "ix_journal_entries_occurred_at",
                "ix_journal_entries_primary_category_id",
                "ix_journal_entries_external_ref",
            },
            "postings": {
                "ix_postings_journal_entry_id",
                "ix_postings_account_id",
                "ix_postings_category_id",
            },
            "fx_execution_contexts": {"ix_fx_execution_contexts_journal_entry_id"},
            "fx_rates": {
                "ix_fx_rates_ledger_id",
                "ix_fx_rates_base_currency",
                "ix_fx_rates_quote_currency",
                "ix_fx_rates_as_of",
            },
        },
        unique_constraints={
            "fx_execution_contexts": [
                {
                    "name": "uq_fx_execution_contexts_journal_entry_id",
                    "column_names": ["journal_entry_id"],
                }
            ]
        },
    )

    migration._apply_schema_upgrade(recorder, object(), inspector=inspector)

    assert ("create_table", "journal_entries") not in recorder.calls
    assert ("create_table", "postings") not in recorder.calls
    assert ("create_table", "fx_execution_contexts") not in recorder.calls
    assert ("create_table", "fx_rates") not in recorder.calls
    assert ("add_column", "transactions", "journal_entry_id") in recorder.calls
    assert ("add_column", "budgets", "budget_amount_original") in recorder.calls
    assert ("add_column", "budgets", "comparison_currency") in recorder.calls
    assert ("add_column", "piggy_banks", "target_currency") in recorder.calls
    assert (
        "create_foreign_key",
        "fk_transactions_journal_entry_id_journal_entries",
        "transactions",
        "journal_entries",
        ("journal_entry_id",),
        ("id",),
        "SET NULL",
    ) in recorder.calls
    assert (
        "create_index",
        "ix_transactions_journal_entry_id",
        "transactions",
        ("journal_entry_id",),
        False,
    ) in recorder.calls
