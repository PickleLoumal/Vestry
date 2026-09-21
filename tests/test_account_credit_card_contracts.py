from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from tests.support.analysis_runtime import CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
from vestry.ledger.models import (
    AccountModel,
    CreditCardProfileModel,
    JournalEntryModel,
)
from vestry.ledger.repositories.account import (
    LedgerAccountRepository,
    _normalize_credit_card_payload,
    compute_credit_card_statement_summary,
    current_credit_card_statement_window,
)
from vestry.ledger.services.account_balance_view import AccountBalanceView
from vestry.presentation.schemas.accounts import (
    AccountCreateRequest,
    CreditCardStatementCarryForwardRequest,
    CreditCardStatementPaymentRequest,
    CreditCardStatementResponse,
)


async def _async_value(value):
    return value


def _balance_view(
    ledger_balance: str,
    *,
    installment_outstanding: str = "0",
) -> AccountBalanceView:
    ledger = Decimal(ledger_balance)
    installment = Decimal(installment_outstanding)
    return AccountBalanceView(
        ledger_balance=ledger,
        installment_outstanding_amount=installment,
        current_balance=ledger - installment,
    )


@pytest.mark.asyncio
async def test_account_create_router_forwards_opening_balance_date() -> None:
    from vestry.presentation.routers.accounts import create_account

    captured: dict[str, object] = {}

    class _Repo:
        async def create_account(self, **kwargs):
            captured.update(kwargs)
            return {
                "id": str(uuid.uuid4()),
                "name": kwargs["name"],
                "type": kwargs["account_type"],
                "currency_code": kwargs["currency_code"],
                "current_balance": kwargs["opening_balance"],
                "opening_balance_as_of": kwargs["opening_balance_as_of"],
                "account_role": kwargs["account_type"],
                "include_net_worth": kwargs["include_net_worth"],
                "is_liquid": kwargs["is_liquid"],
                "notes": kwargs["notes"],
                "card_network": kwargs["card_network"],
                "card_last4": kwargs["card_last4"],
                "credit_card": None,
            }

    request = AccountCreateRequest(
        name="Current account",
        currency_code="USD",
        account_type="asset",
        opening_balance=123,
        opening_balance_as_of=date(2026, 7, 15),
    )

    response = await create_account(
        request=request,
        repo=_Repo(),
    )

    assert response.success is True
    assert captured["opening_balance_as_of"] == date(2026, 7, 15)
    assert response.account is not None
    assert response.account.opening_balance_as_of == date(2026, 7, 15)


def test_liability_opening_balance_is_stored_as_amount_owed() -> None:
    repo = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )

    assert repo._normalize_opening_balance(
        account_type="liability",
        opening_balance=Decimal("5000"),
    ) == Decimal("-5000")
    assert repo._normalize_opening_balance(
        account_type="liability",
        opening_balance=Decimal("-5000"),
    ) == Decimal("-5000")
    assert repo._normalize_opening_balance(
        account_type="asset",
        opening_balance=Decimal("5000"),
    ) == Decimal("5000")


def test_credit_card_profile_money_uses_account_currency_minor_units() -> None:
    normalized = _normalize_credit_card_payload(
        {
            "credit_limit": "10.123",
            "minimum_payment_rule": "fixed_amount",
            "minimum_payment_fixed_amount": "0.123",
        },
        currency="KWD",
    )

    assert normalized is not None
    assert normalized["credit_limit"] == Decimal("10.123")
    assert normalized["minimum_payment_fixed_amount"] == Decimal("0.123")


def test_credit_card_profile_rejects_fractional_jpy_amount() -> None:
    with pytest.raises(ValueError, match="JPY supports 0 minor units"):
        _normalize_credit_card_payload(
            {"credit_limit": "10.5"},
            currency="JPY",
        )


@pytest.mark.asyncio
async def test_account_structural_changes_reject_existing_balance_or_history() -> None:
    repo = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="Established account",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("1"),
        is_system=False,
    )

    with pytest.raises(ValueError, match="financial history"):
        await repo._assert_structural_change_allowed(object(), account=account)

    account.opening_balance = Decimal("0")

    class _Session:
        async def scalar(self, _stmt):
            return 1

    with pytest.raises(ValueError, match="financial history"):
        await repo._assert_structural_change_allowed(_Session(), account=account)


