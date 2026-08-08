from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.ledger.currencies import is_supported_currency, normalize_currency_code
from vestry.ledger.models import LedgerModel
from vestry.ledger.repositories import ledger as ledger_repository_module
from vestry.ledger.repositories.ledger import (
    LedgerContextMismatchError,
    LedgerRepository,
)
from vestry.presentation.schemas.accounts import AccountCreateRequest
from vestry.presentation.schemas.installments import InstallmentCreateRequest
from vestry.presentation.schemas.ledgers import LedgerResponse, LedgerUpdateRequest
from vestry.presentation.schemas.subscriptions import SubscriptionCreateRequest
from vestry.presentation.schemas.transactions import TransactionResponse


def test_ledger_schema_uses_reporting_currency_not_base_currency() -> None:
    request = LedgerUpdateRequest(name="Primary", reporting_currency="usd")

    assert request.reporting_currency == "USD"
    assert not hasattr(request, "base_currency")

    response = LedgerResponse(
        id=str(uuid4()),
        name="Primary",
        reporting_currency="USD",
        created_at=None,
    )

    assert response.reporting_currency == "USD"
    assert "base_currency" not in response.model_dump()


def test_currency_catalog_accepts_iso_codes_beyond_existing_shortlist() -> None:
    assert normalize_currency_code("thb") == "THB"
    assert is_supported_currency("THB")

    with pytest.raises(ValueError, match="Unsupported currency code"):
        normalize_currency_code("ZZZ")


def test_money_request_schemas_reject_unknown_iso_codes() -> None:
    with pytest.raises(ValueError, match="Unsupported currency code: ZZZ"):
        AccountCreateRequest(name="Wallet", currency_code="ZZZ")

    with pytest.raises(ValueError, match="Unsupported currency code: ZZZ"):
        SubscriptionCreateRequest(
            name="Service",
            amount=10,
            currency="ZZZ",
            as_of="2026-05-14",
            schedule={
                "frequency": "monthly",
                "effective_from": "2026-05-14",
                "timezone": "Asia/Hong_Kong",
                "day_mode": "day_of_month",
                "day_of_month": 14,
            },
            account_id=str(uuid4()),
        )

    with pytest.raises(ValueError, match="Unsupported currency code: ZZZ"):
        InstallmentCreateRequest(
            name="Plan",
            total_amount=1200,
            original_amount=1200,
            currency="ZZZ",
            installments_total=12,
            installment_amount=100,
            start_date="2026-05-14",
            account_id=str(uuid4()),
        )


@pytest.mark.asyncio
async def test_ledger_repository_serializes_reporting_currency() -> None:
    ledger_id = uuid4()
    row = LedgerModel(
        id=ledger_id,
        name="Primary",
        reporting_currency="EUR",
    )

    repo = LedgerRepository()

    assert repo._to_dict(row)["reporting_currency"] == "EUR"
    assert "base_currency" not in repo._to_dict(row)


@pytest.mark.asyncio
async def test_reporting_context_reads_exact_existing_ledger_without_creation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ledger_id = uuid4()
    row = SimpleNamespace(id=ledger_id, reporting_currency="hkd")

    class _Result:
        def scalars(self) -> _Result:
            return self

        def all(self) -> list[object]:
            return [row]

    class _Session:
        async def execute(self, _query: object) -> _Result:
            return _Result()

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    monkeypatch.setattr(
        ledger_repository_module,
        "session_scope",
        _session_scope,
    )

    context = await LedgerRepository(
        ledger_id=str(ledger_id),
        owner_user_id="user-1",
    ).find_existing_reporting_context()

    assert context is not None
    assert context.ledger_id == str(ledger_id)
    assert context.reporting_currency == "HKD"


@pytest.mark.asyncio
async def test_reporting_context_never_falls_back_from_explicit_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Result:
        def scalars(self) -> _Result:
            return self

        def all(self) -> list[object]:
            return []

    class _Session:
        async def execute(self, _query: object) -> _Result:
            return _Result()

    @asynccontextmanager
    async def _session_scope():
        yield _Session()

    monkeypatch.setattr(
        ledger_repository_module,
        "session_scope",
        _session_scope,
    )

    with pytest.raises(LedgerContextMismatchError, match="is unavailable"):
        await LedgerRepository(
            ledger_id=str(uuid4()),
            owner_user_id="user-1",
        ).find_existing_reporting_context()
    with pytest.raises(LedgerContextMismatchError, match="is invalid"):
        await LedgerRepository(
            ledger_id="not-a-ledger-id",
            owner_user_id="user-1",
        ).find_existing_reporting_context()
    assert (
        await LedgerRepository(
            owner_user_id="user-1",
        ).find_existing_reporting_context()
        is None
    )


def test_transaction_response_requires_reporting_currency_for_row_display() -> None:
    response = TransactionResponse(
        id=str(uuid4()),
        journal_entry_id=str(uuid4()),
        entry_kind="expense",
        type="expense",
        amount=1000.0,
        currency="HKD",
        amount_base=128.21,
        reporting_currency="USD",
        description="Lunch",
        date=date(2026, 5, 14),
        source_account="HSBC",
        destination_account="",
    )

    assert response.reporting_currency == "USD"
    assert response.model_dump(by_alias=True)["reporting_currency"] == "USD"
