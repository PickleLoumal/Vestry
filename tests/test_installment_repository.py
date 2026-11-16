from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.application.services.installments import InstallmentCommand
from vestry.ledger.models import (
    AccountModel,
    CurrentTransactionModel,
    InstallmentModel,
    InstallmentPaymentRequestModel,
    TransactionAggregateModel,
    TransactionSourceIdentityModel,
)
from vestry.ledger.repositories.installment import LedgerInstallmentRepository


class _ScalarRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self) -> list[object]:
        return self._rows


class _ExecuteRows:
    def __init__(self, rows: list[object]) -> None:
        self._rows = rows

    def all(self):
        return self._rows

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
        self.added: list[object] = []

    async def execute(self, stmt: object) -> _ExecuteRows:
        descriptions = getattr(stmt, "column_descriptions", [])
        if (
            descriptions
            and descriptions[0].get("entity") is TransactionSourceIdentityModel
        ):
            return _ExecuteRows(getattr(self, "_source_links", []))
        if descriptions and descriptions[0].get("entity") is AccountModel:
            return _ExecuteRows([self._account])
        return _ExecuteRows([self._installment])

    async def get(
        self, model: object, key: object, **_kwargs
    ) -> SimpleNamespace | None:
        if model is InstallmentModel and key == self._installment.id:
            return self._installment
        if model is AccountModel and key == self._account.id:
            return self._account
        return None

    async def scalar(self, stmt: object) -> object | None:
        parameters = getattr(
            stmt,
            "compile",
            lambda: SimpleNamespace(params={}),
        )().params
        requested_values = set(parameters.values())
        return next(
            (
                row
                for row in self.added
                if isinstance(row, InstallmentPaymentRequestModel)
                and row.idempotency_key in requested_values
            ),
            None,
        )

    def add(self, row: object) -> None:
        self.added.append(row)

    async def flush(self) -> None:
        self.flushed = True

    @asynccontextmanager
    async def begin_nested(self):
        yield


class _InstallmentCreateSession:
    def __init__(self, *, account: SimpleNamespace, installment_id) -> None:
        self._account = account
        self._installment_id = installment_id
        self.added: list[object] = []
        self.flushed = False

    def add(self, row: object) -> None:
        self.added.append(row)

    async def execute(self, _stmt):
        return _ExecuteRows(getattr(self, "_source_links", []))

    async def scalar(self, _stmt: object) -> None:
        return None

    async def get(self, model: object, key: object) -> SimpleNamespace | None:
        if model is AccountModel and key == self._account.id:
            return self._account
        return None

    async def flush(self) -> None:
        self.flushed = True
        for row in self.added:
            if isinstance(row, InstallmentModel) and row.id is None:
                row.id = self._installment_id


class _InstallmentBatchSession:
    def __init__(
        self,
        *,
        installments: list[SimpleNamespace],
        accounts: list[SimpleNamespace],
    ) -> None:
        self._installments = installments
        self._accounts = {account.id: account for account in accounts}
        self.added: list[object] = []

    async def execute(self, stmt: object) -> _ExecuteRows:
        descriptions = getattr(stmt, "column_descriptions", [])
        if (
            descriptions
            and descriptions[0].get("entity") is TransactionSourceIdentityModel
        ):
            return _ExecuteRows(getattr(self, "_source_links", []))
        if descriptions and descriptions[0].get("entity") is AccountModel:
            return _ExecuteRows(list(self._accounts.values()))
        return _ExecuteRows(self._installments)

    async def get(self, model: object, key: object) -> SimpleNamespace | None:
        if model is AccountModel:
            return self._accounts.get(key)
        return None

    def add(self, row: object) -> None:
        self.added.append(row)

    async def flush(self) -> None:
        return None

    @asynccontextmanager
    async def begin_nested(self):
        yield


