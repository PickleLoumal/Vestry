from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import AccountModel, InstallmentModel
from vestry.ledger.repositories.installment import LedgerInstallmentRepository


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return self._rows


class _ExecuteRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def scalars(self) -> _ScalarRows:
        return _ScalarRows(self._rows)


class _InstallmentSession:
    def __init__(
        self,
        *,
        installment: SimpleNamespace,
        account: SimpleNamespace,
    ) -> None:
        self._installment = installment
        self._account = account
        self.flushed = False

    async def execute(self, _stmt: object) -> _ExecuteRows:
        return _ExecuteRows([self._installment])

    async def get(self, model: object, key: object) -> SimpleNamespace | None:
        if model is InstallmentModel and key == self._installment.id:
            return self._installment
        if model is AccountModel and key == self._account.id:
            return self._account
        return None

    async def flush(self) -> None:
        self.flushed = True


class _InstallmentCreateSession:
    def __init__(self, *, account: SimpleNamespace, installment_id) -> None:
        self._account = account
        self._installment_id = installment_id
        self.added: list[object] = []
        self.flushed = False

    def add(self, row: object) -> None:
        self.added.append(row)

    async def get(self, model: object, key: object) -> SimpleNamespace | None:
        if model is AccountModel and key == self._account.id:
            return self._account
        return None

    async def flush(self) -> None:
        self.flushed = True
        for row in self.added:
            if isinstance(row, InstallmentModel) and row.id is None:
                row.id = self._installment_id


class _CapturingWriteService:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []

    async def create_transaction(self, payload: dict[str, object], **_kwargs: object):
        self.payloads.append(payload)
        return {"transaction": {"id": "txn-installment"}}


def _installment_row(*, ledger_id, installment_id, account_id) -> SimpleNamespace:
    return SimpleNamespace(
        id=installment_id,
        ledger_id=ledger_id,
        name="Pluse HKD",
        total_amount=Decimal("2963.80"),
        original_amount=None,
        currency="HKD",
        frequency="monthly",
        installments_total=6,
        installments_paid=0,
        installment_amount=Decimal("502.27"),
        fee_total=Decimal("49.79"),
        fee_per_period=Decimal("8.30"),
        start_date=date(2026, 6, 18),
        next_due_date=date(2026, 6, 18),
        account_id=account_id,
        category_id=None,
        source_transaction_id=None,
        tags=[],
        status="active",
        auto_post=True,
        exclude_from_budget=True,
        exclude_from_ei=True,
        notes=None,
        created_at=datetime(2026, 6, 18, tzinfo=timezone.utc),
    )


@pytest.mark.asyncio
async def test_installment_pay_does_not_post_contract_fee_as_fx_fee(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    installment_id = uuid4()
    account_id = uuid4()
    row = _installment_row(
        ledger_id=ledger_id,
        installment_id=installment_id,
        account_id=account_id,
    )
    account = SimpleNamespace(id=account_id, ledger_id=ledger_id, currency="HKD")
    session = _InstallmentSession(installment=row, account=account)
    write_service = _CapturingWriteService()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_write_service", lambda: write_service)

    result = await repo.pay(str(installment_id), payment_date=date(2026, 6, 18))

    assert result is not None
    assert session.flushed is True
    assert write_service.payloads[0]["entry_kind"] == "installment_charge"
    assert write_service.payloads[0]["amount"] == Decimal("502.27")
    assert "fx_fee_amount" not in write_service.payloads[0]
    assert "fx_fee_currency" not in write_service.payloads[0]


@pytest.mark.asyncio
async def test_installment_create_posts_same_card_income_adjustment_excluded_from_ei(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    installment_id = uuid4()
    account_id = uuid4()
    account = SimpleNamespace(id=account_id, ledger_id=ledger_id, currency="HKD")
    session = _InstallmentCreateSession(
        account=account,
        installment_id=installment_id,
    )
    write_service = _CapturingWriteService()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_write_service", lambda: write_service)

    result = await repo.create(
        name="Pluse HKD",
        total_amount=Decimal("2963.80"),
        currency="HKD",
        frequency="monthly",
        installments_total=6,
        installment_amount=Decimal("502.27"),
        start_date=date(2026, 6, 18),
        next_due_date=date(2026, 7, 18),
        account_id=str(account_id),
        category_id=None,
        fee_total=Decimal("49.79"),
        fee_per_period=Decimal("8.30"),
        tags=["Fixed Expenses"],
        auto_post=True,
        exclude_from_budget=True,
        exclude_from_ei=True,
    )

    assert result["adjustment_transaction_id"] == "txn-installment"
    assert write_service.payloads == [
        {
            "type": "income",
            "amount": Decimal("2963.80"),
            "currency": "HKD",
            "entry_kind": "income",
            "description": "Installment adjustment: Pluse HKD",
            "date": "2026-06-18",
            "transaction_date": "2026-06-18",
            "source_account_id": str(account_id),
            "source_type": "installment",
            "source_id": str(installment_id),
            "external_ref": (
                f"installment_creation_adjustment:{installment_id}:2026-06-18"
            ),
            "exclude_from_budget": True,
            "exclude_from_ei": True,
            "tags": [],
        }
    ]


@pytest.mark.asyncio
async def test_installment_auto_post_does_not_post_contract_fee_as_fx_fee(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    installment_id = uuid4()
    account_id = uuid4()
    row = _installment_row(
        ledger_id=ledger_id,
        installment_id=installment_id,
        account_id=account_id,
    )
    account = SimpleNamespace(id=account_id, ledger_id=ledger_id, currency="HKD")
    session = _InstallmentSession(installment=row, account=account)
    write_service = _CapturingWriteService()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_write_service", lambda: write_service)

    result = await repo.run_auto_post(as_of=date(2026, 6, 18))

    assert result["posted_count"] == 1
    assert write_service.payloads[0]["entry_kind"] == "installment_charge"
    assert write_service.payloads[0]["amount"] == Decimal("502.27")
    assert "fx_fee_amount" not in write_service.payloads[0]
    assert "fx_fee_currency" not in write_service.payloads[0]
