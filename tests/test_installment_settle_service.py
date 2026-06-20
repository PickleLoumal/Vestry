from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from vestry.application.services.installments import (
    InstallmentSettlementCommand,
    InstallmentSettlementService,
    build_preview,
)
from vestry.ledger.models import AccountModel, InstallmentConfirmationModel


def test_preview_without_first_payment_when_settle_before_first_due():
    preview = build_preview(
        settle_date=date(2026, 3, 1),
        first_due_date=date(2026, 3, 15),
        first_payment_date=None,
        frequency="monthly",
        installments_total=3,
        installment_amount=Decimal("100"),
    )

    assert preview.record_first_payment is False
    assert preview.installments_paid_after_settle == 0
    assert preview.next_due_date == date(2026, 3, 15)


def test_preview_requires_first_payment_date_when_first_payment_is_recorded():
    with pytest.raises(ValueError):
        build_preview(
            settle_date=date(2026, 3, 20),
            first_due_date=date(2026, 3, 15),
            first_payment_date=None,
            frequency="monthly",
            installments_total=3,
            installment_amount=Decimal("100"),
        )


def test_preview_advances_next_due_date_using_frequency():
    preview = build_preview(
        settle_date=date(2026, 3, 20),
        first_due_date=date(2026, 3, 15),
        first_payment_date=date(2026, 3, 20),
        frequency="weekly",
        installments_total=3,
        installment_amount=Decimal("100"),
    )

    assert preview.record_first_payment is True
    assert preview.installments_paid_after_settle == 1
    assert preview.next_due_date == date(2026, 3, 22)


@pytest.mark.asyncio
async def test_settle_statement_conversion_creates_adjustment_and_derives_fee_per_period(
    monkeypatch: pytest.MonkeyPatch,
):
    from vestry.application.services import installments as installment_service

    ledger_id = uuid4()
    expected_ledger_id = ledger_id
    account_id = uuid4()
    category_id = uuid4()
    captured_payloads: list[dict[str, object]] = []

    account = AccountModel(
        id=account_id,
        ledger_id=ledger_id,
        name="HSBC Red",
        type="liability",
        subtype="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=False,
        display_order=1,
    )

    class _FakeSession:
        def __init__(self) -> None:
            self.added: list[object] = []

        def add(self, obj: object) -> None:
            self.added.append(obj)

        async def flush(self) -> None:
            for obj in self.added:
                if getattr(obj, "id", None) is None:
                    obj.id = uuid4()
                if isinstance(obj, InstallmentConfirmationModel) and obj.created_at is None:
                    obj.created_at = datetime(2026, 4, 14, tzinfo=timezone.utc)

        async def get(self, model, ident):
            if model is AccountModel and ident == account_id:
                return account
            return None

    fake_session = _FakeSession()

    @asynccontextmanager
    async def _fake_session_scope():
        yield fake_session

    class _FakeFxService:
        def __init__(self, _ledger_id) -> None:
            self.ledger_id = _ledger_id

    class _FakeWriteService:
        def __init__(self, _ledger_id) -> None:
            self.ledger_id = _ledger_id

        async def create_transaction(self, payload, *, session, ledger_id: object):
            assert session is fake_session
            assert ledger_id == expected_ledger_id
            captured_payloads.append(dict(payload))
            index = len(captured_payloads)
            return {
                "success": True,
                "transaction": {
                    "id": f"txn-{index}",
                    "journal_entry_id": f"journal-{index}",
                },
            }

    async def _fake_resolve_ledger_id(_self, _session):
        return ledger_id

    monkeypatch.setattr(installment_service, "session_scope", _fake_session_scope)
    monkeypatch.setattr(installment_service, "LedgerFxService", _FakeFxService)
    monkeypatch.setattr(installment_service, "TransactionWriteService", _FakeWriteService)
    async def _fake_contra_account(_session, *, user_account):
        return AccountModel(
            id=uuid4(),
            ledger_id=user_account.ledger_id,
            name="Installment Adjustment · HSBC Red",
            type="asset",
            currency="HKD",
            opening_balance=Decimal("0"),
            include_in_net_worth=False,
            display_order=999,
            is_system=True,
            system_purpose="installment_adjustment_contra",
            linked_account_id=user_account.id,
        )

    monkeypatch.setattr(
        installment_service,
        "ensure_installment_adjustment_contra_account",
        _fake_contra_account,
    )
    monkeypatch.setattr(
        InstallmentSettlementService,
        "_resolve_ledger_id",
        _fake_resolve_ledger_id,
    )

    request = InstallmentSettlementCommand.from_mapping(
        {
            "name": "March statement installment",
            "total_amount": "3099",
            "original_amount": "3000",
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 3,
            "installment_amount": "1033",
            "fee_total": "99",
            "settle_date": "2026-04-14",
            "first_due_date": "2026-04-10",
            "first_payment_date": "2026-04-14",
            "account_id": str(account_id),
            "category_id": str(category_id),
            "conversion_context": {
                "statement_amount": "3000",
                "statement_period_start": "2026-03-01",
                "statement_period_end": "2026-03-31",
                "statement_note": "March card statement",
            },
        }
    )

    result = await InstallmentSettlementService().settle(request)

    assert len(captured_payloads) == 2
    assert captured_payloads[0]["entry_kind"] == "installment_adjustment"
    assert captured_payloads[0]["exclude_from_budget"] is True
    assert captured_payloads[0]["exclude_from_ei"] is True
    assert captured_payloads[1]["entry_kind"] == "installment_charge"
    assert "fx_fee_amount" not in captured_payloads[1]
    assert result["adjustment_transaction_id"] == "txn-1"
    assert result["installment"]["fee_per_period"] == 33.0
    assert result["confirmation"]["snapshot"]["summary"]["conversion_context"]["statement_note"] == (
        "March card statement"
    )


def test_settle_command_rejects_non_preset_tenor_and_inconsistent_fee_inputs():
    with pytest.raises(ValueError):
        InstallmentSettlementCommand.from_mapping(
            {
                "name": "Invalid tenor",
                "total_amount": "1000",
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 5,
                "installment_amount": "200",
                "settle_date": "2026-04-14",
                "first_due_date": "2026-05-14",
                "account_id": str(uuid4()),
            }
        )

    command = InstallmentSettlementCommand.from_mapping(
        {
            "name": "Rounded fee mode",
            "total_amount": "2963.80",
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 6,
            "installment_amount": "502.27",
            "fee_total": "49.79",
            "fee_per_period": "8.30",
            "settle_date": "2026-06-18",
            "first_due_date": "2026-07-18",
            "account_id": str(uuid4()),
        }
    )

    assert command.fee_total == Decimal("49.79")
    assert command.fee_per_period == Decimal("8.30")

    with pytest.raises(ValueError):
        InstallmentSettlementCommand.from_mapping(
            {
                "name": "Conflicting fee mode",
                "total_amount": "1000",
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 6,
                "installment_amount": "166.67",
                "fee_total": "120",
                "fee_per_period": "21",
                "settle_date": "2026-04-14",
                "first_due_date": "2026-05-14",
                "account_id": str(uuid4()),
            }
        )