class _CapturingWriteService:
    def __init__(self) -> None:
        self.payloads: list[dict[str, object]] = []
        self.transaction_id = uuid4()

    async def create(self, payload: dict[str, object], **_kwargs: object):
        self.payloads.append(payload)
        session = _kwargs.get("session")
        if session is not None:
            if not hasattr(session, "_source_links"):
                session._source_links = []
            session._source_links.append(
                (
                    payload["source_id"],
                    payload["external_ref"],
                    self.transaction_id,
                    date.fromisoformat(payload["date"]),
                )
            )
        return {"transaction": {"id": str(self.transaction_id)}}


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
        amount_basis="repayment_total",
        input_amount=Decimal("3013.59"),
        fee_basis="total",
        fee_amount=Decimal("49.79"),
        contract_version=2,
        repair_reason=None,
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
        created_at=datetime(2026, 6, 18, tzinfo=UTC),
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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: write_service)

    result = await repo.pay(
        str(installment_id),
        expected_payment_number=1,
        idempotency_key="test:pay:pluse:1",
        payment_date=date(2026, 6, 18),
    )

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
async def test_installment_pay_replays_idempotent_request_without_posting_twice(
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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: write_service)

    first = await repo.pay(
        str(installment_id),
        expected_payment_number=1,
        idempotency_key="test:pay:retry:1",
        payment_date=date(2026, 6, 18),
    )
    replay = await repo.pay(
        str(installment_id),
        expected_payment_number=1,
        idempotency_key="test:pay:retry:1",
        payment_date=date(2026, 6, 18),
    )

    assert first is not None and first["idempotent_replay"] is False
    assert replay is not None and replay["idempotent_replay"] is True
    assert replay["transaction_id"] == first["transaction_id"]
    assert row.installments_paid == 1
    assert len(write_service.payloads) == 2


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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: write_service)

    async def _fake_contra_account(_session, *, user_account):
        assert user_account is account
        return SimpleNamespace(id=contra_account_id)

    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.ensure_installment_adjustment_contra_account",
        _fake_contra_account,
    )

    result = await repo.create(
        InstallmentCommand.from_mapping(
            {
                "name": "Pluse HKD",
                "amount_basis": "repayment_total",
                "amount": Decimal("2963.80"),
                "fee_basis": "per_period",
                "fee_amount": Decimal("8.30"),
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 6,
                "start_date": date(2026, 6, 18),
                "adjustment_date": date(2026, 6, 18),
                "account_id": str(account_id),
                "category_id": None,
                "tags": ["Fixed Expenses"],
                "auto_post": True,
                "exclude_from_budget": True,
                "exclude_from_ei": True,
                "idempotency_key": "test:create:pluse-hkd",
            }
        )
    )

    assert result["adjustment_transaction_id"] == str(write_service.transaction_id)
    assert write_service.payloads == [
        {
            "type": "transfer",
            "amount": Decimal("2914.00"),
            "currency": "HKD",
            "entry_kind": "transfer",
            "description": "Pluse HKD",
            "date": "2026-06-18",
            "transaction_date": "2026-06-18",
            "source_account_id": str(contra_account_id),
            "destination_account_id": str(account_id),
            "source_type": "installment",
            "source_id": str(installment_id),
            "external_ref": f"installment_adjustment:{installment_id}:2026-06-18",
            "source_occurrence_id": (
                f"installment_adjustment:{installment_id}:2026-06-18"
            ),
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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    with pytest.raises(
        ValueError,
        match="Installment account must be a liability or credit card account",
    ):
        await repo.create(
            InstallmentCommand.from_mapping(
                {
                    "name": "Invalid installment account",
                    "frequency": "monthly",
                    "amount_basis": "repayment_total",
                    "amount": Decimal("1200.00"),
                    "fee_basis": "none",
                    "fee_amount": None,
                    "currency": "HKD",
                    "installments_total": 12,
                    "start_date": date(2026, 6, 18),
                    "adjustment_date": date(2026, 6, 18),
                    "account_id": str(account_id),
                    "category_id": None,
                    "idempotency_key": "test:create:invalid-account",
                }
            )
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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))

    result = await repo.create(
        InstallmentCommand.from_mapping(
            {
                "name": f"{currency} plan",
                "amount_basis": "principal_total",
                "amount": Decimal(principal),
                "fee_basis": "total",
                "fee_amount": Decimal(fee_total),
                "currency": currency,
                "frequency": "monthly",
                "installments_total": 3,
                "start_date": date(2026, 6, 18),
                "adjustment_date": date(2026, 6, 18),
                "account_id": str(account_id),
                "category_id": None,
                "create_adjustment_transaction": False,
                "idempotency_key": f"test:create:{currency.lower()}",
            }
        )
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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: write_service)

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
        async def scalar(self, stmt: object):
            if stmt.column_descriptions[0].get("entity") is TransactionAggregateModel:
                return SimpleNamespace(id=source_id, ledger_id=ledger_id)
            return None

        async def get(self, model: object, key: object):
            if model is AccountModel and key == account_id:
                return account
            if model is CurrentTransactionModel and key == source_id:
                return source
            return None

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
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
            InstallmentCommand.from_mapping(
                {
                    "name": "Card purchase conversion",
                    "amount_basis": "principal_total",
                    "amount": Decimal("3000.00"),
                    "fee_basis": "total",
                    "fee_amount": Decimal("99.00"),
                    "currency": "HKD",
                    "frequency": "monthly",
                    "installments_total": 3,
                    "start_date": date(2026, 8, 31),
                    "adjustment_date": date(2026, 8, 31),
                    "account_id": str(account_id),
                    "category_id": None,
                    "source_transaction_id": str(source_id),
                    "idempotency_key": "test:create:source-account",
                }
            )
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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: write_service)

    result = await repo.run_auto_post(as_of=date(2026, 8, 18))

    assert result["posted_count"] == 3
    from vestry.ledger.models import AutomationEventOutboxModel

    notices = [
        item for item in session.added if isinstance(item, AutomationEventOutboxModel)
    ]
    assert len(notices) == 3
    assert {item.source_ref for item in notices} == {
        item["transaction_id"] for item in result["posted"]
    }
    assert [item["payment_number"] for item in result["posted"]] == [1, 2, 3]
    assert [item["posted_date"] for item in result["posted"]] == [
        "2026-06-18",
        "2026-07-18",
        "2026-08-18",
    ]
    assert row.installments_paid == 3
    assert row.next_due_date == date(2026, 9, 18)


