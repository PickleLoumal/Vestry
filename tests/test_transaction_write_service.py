from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.application.services.transaction_write import (
    TransactionWriteService,
    _source_identity_from_payload,
)
from vestry.ledger.models import (
    AutomationEventOutboxModel,
    CategoryModel,
    JournalEntryModel,
    TransactionModel,
)
from vestry.presentation.schemas.transactions import TransactionCreateResponse


class _DummyTransactionRow:
    ledger_id = "ledger-1"
    journal_entry_id = "journal-1"


class _DummySession:
    async def get(self, model, _key):
        if model is TransactionModel:
            return _DummyTransactionRow()
        return None


class _FakeFxService:
    async def get_rate(self, from_currency, to_currency, **_kwargs):
        assert from_currency == "USD"
        assert to_currency == "HKD"
        return Decimal("7.8")


class _FakeTransferFxService:
    async def get_rate(self, from_currency, to_currency, **_kwargs):
        assert from_currency == "HKD"
        assert to_currency == "CNY"
        return Decimal("0.93")


def test_source_identity_uses_explicit_source_fields() -> None:
    assert _source_identity_from_payload(
        {
            "source_type": "subscription",
            "source_id": "sub-1",
            "external_ref": "subscription:other:2026-06-01",
        }
    ) == ("subscription", "sub-1")


def test_source_identity_falls_back_to_subscription_external_ref() -> None:
    assert _source_identity_from_payload(
        {"external_ref": "subscription:sub-1:2026-06-01"}
    ) == ("subscription", "sub-1")


@pytest.mark.asyncio
async def test_transaction_event_is_staged_in_the_same_write_session() -> None:
    ledger_id = uuid4()

    class _Session:
        def __init__(self) -> None:
            self.added: list[object] = []

        def add(self, row: object) -> None:
            self.added.append(row)

        async def flush(self) -> None:
            return None

    session = _Session()
    service = TransactionWriteService(
        ledger_id=str(ledger_id),
        owner_user_id="user-1",
    )
    await service._record_automation_event(
        session,
        event_type="ledger.transaction.created",
        transaction={
            "id": str(uuid4()),
            "ledger_id": str(ledger_id),
            "amount_base": 128.21,
            "reporting_currency": "HKD",
            "description": "Lunch",
        },
    )

    assert len(session.added) == 1
    row = session.added[0]
    assert isinstance(row, AutomationEventOutboxModel)
    assert row.user_id == "user-1"
    assert row.payload["reporting_amount"] == 128.21


@pytest.mark.asyncio
async def test_build_response_includes_reporting_currency_for_api_contract(
    monkeypatch,
) -> None:
    ledger_id = uuid4()
    account_id = uuid4()
    tx_id = uuid4()

    class _FakeAnalytics:
        def __init__(self, ledger_id=None):
            self.ledger_id = ledger_id

        async def convert_projection_amounts_to_base(self, _projections, **kwargs):
            assert kwargs["ledger_id"] == ledger_id
            return [Decimal("128.21")]

        async def _reporting_currency(self, _session, resolved_ledger_id):
            assert resolved_ledger_id == ledger_id
            return "USD"

    class _Session:
        async def get(self, model, key):
            if model.__name__ == "AccountModel" and key == account_id:
                return SimpleNamespace(name="HSBC")
            return None

        async def scalar(self, _stmt):
            return None

    monkeypatch.setattr(
        "vestry.application.services.transaction_write.LedgerAnalyticsRepository",
        _FakeAnalytics,
    )

    service = TransactionWriteService()
    payload = await service._build_response(
        _Session(),
        SimpleNamespace(
            id=tx_id,
            ledger_id=ledger_id,
            account_id=account_id,
            counter_account_id=None,
            category_id=None,
            journal_entry_id=None,
            amount=Decimal("1000.00"),
            currency="HKD",
            type="expense",
            date=date(2026, 5, 24),
            description="Lunch",
            tags=[],
            exclude_from_budget=False,
            exclude_from_ei=False,
        ),
    )

    response = TransactionCreateResponse.model_validate(payload, strict=False)

    assert response.transaction is not None
    assert response.transaction.amount_base == 128.21
    assert response.transaction.reporting_currency == "USD"


@pytest.mark.asyncio
async def test_ensure_fx_fee_category_repairs_existing_as_non_budgetable() -> None:
    category = CategoryModel(
        id=uuid4(),
        ledger_id=uuid4(),
        name="fx_fee",
        type="expense",
        is_budgetable=True,
    )

    class _Session:
        def __init__(self) -> None:
            self.flushed = False

        async def scalar(self, _stmt):
            return category

        async def flush(self):
            self.flushed = True

    session = _Session()
    service = TransactionWriteService()

    result = await service._ensure_named_category(
        session=session,
        ledger_id=category.ledger_id,
        name="fx_fee",
        category_type="expense",
    )

    assert result == str(category.id)
    assert category.is_budgetable is False
    assert session.flushed is True


