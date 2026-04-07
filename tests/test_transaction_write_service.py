from __future__ import annotations

from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from vestry.application.services.transaction_write import TransactionWriteService
from vestry.ledger.models import TransactionModel


class _DummyTransactionRow:
    ledger_id = "ledger-1"
    journal_entry_id = "journal-1"


class _DummySession:
    async def get(self, model, _key):
        if model is TransactionModel:
            return _DummyTransactionRow()
        return None


@pytest.mark.asyncio
async def test_update_transaction_preserves_explicit_nulls_through_service(monkeypatch) -> None:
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