@pytest.mark.asyncio
async def test_account_delete_never_physically_purges_voided_audit_history(
    monkeypatch,
) -> None:
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="New card",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("-899"),
        opening_balance_as_of=date(2026, 7, 29),
        is_system=False,
    )
    voided_journal = JournalEntryModel(
        id=uuid.uuid4(),
        ledger_id=account.ledger_id,
        entry_kind="expense",
        occurred_at=date(2026, 7, 29),
        description="Deleted expense",
        status="voided",
    )
    deleted: list[object] = []

    class _ScalarResult:
        def __init__(self, rows):
            self.rows = rows

        def first(self):
            return self.rows[0] if self.rows else None

        def all(self):
            return self.rows

    class _ExecuteResult:
        def __init__(self, rows):
            self.rows = rows

        def scalars(self):
            return _ScalarResult(self.rows)

    class _Session:
        execute_count = 0

        async def execute(self, _stmt):
            self.execute_count += 1
            return _ExecuteResult(
                [account] if self.execute_count == 1 else [voided_journal]
            )

        async def scalar(self, _stmt):
            return 0

        async def delete(self, target):
            deleted.append(target)

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    monkeypatch.setattr(
        "vestry.ledger.repositories.account.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.account.lock_ledger_accounts_for_write",
        lambda *_args, **_kwargs: _async_value({account.id: account}),
    )

    result = await LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).delete_account(str(account.id))

    assert result is True
    assert deleted == [account]


@pytest.mark.asyncio
async def test_account_deletion_blocks_confirmed_but_not_derived_card_statements() -> (
    None
):
    account = AccountModel(
        id=uuid.uuid4(),
        ledger_id=uuid.uuid4(),
        name="New card",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("-899"),
        opening_balance_as_of=date(2026, 7, 29),
        is_system=False,
    )

    class _Session:
        statement = None

        async def scalar(self, statement):
            self.statement = statement
            return 0

    session = _Session()
    await LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._assert_account_deletion_allowed(
        session,
        account=account,
    )

    assert session.statement is not None
    assert "credit_card_statements.is_confirmed IS true" in str(session.statement)
    assert "postings.account_id =" in str(session.statement)


def test_account_create_request_accepts_credit_card_profile() -> None:
    request = AccountCreateRequest(
        name="HSBC Red",
        currency_code="USD",
        account_type="credit_card",
        card_last4="1234",
        credit_card={
            "issuer": "HSBC",
            "credit_limit": 50000,
            "statement_day": 12,
            "payment_due_day": 28,
            "autopay_mode": "statement_balance",
            "minimum_payment_rule": "fixed_amount",
            "minimum_payment_fixed_amount": 800,
            "default_funding_account_id": str(uuid.uuid4()),
        },
    )

    assert request.account_type == "credit_card"
    assert request.card_last4 == "1234"
    assert request.credit_card is not None
    assert request.credit_card.credit_limit == 50000
    assert request.credit_card.statement_day == 12
    assert request.credit_card.minimum_payment_fixed_amount == 800
    assert request.credit_card.default_funding_account_id is not None


def test_account_create_request_accepts_unionpay_card_network() -> None:
    request = AccountCreateRequest(
        name="BOC UnionPay",
        currency_code="USD",
        account_type="credit_card",
        card_network="unionpay",
    )

    assert request.card_network == "unionpay"


def test_account_create_rejects_card_profile_for_non_card_type():
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="Everyday Cash",
            account_type="asset",
            credit_card={"statement_day": 12},
        )


def test_account_create_rejects_future_opening_balance_date() -> None:
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="Future snapshot",
            opening_balance=100,
            opening_balance_as_of=date(2099, 1, 1),
        )


def test_seed_statement_rejects_impossible_due_and_minimum_amounts() -> None:
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="Invalid card",
            account_type="credit_card",
            opening_balance=1000,
            seed_statement={
                "statement_balance": 1000,
                "closing_date": "2026-05-16",
                "due_date": "2026-05-15",
                "minimum_due": 1200,
            },
        )