@pytest.mark.asyncio
async def test_update_transaction_preserves_explicit_nulls_through_service(
    monkeypatch,
) -> None:
    captured_payload: dict[str, object] = {}

    @asynccontextmanager
    async def _fake_session_scope():
        yield _DummySession()

    async def _fake_normalize_payload(**kwargs):
        captured_payload.update(kwargs["payload"])
        raise RuntimeError("stop-after-merge")

    service = TransactionWriteService()
    monkeypatch.setattr(
        "vestry.application.services.transaction_write.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(
        service,
        "_payload_from_existing_row",
        AsyncMock(
            return_value={
                "entry_kind": "foreign_purchase",
                "original_amount": 1680.0,
                "original_currency": "JPY",
                "settled_amount": 88.2,
                "settled_currency": "HKD",
                "executed_fx_rate": 0.0525,
                "fx_fee_amount": 2.5,
                "fx_fee_currency": "HKD",
                "fx_rate_source": "statement",
            }
        ),
    )
    monkeypatch.setattr(service, "_normalize_payload", _fake_normalize_payload)
    monkeypatch.setattr(
        service, "_resolve_ledger_id", AsyncMock(return_value="ledger-1")
    )

    with pytest.raises(RuntimeError, match="stop-after-merge"):
        await service.update_transaction(
            str(uuid4()),
            {
                "entry_kind": "expense",
                "original_amount": None,
                "original_currency": None,
                "settled_amount": None,
                "settled_currency": None,
                "executed_fx_rate": None,
                "fx_fee_amount": None,
                "fx_fee_currency": None,
                "fx_rate_source": None,
            },
        )

    assert captured_payload["entry_kind"] == "expense"
    assert captured_payload["original_amount"] is None
    assert captured_payload["original_currency"] is None
    assert captured_payload["settled_amount"] is None
    assert captured_payload["settled_currency"] is None
    assert captured_payload["executed_fx_rate"] is None
    assert captured_payload["fx_fee_amount"] is None
    assert captured_payload["fx_fee_currency"] is None
    assert captured_payload["fx_rate_source"] is None


@pytest.mark.asyncio
async def test_payload_from_existing_row_preserves_journal_source_identity() -> None:
    account_id = uuid4()
    journal_id = uuid4()
    subscription_id = uuid4()
    tx_row = SimpleNamespace(
        type="expense",
        amount=Decimal("80.10"),
        currency="HKD",
        description="Shadowrocket",
        date=date(2026, 6, 26),
        account_id=account_id,
        counter_account_id=None,
        category_id=None,
        tags=["Fixed Expenses"],
        external_ref=None,
        exclude_from_budget=False,
        exclude_from_ei=False,
        journal_entry_id=journal_id,
    )
    journal_row = SimpleNamespace(
        entry_kind="subscription_charge",
        source_type="subscription",
        source_id=str(subscription_id),
        external_ref=f"subscription:{subscription_id}:2026-06-26",
    )

    class _Session:
        async def scalar(self, _stmt):
            return None

        async def get(self, model, key):
            if model is JournalEntryModel and key == journal_id:
                return journal_row
            return None

    service = TransactionWriteService()

    payload = await service._payload_from_existing_row(_Session(), tx_row)

    assert payload["entry_kind"] == "subscription_charge"
    assert payload["source_type"] == "subscription"
    assert payload["source_id"] == str(subscription_id)
    assert payload["external_ref"] == f"subscription:{subscription_id}:2026-06-26"


@pytest.mark.asyncio
async def test_normalize_payload_auto_settles_foreign_expense_with_unified_fx(
    monkeypatch,
) -> None:
    service = TransactionWriteService()
    service._fx_service = _FakeFxService()
    account_id = uuid4()

    async def _fake_load_account_rows(**_kwargs):
        return {
            account_id: SimpleNamespace(id=account_id, currency="HKD"),
        }

    async def _fake_resolve_category_id(**_kwargs):
        return None

    monkeypatch.setattr(service, "_load_account_rows", _fake_load_account_rows)
    monkeypatch.setattr(service, "_resolve_category_id", _fake_resolve_category_id)

    normalized = await service._normalize_payload(
        session=object(),
        ledger_id=uuid4(),
        payload={
            "type": "expense",
            "amount": 100,
            "currency": "USD",
            "description": "Foreign spend",
            "date": "2026-05-02",
            "source_account_id": str(account_id),
        },
    )

    assert normalized["projection_amount"] == Decimal("780.00")
    assert normalized["projection_currency"] == "HKD"
    assert normalized["journal_spec"].entry_kind == "foreign_purchase"
    assert normalized["journal_spec"].fx_execution is not None
    assert normalized["journal_spec"].fx_execution.original_amount == Decimal("100")
    assert normalized["journal_spec"].fx_execution.original_currency == "USD"
    assert normalized["journal_spec"].fx_execution.settled_amount == Decimal("780.00")
    assert normalized["journal_spec"].fx_execution.settled_currency == "HKD"
    assert normalized["journal_spec"].fx_execution.executed_rate == Decimal("7.8")


