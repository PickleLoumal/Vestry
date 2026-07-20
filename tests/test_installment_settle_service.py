from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from vestry.application.services.installments import (
    InstallmentSettlementCommand,
    InstallmentSettlementService,
    build_preview,
)
from vestry.ledger.models import (
    AccountModel,
    CategoryModel,
    InstallmentConfirmationModel,
    JournalEntryModel,
    LedgerModel,
    PostingModel,
    TransactionModel,
)


def test_preview_without_first_payment_when_settle_before_first_due():
    preview = build_preview(
        currency="USD",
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
            currency="USD",
            settle_date=date(2026, 3, 20),
            first_due_date=date(2026, 3, 15),
            first_payment_date=None,
            frequency="monthly",
            installments_total=3,
            installment_amount=Decimal("100"),
        )


def test_preview_advances_next_due_date_using_frequency():
    preview = build_preview(
        currency="USD",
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


def test_preview_preserves_month_end_anchor_and_absorbs_final_rounding() -> None:
    preview = build_preview(
        currency="USD",
        settle_date=date(2026, 1, 1),
        first_due_date=date(2026, 1, 31),
        first_payment_date=None,
        frequency="monthly",
        installments_total=3,
        installment_amount=Decimal("100.00"),
        total_amount=Decimal("299.99"),
    )

    assert [entry.due_date for entry in preview.timeline] == [
        date(2026, 1, 31),
        date(2026, 2, 28),
        date(2026, 3, 31),
    ]
    assert [entry.amount for entry in preview.timeline] == [
        Decimal("100.00"),
        Decimal("100.00"),
        Decimal("99.99"),
    ]


@pytest.mark.asyncio
async def test_statement_conversion_posts_adjustment_and_derived_fee(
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
    category = CategoryModel(
        id=category_id,
        ledger_id=ledger_id,
        name="Travel",
        type="expense",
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
                if (
                    isinstance(obj, InstallmentConfirmationModel)
                    and obj.created_at is None
                ):
                    obj.created_at = datetime(2026, 4, 14, tzinfo=timezone.utc)

        async def get(self, model, ident):
            if model is AccountModel and ident == account_id:
                return account
            if model is CategoryModel and ident == category_id:
                return category
            return None

        async def scalar(self, _stmt):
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
    monkeypatch.setattr(
        installment_service, "TransactionWriteService", _FakeWriteService
    )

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

    assert len(captured_payloads) == 3
    assert captured_payloads[0]["entry_kind"] == "transfer"
    assert captured_payloads[0]["amount"] == Decimal("3000")
    assert captured_payloads[0]["exclude_from_budget"] is True
    assert captured_payloads[0]["exclude_from_ei"] is True
    assert captured_payloads[1]["entry_kind"] == "installment_charge"
    assert captured_payloads[1]["amount"] == Decimal("1000")
    assert "fx_fee_amount" not in captured_payloads[1]
    assert captured_payloads[2]["entry_kind"] == "adjustment"
    assert captured_payloads[2]["amount"] == Decimal("33")
    assert captured_payloads[2]["source_type"] == "installment_fee"
    assert result["adjustment_transaction_id"] == "txn-1"
    assert result["installment"]["fee_per_period"] == 33.0
    assert result["confirmation"]["snapshot"]["summary"]["conversion_context"][
        "statement_note"
    ] == ("March card statement")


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
            "total_amount": "3013.59",
            "original_amount": "2963.80",
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 6,
            "installment_amount": "502.27",
            "fee_total": "49.79",
            "fee_per_period": "8.30",
            "settle_date": "2026-06-18",
            "first_due_date": "2026-07-18",
            "account_id": str(uuid4()),
            "conversion_context": {"statement_amount": "2963.80"},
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


def test_settle_command_requires_quantified_conversion_evidence() -> None:
    payload = {
        "name": "Statement conversion",
        "total_amount": "3099",
        "original_amount": "3000",
        "currency": "HKD",
        "frequency": "monthly",
        "installments_total": 3,
        "installment_amount": "1033",
        "fee_total": "99",
        "settle_date": "2026-04-14",
        "first_due_date": "2026-05-14",
        "account_id": str(uuid4()),
    }

    with pytest.raises(
        ValueError,
        match="source_transaction_id or conversion_context is required",
    ):
        InstallmentSettlementCommand.from_mapping(payload)

    payload["conversion_context"] = {"statement_note": "April statement"}
    with pytest.raises(ValueError, match="statement_amount is required"):
        InstallmentSettlementCommand.from_mapping(payload)

    payload["conversion_context"] = {"statement_amount": "2999.98"}
    with pytest.raises(
        ValueError,
        match="statement_amount must equal the installment principal",
    ):
        InstallmentSettlementCommand.from_mapping(payload)


@pytest.mark.parametrize(
    ("currency", "total", "principal", "fee_total", "regular"),
    [
        ("JPY", "1001", "1000", "1", "334"),
        ("KWD", "1.001", "1.000", "0.001", "0.334"),
        ("CLF", "1.0001", "1.0000", "0.0001", "0.3334"),
    ],
)
def test_settle_command_preserves_iso_currency_minor_units(
    currency: str,
    total: str,
    principal: str,
    fee_total: str,
    regular: str,
) -> None:
    command = InstallmentSettlementCommand.from_mapping(
        {
            "name": f"{currency} installment",
            "total_amount": total,
            "original_amount": principal,
            "currency": currency,
            "frequency": "monthly",
            "installments_total": 3,
            "installment_amount": regular,
            "fee_total": fee_total,
            "settle_date": "2026-04-14",
            "first_due_date": "2026-05-14",
            "account_id": str(uuid4()),
            "conversion_context": {"statement_amount": principal},
        }
    )

    assert command.total_amount == Decimal(total)
    assert command.original_amount == Decimal(principal)
    assert command.installment_amount == Decimal(regular)
    assert command.fee_total == Decimal(fee_total)


def test_settle_command_rejects_an_internally_inconsistent_cash_contract() -> None:
    with pytest.raises(
        ValueError,
        match="total_amount must equal original_amount plus fee_total",
    ):
        InstallmentSettlementCommand.from_mapping(
            {
                "name": "Broken contract",
                "total_amount": "3000",
                "original_amount": "3000",
                "currency": "HKD",
                "frequency": "monthly",
                "installments_total": 3,
                "installment_amount": "1033",
                "fee_total": "99",
                "settle_date": "2026-04-14",
                "first_due_date": "2026-05-14",
                "account_id": str(uuid4()),
            }
        )


@pytest.mark.asyncio
async def test_settle_rejects_an_account_outside_the_active_ledger(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from vestry.application.services import installments as installment_service

    ledger_id = uuid4()
    account_id = uuid4()
    foreign_account = AccountModel(
        id=account_id,
        ledger_id=uuid4(),
        name="Foreign card",
        type="liability",
        subtype="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=False,
        display_order=1,
    )

    class _Session:
        async def get(self, model, ident):
            if model is AccountModel and ident == account_id:
                return foreign_account
            return None

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    async def _fake_resolve_ledger_id(_self, _session):
        return ledger_id

    monkeypatch.setattr(installment_service, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        InstallmentSettlementService,
        "_resolve_ledger_id",
        _fake_resolve_ledger_id,
    )
    request = InstallmentSettlementCommand.from_mapping(
        {
            "name": "Statement conversion",
            "total_amount": "3099",
            "original_amount": "3000",
            "currency": "HKD",
            "frequency": "monthly",
            "installments_total": 3,
            "installment_amount": "1033",
            "fee_total": "99",
            "settle_date": "2026-04-14",
            "first_due_date": "2026-05-14",
            "account_id": str(account_id),
            "conversion_context": {"statement_amount": "3000"},
        }
    )

    with pytest.raises(ValueError, match="Account not found in ledger"):
        await InstallmentSettlementService().settle(request)


@pytest.mark.asyncio
async def test_settle_posts_through_the_real_transaction_writer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: settlement must exercise journal validation and persistence."""

    from vestry.application.services import installments as installment_service
    from vestry.application.services import transaction_write

    ledger_id = uuid4()
    account_id = uuid4()
    contra_id = uuid4()
    category_id = uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=ledger_id,
        name="Card",
        type="liability",
        subtype="credit_card",
        currency="HKD",
        opening_balance=Decimal("-3000"),
        include_in_net_worth=False,
        display_order=1,
    )
    contra = AccountModel(
        id=contra_id,
        ledger_id=ledger_id,
        name="Installment adjustment",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=False,
        display_order=999,
        is_system=True,
        system_purpose="installment_adjustment_contra",
        linked_account_id=account_id,
    )
    category = CategoryModel(
        id=category_id,
        ledger_id=ledger_id,
        name="Computers",
        type="expense",
        parent_id=None,
    )

    class _Scalars:
        def all(self):
            return [account, contra]

    class _Rows:
        def scalars(self):
            return _Scalars()

    class _Session:
        def __init__(self) -> None:
            self.added: list[object] = []
            self.by_key: dict[tuple[object, object], object] = {
                (AccountModel, account.id): account,
                (AccountModel, contra.id): contra,
                (CategoryModel, category.id): category,
            }

        def add(self, row: object) -> None:
            self.added.append(row)

        async def flush(self) -> None:
            for row in self.added:
                if hasattr(row, "id") and getattr(row, "id", None) is None:
                    row.id = uuid4()
                row_id = getattr(row, "id", None)
                if row_id is not None:
                    self.by_key[(type(row), row_id)] = row
                if (
                    isinstance(row, InstallmentConfirmationModel)
                    and row.created_at is None
                ):
                    row.created_at = datetime(2026, 4, 14, tzinfo=timezone.utc)

        async def get(self, model, ident):
            if model is LedgerModel:
                return SimpleNamespace(owner_user_id="user-1")
            return self.by_key.get((model, ident))

        async def scalar(self, _stmt):
            return None

        async def execute(self, _stmt):
            return _Rows()

    class _Analytics:
        def __init__(self, ledger_id=None):
            self.ledger_id = ledger_id

        async def convert_projection_amounts_to_base(self, rows, **_kwargs):
            return [rows[0][0]]

        async def _reporting_currency(self, _session, _ledger_id):
            return "HKD"

    session = _Session()

    @asynccontextmanager
    async def _fake_session_scope():
        yield session

    async def _fake_resolve_ledger_id(_self, _session):
        return ledger_id

    async def _fake_contra(_session, *, user_account):
        assert user_account is account
        return contra

    monkeypatch.setattr(installment_service, "session_scope", _fake_session_scope)
    monkeypatch.setattr(
        InstallmentSettlementService,
        "_resolve_ledger_id",
        _fake_resolve_ledger_id,
    )
    monkeypatch.setattr(
        installment_service,
        "ensure_installment_adjustment_contra_account",
        _fake_contra,
    )
    monkeypatch.setattr(transaction_write, "LedgerAnalyticsRepository", _Analytics)

    request = InstallmentSettlementCommand.from_mapping(
        {
            "name": "Card conversion",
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
            "conversion_context": {"statement_amount": "3000"},
            "exclude_from_budget": True,
            "exclude_from_ei": True,
        }
    )

    result = await InstallmentSettlementService().settle(request)

    journals = [row for row in session.added if isinstance(row, JournalEntryModel)]
    postings = [row for row in session.added if isinstance(row, PostingModel)]
    transactions = [row for row in session.added if isinstance(row, TransactionModel)]
    assert [row.entry_kind for row in journals] == [
        "transfer",
        "installment_charge",
        "adjustment",
    ]
    assert [row.amount for row in transactions] == [
        Decimal("3000.00"),
        Decimal("1000.00"),
        Decimal("33.00"),
    ]
    assert sum(
        (row.amount_signed for row in postings if row.account_id == account_id),
        Decimal("0"),
    ) == Decimal("1967.00")
    assert result["installment"]["installments_paid"] == 1