@pytest.mark.parametrize("card_last4", ["123", "12345", "12a4", "4242424242424242"])
def test_account_create_request_rejects_invalid_card_last4(card_last4: str) -> None:
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="HSBC Red",
            account_type="credit_card",
            card_last4=card_last4,
        )


def test_account_create_request_rejects_removed_percentage_minimum_rule() -> None:
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="HSBC Red",
            account_type="credit_card",
            credit_card={
                "statement_day": 12,
                "payment_due_day": 28,
                "minimum_payment_rule": "percentage_of_balance",
            },
        )


@pytest.mark.parametrize("fixed_amount", [None, 0])
def test_fixed_minimum_payment_rule_requires_positive_amount(
    fixed_amount: float | None,
) -> None:
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="HSBC Red",
            account_type="credit_card",
            credit_card={
                "minimum_payment_rule": "fixed_amount",
                "minimum_payment_fixed_amount": fixed_amount,
            },
        )


def test_account_create_request_accepts_credit_card_seed_statement() -> None:
    request = AccountCreateRequest(
        name="HSBC Red",
        currency_code="USD",
        account_type="credit_card",
        opening_balance=-2000,
        credit_card={
            "statement_day": 16,
            "payment_due_day": 8,
            "minimum_payment_rule": "fixed_amount",
            "minimum_payment_fixed_amount": 500,
        },
        seed_statement={
            "statement_balance": 2000,
            "closing_date": "2026-05-16",
            "due_date": "2026-06-08",
            "minimum_due": 500,
        },
    )

    assert request.seed_statement is not None
    assert request.seed_statement.statement_balance == 2000
    assert request.seed_statement.closing_date == date(2026, 5, 16)


def test_account_create_request_rejects_seed_statement_for_non_credit_card() -> None:
    with pytest.raises(ValidationError):
        AccountCreateRequest(
            name="Everyday Cash",
            account_type="asset",
            seed_statement={
                "statement_balance": 2000,
                "closing_date": "2026-05-16",
                "due_date": "2026-06-08",
                "minimum_due": 500,
            },
        )


def test_credit_card_profile_response_exposes_this_cycle_new() -> None:
    from vestry.presentation.schemas.accounts import CreditCardProfileResponse

    profile = CreditCardProfileResponse(
        next_statement_amount=1150.0,
        next_statement_new_charges=150.0,
    )
    assert profile.next_statement_amount == 1150.0
    assert profile.next_statement_new_charges == 150.0


def test_credit_card_statement_api_schemas() -> None:
    statement = CreditCardStatementResponse(
        id="statement-1",
        account_id="account-1",
        ledger_id="ledger-1",
        cycle_start_date=date(2026, 4, 16),
        closing_date=date(2026, 5, 16),
        due_date=date(2026, 6, 8),
        previous_balance=0,
        new_charges=2000,
        payments_credits=0,
        statement_balance=2000,
        minimum_payment_due=500,
        paid_amount=0,
        payment_progress_label="0% paid",
        payment_progress_kind="paid",
        payment_progress_paid_percent=0,
        payment_progress_overpaid_percent=0,
        status="closed",
        source="derived",
        is_confirmed=False,
        is_open=False,
        carry_forward_disabled=True,
        carry_forward_note="Bank treats this as external balance only",
        carry_forward_updated_at="2026-06-14T10:00:00",
        manual_close_actionable=True,
        cycle_state="naturally_closed",
        obligation_state="unpaid",
        payment_attribution_basis="effective_fifo_allocated",
        reminder_disposition="user_suppressed",
        reminder_suppression_reason="carry_forward_disabled",
        reminder_state="suppressed",
        reminder_reason="user_suppressed",
        recommendation_allowed=False,
    )
    carry_request = CreditCardStatementCarryForwardRequest(
        disabled=True,
        note="Bank treats this as external balance only",
    )
    payment = CreditCardStatementPaymentRequest(
        mode="custom",
        custom_amount=1500,
        funding_account_id="account-2",
        funding_amount=200,
        over_under_decision="carry",
        idempotency_key="statement-payment-0001",
    )

    assert statement.statement_balance == 2000
    assert statement.carry_forward_disabled is True
    assert statement.carry_forward_note == "Bank treats this as external balance only"
    assert statement.manual_close_actionable is True
    assert statement.reminder_disposition == "user_suppressed"
    assert statement.reminder_state == "suppressed"
    assert statement.recommendation_allowed is False
    assert carry_request.disabled is True
    assert payment.mode == "custom"
    assert payment.funding_amount == 200
    assert payment.over_under_decision == "carry"
    assert payment.idempotency_key == "statement-payment-0001"