@pytest.mark.asyncio
async def test_auto_post_isolates_an_invalid_contract_from_other_due_plans(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    invalid = _installment_row(
        ledger_id=ledger_id,
        installment_id=uuid4(),
        account_id=account_id,
    )
    invalid.total_amount = Decimal("2963.80")
    invalid.original_amount = Decimal("2963.80")
    valid = _installment_row(
        ledger_id=ledger_id,
        installment_id=uuid4(),
        account_id=account_id,
    )
    account = SimpleNamespace(
        id=account_id,
        ledger_id=ledger_id,
        currency="HKD",
        type="liability",
    )
    session = _InstallmentBatchSession(
        installments=[invalid, valid],
        accounts=[account],
    )
    write_service = _CapturingWriteService()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: write_service)

    result = await repo.run_auto_post(as_of=date(2026, 6, 18))

    assert result["status"] == "partial"
    assert result["posted_count"] == 1
    assert result["failure_count"] == 1
    assert result["failures"][0]["installment_id"] == str(invalid.id)
    assert result["failures"][0]["code"] == "contract_invalid"
    assert invalid.installments_paid == 0
    assert valid.installments_paid == 1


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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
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
async def test_amendment_preserves_posted_history_and_recomputes_future_payments(
    monkeypatch,
):
    from vestry.ledger.services.installment_exposure import (
        compute_contractual_remaining_amount,
    )

    ledger_id, installment_id, account_id = uuid4(), uuid4(), uuid4()
    row = _installment_row(
        ledger_id=ledger_id, installment_id=installment_id, account_id=account_id
    )
    account = SimpleNamespace(
        id=account_id, ledger_id=ledger_id, currency="HKD", type="liability"
    )
    session = _InstallmentSession(installment=row, account=account)
    writer = _CapturingWriteService()

    @asynccontextmanager
    async def scope():
        yield session

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr("vestry.ledger.repositories.installment.session_scope", scope)
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: writer)
    first = await repo.pay(
        str(installment_id),
        expected_payment_number=1,
        idempotency_key="amend:test:payment:1",
        payment_date=date(2026, 6, 18),
    )
    frozen = first["schedule"][0]
    payloads = list(writer.payloads)
    terms = {
        "name": "Revised plan",
        "amount_basis": "repayment_total",
        "amount": 3600,
        "fee_basis": "total",
        "fee_amount": 60,
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 6,
        "installments_paid": 1,
        "start_date": "2026-06-18",
        "account_id": str(account_id),
        "category_id": None,
        "tags": ["equipment"],
        "auto_post": True,
        "exclude_from_budget": True,
        "exclude_from_ei": True,
    }
    request = {"terms": terms, "expected_revision": 0, "expected_installments_paid": 1}
    preview = await repo.update(str(installment_id), preview=True, **request)
    assert row.total_amount == Decimal("3013.59")
    assert writer.payloads == payloads
    assert preview["schedule"][0] == frozen
    updated = await repo.update(str(installment_id), **request)
    assert updated["paid_amount"] == first["paid_amount"]
    assert updated["remaining_amount"] == Decimal("3097.73")
    assert updated["installments_remaining"] == 5
    assert updated["remaining_fee"] == Decimal("51.7")
    assert updated["remaining_principal"] == Decimal("3046.03")
    assert updated["schedule"] == preview["schedule"]
    assert compute_contractual_remaining_amount(row) == Decimal("3097.73")
    assert writer.payloads == payloads
    assert sum(
        Decimal(str(entry["total"])) for entry in updated["schedule"]
    ) == Decimal(3600)
    with pytest.raises(ValueError, match="changed"):
        await repo.update(str(installment_id), **request)
    replay = await repo.pay(
        str(installment_id),
        expected_payment_number=1,
        idempotency_key="amend:test:payment:1",
    )
    assert replay["payment_amount"] == first["payment_amount"]
    assert writer.payloads == payloads
    second = await repo.pay(
        str(installment_id),
        expected_payment_number=2,
        idempotency_key="amend:test:payment:2",
        payment_date=date(2026, 7, 18),
    )
    assert second["payment_amount"] == Decimal(preview["schedule"][1]["total"])
    assert second["paid_amount"] == pytest.approx(
        first["paid_amount"] + second["payment_amount"]
    )
    # A second edit freezes both billed periods, not a reconstructed old rate.
    second_preview = await repo.update(
        str(installment_id),
        preview=True,
        terms={**terms, "amount": 4200, "installments_paid": 2},
        expected_revision=1,
        expected_installments_paid=2,
    )
    assert second_preview["schedule"][:2] == second["schedule"][:2]
    with pytest.raises(ValueError, match="Currency"):
        await repo.update(
            str(installment_id),
            preview=True,
            terms={**terms, "currency": "USD", "installments_paid": 2},
            expected_revision=1,
            expected_installments_paid=2,
        )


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

    repo = LedgerInstallmentRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.installment.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(repo, "_resolve_ledger_id", AsyncMock(return_value=ledger_id))
    monkeypatch.setattr(repo, "_get_transaction_module", lambda: write_service)

    first = await repo.pay(
        str(installment_id),
        expected_payment_number=1,
        idempotency_key="test:pay:month-end:1",
        payment_date=date(2026, 1, 31),
    )
    second = await repo.pay(
        str(installment_id),
        expected_payment_number=2,
        idempotency_key="test:pay:month-end:2",
        payment_date=date(2026, 2, 28),
    )

    assert first is not None and first["next_due_date"] == "2026-02-28"
    assert second is not None and second["next_due_date"] == "2026-03-31"
