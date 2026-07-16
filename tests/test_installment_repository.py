from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.ledger.models import AccountModel, InstallmentModel, TransactionModel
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
        total_amount=Decimal("3013.59"),
        original_amount=Decimal("2963.80"),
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
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        currency="HKD",
        type="liability",
    )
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
    assert write_service.payloads[0]["amount"] == Decimal("493.97")
    assert "fx_fee_amount" not in write_service.payloads[0]
    assert "fx_fee_currency" not in write_service.payloads[0]
    assert write_service.payloads[1]["entry_kind"] == "adjustment"
    assert write_service.payloads[1]["amount"] == Decimal("8.30")
    assert write_service.payloads[1]["source_type"] == "installment_fee"


@pytest.mark.asyncio
async def test_installment_create_posts_balance_transfer_adjustment_excluded_from_ei(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    installment_id = uuid4()
    account_id = uuid4()
    contra_account_id = uuid4()
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        currency="HKD",
        type="liability",
    )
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

    async def _fake_contra_account(_session, *, user_account):
        assert user_account is account
        return SimpleNamespace(id=contra_account_id)

    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.ensure_installment_adjustment_contra_account",
        _fake_contra_account,
    )

    result = await repo.create(
        name="Pluse HKD",
        total_amount=Decimal("3013.59"),
        original_amount=Decimal("2963.80"),
        currency="HKD",
        frequency="monthly",
        installments_total=6,
        installment_amount=Decimal("502.27"),
        start_date=date(2026, 6, 18),
        next_due_date=date(2026, 6, 18),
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
            "type": "transfer",
            "amount": Decimal("2963.80"),
            "currency": "HKD",
            "entry_kind": "transfer",
            "description": "Installment adjustment: Pluse HKD",
            "date": "2026-06-18",
            "transaction_date": "2026-06-18",
            "source_account_id": str(contra_account_id),
            "destination_account_id": str(account_id),
            "source_type": "installment",
            "source_id": str(installment_id),
            "external_ref": f"installment_adjustment:{installment_id}:2026-06-18",
            "exclude_from_budget": True,
            "exclude_from_ei": True,
            "tags": [],
        }
    ]


@pytest.mark.asyncio
async def test_installment_create_rejects_a_non_liability_account(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        currency="HKD",
        type="asset",
    )
    session = _InstallmentCreateSession(
        account=account,
        installment_id=uuid4(),
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(
        ValueError,
        match="Installment account must be a liability account",
    ):
        await repo.create(
            name="Invalid installment account",
            total_amount=Decimal("1200.00"),
            original_amount=Decimal("1200.00"),
            currency="HKD",
            installments_total=12,
            installment_amount=Decimal("100.00"),
            start_date=date(2026, 6, 18),
            next_due_date=date(2026, 6, 18),
            account_id=str(account_id),
            category_id=None,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("currency", "total", "principal", "fee_total", "regular"),
    [
        ("JPY", "1001", "1000", "1", "334"),
        ("KWD", "1.001", "1.000", "0.001", "0.334"),
        ("CLF", "1.0001", "1.0000", "0.0001", "0.3334"),
    ],
)
async def test_installment_create_preserves_iso_currency_minor_units(
    monkeypatch,
    currency: str,
    total: str,
    principal: str,
    fee_total: str,
    regular: str,
) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        currency=currency,
        type="liability",
    )
    session = _InstallmentCreateSession(
        account=account,
        installment_id=uuid4(),
    )

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.create(
        name=f"{currency} plan",
        total_amount=Decimal(total),
        original_amount=Decimal(principal),
        currency=currency,
        installments_total=3,
        installment_amount=Decimal(regular),
        fee_total=Decimal(fee_total),
        start_date=date(2026, 6, 18),
        next_due_date=date(2026, 6, 18),
        account_id=str(account_id),
        category_id=None,
        create_adjustment_transaction=False,
    )

    assert Decimal(str(result["total_amount"])) == Decimal(total)
    assert Decimal(str(result["original_amount"])) == Decimal(principal)
    assert Decimal(str(result["installment_amount"])) == Decimal(regular)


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
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        currency="HKD",
        type="liability",
    )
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
    assert write_service.payloads[0]["amount"] == Decimal("493.97")
    assert "fx_fee_amount" not in write_service.payloads[0]
    assert "fx_fee_currency" not in write_service.payloads[0]
    assert write_service.payloads[1]["entry_kind"] == "adjustment"
    assert write_service.payloads[1]["amount"] == Decimal("8.30")


@pytest.mark.asyncio
async def test_installment_create_rejects_source_from_another_account(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    other_account_id = uuid4()
    source_id = uuid4()
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        currency="HKD",
        type="liability",
    )
    source = SimpleNamespace(
        id=source_id,
        ledger_id=ledger_id,
        account_id=other_account_id,
        currency="HKD",
        amount=Decimal("3000.00"),
        type="expense",
    )

    class _Session:
        async def get(self, model: object, key: object):
            if model is AccountModel and key == account_id:
                return account
            if model is TransactionModel and key == source_id:
                return source
            return None

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(
        ValueError,
        match="Source transaction must belong to the installment account",
    ):
        await repo.create(
            name="Card purchase conversion",
            total_amount=Decimal("3099.00"),
            original_amount=Decimal("3000.00"),
            currency="HKD",
            installments_total=3,
            installment_amount=Decimal("1033.00"),
            fee_total=Decimal("99.00"),
            start_date=date(2026, 8, 31),
            next_due_date=date(2026, 8, 31),
            account_id=str(account_id),
            category_id=None,
            source_transaction_id=str(source_id),
        )


@pytest.mark.asyncio
async def test_auto_post_catches_up_every_due_period_in_schedule_order(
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

    result = await repo.run_auto_post(as_of=date(2026, 8, 18))

    assert result["posted_count"] == 3
    assert [item["payment_number"] for item in result["posted"]] == [1, 2, 3]
    assert [item["posted_date"] for item in result["posted"]] == [
        "2026-06-18",
        "2026-07-18",
        "2026-08-18",
    ]
    assert row.installments_paid == 3
    assert row.next_due_date == date(2026, 9, 18)


@pytest.mark.asyncio
async def test_posted_installment_financial_terms_are_immutable(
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
    row.installments_paid = 1
    account = SimpleNamespace(id=account_id, ledger_id=ledger_id, currency="HKD")
    session = _InstallmentSession(installment=row, account=account)

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(
        ValueError,
        match="Financial installment terms are immutable",
    ):
        await repo.update(
            str(installment_id),
            installment_amount=Decimal("1.00"),
            status="cancelled",
        )

    updated = await repo.update(
        str(installment_id),
        name="Renamed plan",
        notes="Issuer reference 123",
        auto_post=False,
    )
    assert updated is not None
    assert row.name == "Renamed plan"
    assert row.notes == "Issuer reference 123"


@pytest.mark.asyncio
async def test_installment_contract_cannot_be_hard_deleted(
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

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository()
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(
        ValueError,
        match="cannot be deleted",
    ):
        await repo.delete(str(installment_id))


@pytest.mark.asyncio
async def test_manual_pay_keeps_the_original_month_end_anchor(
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
    row.start_date = date(2026, 1, 31)
    row.next_due_date = date(2026, 1, 31)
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

    first = await repo.pay(str(installment_id), payment_date=date(2026, 1, 31))
    second = await repo.pay(str(installment_id), payment_date=date(2026, 2, 28))

    assert first is not None and first["next_due_date"] == "2026-02-28"
    assert second is not None and second["next_due_date"] == "2026-03-31"