def test_account_repo_serializes_credit_card_metrics() -> None:
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Red",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("5000.00"),
        statement_day=12,
        payment_due_day=28,
        autopay_mode="statement_balance",
        minimum_payment_rule="issuer_default",
    )

    payload = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._to_account_dict(
        account,
        _balance_view("-1250.00"),
    )

    assert payload["type"] == "credit_card"
    assert "subtype" not in payload
    assert payload["credit_card"] is not None
    assert payload["credit_card"]["available_credit"] == 3750.0
    assert payload["credit_card"]["utilization_pct"] == 25.0


@pytest.mark.asyncio
async def test_account_create_loads_credit_card_relation_before_serializing(
    monkeypatch,
) -> None:
    account_id = uuid.uuid4()
    ledger_id = uuid.uuid4()
    refresh_calls: list[tuple[AccountModel, list[str]]] = []

    class _Session:
        def add(self, account):
            account.id = account_id

        async def flush(self):
            return None

        async def refresh(self, account, *, attribute_names):
            account.credit_card_profile = None
            refresh_calls.append((account, attribute_names))

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    async def _resolve_ledger_id(_self, _session):
        return ledger_id

    async def _name_available(_self, _session, **_kwargs):
        return None

    async def _balance_views(_self, _session, accounts):
        return {accounts[0].id: _balance_view("100.00")}

    async def _statement_summaries(_self, _session, accounts):
        return {accounts[0].id: None}

    monkeypatch.setattr(
        "vestry.ledger.repositories.account.session_scope",
        _fake_session_scope,
    )
    monkeypatch.setattr(
        LedgerAccountRepository, "_resolve_ledger_id", _resolve_ledger_id
    )
    monkeypatch.setattr(
        LedgerAccountRepository,
        "_ensure_account_name_available",
        _name_available,
    )
    monkeypatch.setattr(
        LedgerAccountRepository,
        "_balance_views_for_accounts_batch",
        _balance_views,
    )
    monkeypatch.setattr(
        LedgerAccountRepository,
        "_statement_summary_for_accounts_batch",
        _statement_summaries,
    )

    result = await LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).create_account(
        name="Daily account",
        currency_code="USD",
        opening_balance=100,
    )

    assert result["id"] == str(account_id)
    assert result["credit_card"] is None
    assert len(refresh_calls) == 1
    assert refresh_calls[0][0].id == account_id
    assert refresh_calls[0][1] == ["credit_card_profile"]


@pytest.mark.asyncio
async def test_account_repo_accepts_null_credit_card_for_standard_update(
    monkeypatch,
) -> None:
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC One",
        type="asset",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="generic",
        card_last4="1234",
        is_system=False,
    )

    class _ScalarResult:
        def first(self):
            return account

    class _ExecuteResult:
        def scalars(self):
            return _ScalarResult()

    class _Session:
        async def execute(self, _stmt):
            return _ExecuteResult()

        async def flush(self):
            return None

    @asynccontextmanager
    async def _fake_session_scope():
        yield _Session()

    async def _fake_balance_views(_self, _session, accounts):
        return {accounts[0].id: _balance_view("0")}

    async def _fake_statement_summaries(_self, _session, accounts):
        return {accounts[0].id: []}

    async def _fake_last_activity(_self, _session, account_ids):
        return dict.fromkeys(account_ids)

    monkeypatch.setattr(
        "vestry.ledger.repositories.account.session_scope", _fake_session_scope
    )
    monkeypatch.setattr(
        "vestry.ledger.repositories.account.lock_ledger_accounts_for_write",
        lambda *_args, **_kwargs: _async_value({account.id: account}),
    )
    monkeypatch.setattr(
        LedgerAccountRepository,
        "_balance_views_for_accounts_batch",
        _fake_balance_views,
    )
    monkeypatch.setattr(
        LedgerAccountRepository,
        "_statement_summary_for_accounts_batch",
        _fake_statement_summaries,
    )
    monkeypatch.setattr(
        LedgerAccountRepository,
        "_last_activity_date_by_account_ids",
        _fake_last_activity,
    )

    payload = await LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    ).update_account(
        account_id=str(account_id),
        card_network="unionpay",
        card_last4="3197",
        credit_card=None,
    )

    assert payload is not None
    assert payload["card_network"] == "unionpay"
    assert payload["card_last4"] == "3197"
    assert "subtype" not in payload
    assert payload["credit_card"] is None