@pytest.mark.asyncio
async def test_cross_currency_transfer_uses_actual_received_amount_to_calculate_fx_loss(
    monkeypatch,
) -> None:
    service = TransactionWriteService()
    service._fx_service = _FakeTransferFxService()
    source_account_id = uuid4()
    destination_account_id = uuid4()

    async def _fake_load_account_rows(**_kwargs):
        return {
            source_account_id: SimpleNamespace(id=source_account_id, currency="HKD"),
            destination_account_id: SimpleNamespace(
                id=destination_account_id,
                currency="CNY",
            ),
        }

    async def _fake_resolve_category_id(**_kwargs):
        return None

    monkeypatch.setattr(service, "_load_account_rows", _fake_load_account_rows)
    monkeypatch.setattr(service, "_resolve_category_id", _fake_resolve_category_id)

    normalized = await service._normalize_payload(
        session=object(),
        ledger_id=uuid4(),
        payload={
            "type": "transfer",
            "amount": 2350,
            "currency": "HKD",
            "settled_amount": 2168.42,
            "settled_currency": "CNY",
            "description": "Transfer to ICBC",
            "date": "2026-07-13",
            "source_account_id": str(source_account_id),
            "destination_account_id": str(destination_account_id),
        },
    )

    spec = normalized["journal_spec"]
    assert spec.entry_kind == "fx_exchange"
    assert [(p.posting_role, p.amount_signed, p.currency) for p in spec.postings] == [
        ("source", Decimal("-2350"), "HKD"),
        ("destination", Decimal("2168.42"), "CNY"),
    ]
    assert spec.fx_execution is not None
    assert spec.fx_execution.executed_rate == Decimal("0.9227319149")
    assert spec.fx_execution.reference_rate == Decimal("0.93")
    assert spec.fx_execution.gain_loss_amount == Decimal("-17.08")
    assert spec.fx_execution.gain_loss_currency == "CNY"


@pytest.mark.asyncio
async def test_cross_currency_transfer_rejects_missing_actual_received_amount(
    monkeypatch,
) -> None:
    service = TransactionWriteService()
    service._fx_service = _FakeTransferFxService()
    source_account_id = uuid4()
    destination_account_id = uuid4()

    async def _fake_load_account_rows(**_kwargs):
        return {
            source_account_id: SimpleNamespace(id=source_account_id, currency="HKD"),
            destination_account_id: SimpleNamespace(
                id=destination_account_id,
                currency="CNY",
            ),
        }

    async def _fake_resolve_category_id(**_kwargs):
        return None

    monkeypatch.setattr(service, "_load_account_rows", _fake_load_account_rows)
    monkeypatch.setattr(service, "_resolve_category_id", _fake_resolve_category_id)

    with pytest.raises(ValueError, match="actual received amount"):
        await service._normalize_payload(
            session=object(),
            ledger_id=uuid4(),
            payload={
                "type": "transfer",
                "amount": 2350,
                "currency": "HKD",
                "description": "Transfer to ICBC",
                "date": "2026-07-13",
                "source_account_id": str(source_account_id),
                "destination_account_id": str(destination_account_id),
            },
        )


@pytest.mark.asyncio
async def test_resolve_expense_category_none_skips_resolve(monkeypatch) -> None:
    async def _no_resolve(**_kwargs):
        raise AssertionError("unexpected _resolve_category_id")

    service = TransactionWriteService()
    monkeypatch.setattr(service, "_resolve_category_id", _no_resolve)

    out = await service.resolve_expense_category_id(
        session=object(),
        ledger_id=uuid4(),
        category_id=None,
    )
    assert out is None


@pytest.mark.asyncio
async def test_resolve_expense_category_uses_expense_type(monkeypatch) -> None:
    captured: dict[str, object] = {}

    async def _fake_resolve(**kwargs):
        captured.update(kwargs)
        return "cat-uuid-str"

    service = TransactionWriteService()
    monkeypatch.setattr(service, "_resolve_category_id", _fake_resolve)

    lid = uuid4()
    sess = object()
    out = await service.resolve_expense_category_id(
        session=sess,
        ledger_id=lid,
        category_id="550e8400-e29b-41d4-a716-446655440000",
    )
    assert out == "cat-uuid-str"
    assert captured["session"] is sess
    assert captured["ledger_id"] == lid
    assert captured["transaction_type"] == "expense"
    assert captured["category_id"] == "550e8400-e29b-41d4-a716-446655440000"
