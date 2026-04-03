from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.application.services.recurring_journal import build_installment_charge_payload
from vestry.ledger.models import AccountModel, CategoryModel, JournalEntryModel, TransactionModel


def _load_migration_module():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "alembic/versions/20260320_0006_add_transaction_and_installment_exclusion_flags.py"
    )
    spec = importlib.util.spec_from_file_location(
        "migration_20260320_0006_add_transaction_and_installment_exclusion_flags",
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

    def add_column(self, table_name: str, column) -> None:
        self.calls.append(("add_column", table_name, column.name))


class _Inspector:
    def __init__(self, *, columns: dict[str, set[str]]) -> None:
        self._columns = columns

    def get_columns(self, table_name: str, schema: str | None = None) -> list[dict[str, str]]:
        del schema
        return [{"name": column} for column in sorted(self._columns.get(table_name, set()))]


class _DummySession:
    def __init__(self) -> None:
        self._source_account = SimpleNamespace(name="汇财金卡(7486)")

    async def get(self, model, _key):
        if model is AccountModel:
            return self._source_account
        if model in {CategoryModel, JournalEntryModel}:
            return None
        return None

    async def scalar(self, _stmt):
        return None


@pytest.mark.asyncio
async def test_transaction_write_service_round_trips_exclusion_flags() -> None:
    service = TransactionWriteService()
    tx_row = TransactionModel(
        id=uuid4(),
        ledger_id=uuid4(),
        account_id=uuid4(),
        counter_account_id=None,
        category_id=None,
        journal_entry_id=None,
        amount=100,
        currency="HKD",
        type="expense",
        date=service._to_date("2026-03-16"),
        description="Kyoto/2026",
        tags=["installment"],
        external_ref="cookie:test-row",
    )
    tx_row.exclude_from_budget = True
    tx_row.exclude_from_ei = True

    payload = await service._payload_from_existing_row(_DummySession(), tx_row)
    response = await service._build_response(_DummySession(), tx_row)

    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True
    assert response["transaction"]["exclude_from_budget"] is True
    assert response["transaction"]["exclude_from_ei"] is True


def test_build_installment_charge_payload_carries_exclusion_flags() -> None:
    payload = build_installment_charge_payload(
        installment_id="installment-1",
        name="Kyoto/2026",
        payment_number=1,
        installments_total=6,
        installment_amount=100,
        contract_currency="HKD",
        settlement_account_id="account-1",
        settlement_currency="HKD",
        posted_date=TransactionWriteService()._to_date("2026-03-16"),
        category_id="category-travel",
        exclude_from_budget=True,
        exclude_from_ei=True,
    )

    assert payload["exclude_from_budget"] is True
    assert payload["exclude_from_ei"] is True
    assert payload["category_id"] == "category-travel"


def test_exclusion_flag_migration_repairs_partial_schema() -> None:
    migration = _load_migration_module()
    recorder = _Recorder()
    inspector = _Inspector(
        columns={
            "transactions": {
                "id",
                "ledger_id",
                "account_id",
                "counter_account_id",
                "category_id",
                "journal_entry_id",
                "amount",
                "currency",
                "type",
                "date",
                "description",
                "tags",
                "external_ref",
                "created_at",
            },
            "installments": {
                "id",
                "ledger_id",
                "name",
                "total_amount",
                "original_amount",
                "currency",
                "frequency",
                "installments_total",
                "installments_paid",
                "installment_amount",
                "fee_total",
                "fee_per_period",
                "start_date",
                "next_due_date",
                "account_id",
                "category_id",
                "source_transaction_id",
                "status",
                "auto_post",
                "notes",
                "created_at",
            },
        }
    )

    migration._apply_schema_upgrade(recorder, object(), inspector=inspector)

    assert ("add_column", "transactions", "exclude_from_budget") in recorder.calls
    assert ("add_column", "transactions", "exclude_from_ei") in recorder.calls
    assert ("add_column", "installments", "exclude_from_budget") in recorder.calls
    assert ("add_column", "installments", "exclude_from_ei") in recorder.calls