@pytest.mark.asyncio
async def test_account_repo_accepts_asset_default_funding_account_in_same_ledger() -> (
    None
):
    ledger_id = uuid.uuid4()
    funding = AccountModel(
        id=uuid.uuid4(),
        ledger_id=ledger_id,
        name="Checking",
        type="asset",
        currency="HKD",
        is_system=False,
    )

    class _Session:
        async def get(self, model, key):
            assert model is AccountModel
            assert key == funding.id
            return funding

    await LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._validate_default_funding_account_id(
        _Session(),
        ledger_id=ledger_id,
        funding_account_id=funding.id,
    )


@pytest.mark.asyncio
async def test_account_repo_rejects_invalid_default_funding_account() -> None:
    ledger_id = uuid.uuid4()
    funding = AccountModel(
        id=uuid.uuid4(),
        ledger_id=ledger_id,
        name="Credit line",
        type="liability",
        currency="HKD",
        is_system=False,
    )

    class _Session:
        async def get(self, model, key):
            assert model is AccountModel
            assert key == funding.id
            return funding

    with pytest.raises(ValueError, match="must be an asset account"):
        await LedgerAccountRepository(
            market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
        )._validate_default_funding_account_id(
            _Session(),
            ledger_id=ledger_id,
            funding_account_id=funding.id,
        )


@pytest.mark.asyncio
async def test_account_repo_accepts_cross_currency_card_funding_account() -> None:
    ledger_id = uuid.uuid4()
    funding = AccountModel(
        id=uuid.uuid4(),
        ledger_id=ledger_id,
        name="USD Checking",
        type="asset",
        currency="USD",
        is_system=False,
    )

    class _Session:
        async def get(self, model, key):
            assert model is AccountModel
            assert key == funding.id
            return funding

    await LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._validate_default_funding_account_id(
        _Session(),
        ledger_id=ledger_id,
        funding_account_id=funding.id,
    )


def test_account_repo_serializes_credit_card_metrics_for_negative_liability_balance():
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Red",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("10000.00"),
        statement_day=12,
        payment_due_day=28,
        autopay_mode="statement_balance",
        minimum_payment_rule="fixed_amount",
        minimum_payment_fixed_amount=Decimal("500.00"),
    )

    payload = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._to_account_dict(
        account,
        _balance_view("-1123.69"),
    )

    assert payload["credit_card"] is not None
    assert payload["credit_card"]["minimum_payment_fixed_amount"] == 500.0
    assert payload["credit_card"]["available_credit"] == pytest.approx(8876.31)
    assert payload["credit_card"]["utilization_pct"] == pytest.approx(11.2369)


def test_account_repo_treats_positive_credit_card_balance_as_card_credit() -> None:
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Red",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("10000.00"),
        statement_day=12,
        payment_due_day=28,
        autopay_mode="statement_balance",
        minimum_payment_rule="issuer_default",
    )

    payload = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._to_account_dict(
        account,
        _balance_view("123.69"),
    )

    assert payload["credit_card"] is not None
    assert payload["credit_card"]["available_credit"] == pytest.approx(10123.69)
    assert payload["credit_card"]["utilization_pct"] == 0.0


def test_account_repo_counts_remaining_installments_in_credit_exposure() -> None:
    account_id = uuid.uuid4()
    account = AccountModel(
        id=account_id,
        ledger_id=uuid.uuid4(),
        name="HSBC Travel",
        type="credit_card",
        currency="HKD",
        opening_balance=Decimal("0"),
        include_in_net_worth=True,
        display_order=0,
        notes=None,
        card_network="visa",
    )
    account.credit_card_profile = CreditCardProfileModel(
        account_id=account_id,
        issuer="HSBC",
        credit_limit=Decimal("10000.00"),
        statement_day=16,
        payment_due_day=8,
        autopay_mode="statement_balance",
        minimum_payment_rule="issuer_default",
    )

    payload = LedgerAccountRepository(
        market_data_provider=CONSTRUCTION_ONLY_MARKET_DATA_PROVIDER
    )._to_account_dict(
        account,
        _balance_view("-123.69", installment_outstanding="5923.00"),
    )

    assert Decimal(payload["current_balance"]) == Decimal("-6046.69")
    assert payload["credit_card"] is not None
    assert payload["credit_card"]["installment_outstanding_amount"] == 5923.0
    assert payload["credit_card"]["total_exposure_amount"] == pytest.approx(6046.69)
    assert payload["credit_card"]["available_credit"] == pytest.approx(3953.31)
    assert payload["credit_card"]["utilization_pct"] == pytest.approx(60.4669)


def test_credit_card_statement_summary_applies_correction_without_changing_spend() -> (
    None
):
    summary = compute_credit_card_statement_summary(
        currency="USD",
        statement_day=16,
        payment_due_day=8,
        as_of=date(2026, 4, 28),
        flows=[
            {
                "date": date(2026, 4, 16),
                "card_amount_signed": Decimal("-1249.57"),
                "card_currency": "USD",
                "entry_kind": "expense",
            },
            {
                "date": date(2026, 4, 22),
                "card_amount_signed": Decimal("374.30"),
                "card_currency": "USD",
                "entry_kind": "reconciliation",
            },
            {
                "date": date(2026, 4, 22),
                "card_amount_signed": Decimal("-475.00"),
                "card_currency": "USD",
                "entry_kind": "subscription_charge",
            },
            {
                "date": date(2026, 4, 27),
                "card_amount_signed": Decimal("-237.50"),
                "card_currency": "USD",
                "entry_kind": "expense",
            },
        ],
        opening_owed=Decimal("0.00"),
        first_cycle_start=date(2026, 4, 16),
    )

    assert summary is not None
    assert summary["next_statement_cycle_start"] == "2026-04-16"
    assert summary["next_statement_cycle_end"] == "2026-05-16"
    assert summary["next_statement_amount"] == pytest.approx(1587.77)
    assert summary["next_statement_new_charges"] == pytest.approx(1962.07)


def test_credit_card_statement_summary_includes_carryover_in_headline() -> None:
    # Prior unpaid balance carries into the open-cycle headline (B / current
    # balance), but "this cycle new" reflects only the open cycle's net charges.
    summary = compute_credit_card_statement_summary(
        currency="USD",
        statement_day=16,
        payment_due_day=8,
        as_of=date(2026, 3, 1),
        flows=[
            {
                "date": date(2026, 2, 20),
                "card_amount_signed": Decimal("-150.00"),
                "card_currency": "USD",
                "entry_kind": "expense",
            },
        ],
        opening_owed=Decimal("1000.00"),
        first_cycle_start=date(2026, 1, 16),
    )

    assert summary is not None
    assert summary["next_statement_cycle_start"] == "2026-02-16"
    assert summary["next_statement_cycle_end"] == "2026-03-16"
    assert summary["next_statement_amount"] == pytest.approx(1150.0)
    assert summary["next_statement_new_charges"] == pytest.approx(150.0)


def test_credit_card_statement_summary_returns_none_without_due_day() -> None:
    assert (
        compute_credit_card_statement_summary(
            currency="USD",
            statement_day=16,
            payment_due_day=None,
            as_of=date(2026, 4, 28),
            flows=[],
            opening_owed=Decimal("0.00"),
            first_cycle_start=date(2026, 4, 16),
        )
        is None
    )


def test_credit_card_statement_window_advances_on_exact_closing_date() -> None:
    assert current_credit_card_statement_window(16, date(2026, 5, 16)) == (
        date(2026, 5, 16),
        date(2026, 6, 16),
    )
