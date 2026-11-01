"""
Pure journal/money contracts plus journal-entry construction helpers.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from vestry.ledger.currencies import (
    normalize_currency_code,
    validate_currency_amount_precision,
)

DEFAULT_BUDGET_COMPARISON_POLICY = "fixed_at_create"

JOURNAL_ENTRY_KINDS = {
    "expense",
    "income",
    "transfer",
    "foreign_purchase",
    "fx_exchange",
    "subscription_charge",
    "installment_charge",
    "adjustment",
    "reconciliation",
}

EXPENSE_ENTRY_KINDS = {
    "expense",
    "foreign_purchase",
    "subscription_charge",
    "installment_charge",
    "adjustment",
}


def _to_decimal(value: Decimal | float | int | str) -> Decimal:
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _normalize_currency(currency: str) -> str:
    return normalize_currency_code(currency)


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        currency = _normalize_currency(self.currency)
        amount = validate_currency_amount_precision(
            _to_decimal(self.amount),
            currency,
        )
        object.__setattr__(self, "amount", amount)
        object.__setattr__(self, "currency", currency)


@dataclass(frozen=True)
class BudgetComparisonSnapshot:
    original_money: Money
    comparison_money: Money
    comparison_policy: str = DEFAULT_BUDGET_COMPARISON_POLICY
    comparison_fx_rate_id: str | None = None


@dataclass(frozen=True)
class PostingSpec:
    account_id: str
    posting_role: str
    amount_signed: Decimal
    currency: str
    category_id: str | None = None


@dataclass(frozen=True)
class FxExecutionSpec:
    original_amount: Decimal
    original_currency: str
    settled_amount: Decimal
    settled_currency: str
    executed_rate: Decimal
    rate_direction: str = "settled_per_original"
    fee_amount: Decimal | None = None
    fee_currency: str | None = None
    source: str | None = None
    reference_rate: Decimal | None = None
    reference_rate_source: str | None = None
    gain_loss_amount: Decimal | None = None
    gain_loss_currency: str | None = None


@dataclass(frozen=True)
class JournalSpec:
    entry_kind: str
    occurred_at: date
    description: str
    primary_category_id: str | None
    external_ref: str | None
    tags: tuple[str, ...]
    exclude_from_budget: bool
    exclude_from_ei: bool
    status: str
    postings: list[PostingSpec]
    notes: str | None = None
    fx_execution: FxExecutionSpec | None = None


@dataclass(frozen=True)
class JournalCommand:
    entry_kind: str
    occurred_at: date
    description: str
    primary_category_id: str | None
    source_account_id: str | None
    destination_account_id: str | None
    original_money: Money
    settled_money: Money | None
    executed_fx_rate: Decimal | None
    fx_rate_source: str | None
    fx_fee_money: Money | None
    fx_fee_category_id: str | None
    external_ref: str | None
    notes: str | None = None
    tags: tuple[str, ...] = ()
    exclude_from_budget: bool = False
    exclude_from_ei: bool = False
    status: str = "posted"
    reference_fx_rate: Decimal | None = None
    reference_fx_rate_source: str | None = None
    fx_gain_loss_money: Money | None = None

    def __post_init__(self) -> None:
        entry_kind = (self.entry_kind or "").strip().lower()
        if entry_kind not in JOURNAL_ENTRY_KINDS:
            raise ValueError(f"Unsupported entry_kind: {self.entry_kind}")
        object.__setattr__(self, "entry_kind", entry_kind)
        object.__setattr__(self, "description", (self.description or "").strip())
        object.__setattr__(self, "tags", tuple(self.tags))
        if self.executed_fx_rate is not None:
            object.__setattr__(
                self, "executed_fx_rate", _to_decimal(self.executed_fx_rate)
            )
        if self.reference_fx_rate is not None:
            object.__setattr__(
                self, "reference_fx_rate", _to_decimal(self.reference_fx_rate)
            )
        object.__setattr__(self, "status", (self.status or "posted").strip().lower())


def build_budget_comparison_snapshot(
    *,
    original_money: Money,
    comparison_money: Money,
    comparison_policy: str = DEFAULT_BUDGET_COMPARISON_POLICY,
    comparison_fx_rate_id: str | None = None,
) -> BudgetComparisonSnapshot:
    normalized_policy = (
        (comparison_policy or DEFAULT_BUDGET_COMPARISON_POLICY).strip().lower()
    )
    if normalized_policy != DEFAULT_BUDGET_COMPARISON_POLICY:
        raise ValueError("comparison_policy must be fixed_at_create")
    return BudgetComparisonSnapshot(
        original_money=original_money,
        comparison_money=comparison_money,
        comparison_policy=normalized_policy,
        comparison_fx_rate_id=comparison_fx_rate_id,
    )


def build_journal_spec(
    command: JournalCommand,
    *,
    account_currency_map: dict[str, str],
) -> JournalSpec:
    if command.entry_kind in {"transfer", "fx_exchange", "reconciliation"}:
        return _build_transfer_like_spec(
            command, account_currency_map=account_currency_map
        )
    return _build_single_account_spec(
        command, account_currency_map=account_currency_map
    )


def _build_single_account_spec(
    command: JournalCommand,
    *,
    account_currency_map: dict[str, str],
) -> JournalSpec:
    account_id = command.source_account_id or command.destination_account_id
    if not account_id:
        raise ValueError("source_account_id is required")

    account_currency = _account_currency(account_id, account_currency_map)
    settled_money = command.settled_money or command.original_money
    _assert_currency_matches_account(
        account_currency=account_currency,
        posting_currency=settled_money.currency,
    )

    posting_role = (
        "settlement" if command.entry_kind in EXPENSE_ENTRY_KINDS else "primary"
    )
    signed_amount = settled_money.amount
    if command.entry_kind in EXPENSE_ENTRY_KINDS:
        signed_amount = -signed_amount

    postings = [
        PostingSpec(
            account_id=account_id,
            posting_role=posting_role,
            amount_signed=signed_amount,
            currency=settled_money.currency,
            category_id=None,
        )
    ]

    if command.fx_fee_money is not None:
        _assert_currency_matches_account(
            account_currency=account_currency,
            posting_currency=command.fx_fee_money.currency,
        )
        postings.append(
            PostingSpec(
                account_id=account_id,
                posting_role="fx_fee",
                amount_signed=-command.fx_fee_money.amount,
                currency=command.fx_fee_money.currency,
                category_id=command.fx_fee_category_id,
            )
        )

    fx_execution = _build_fx_execution(command)
    return JournalSpec(
        entry_kind=command.entry_kind,
        occurred_at=command.occurred_at,
        description=command.description,
        notes=command.notes,
        primary_category_id=command.primary_category_id,
        external_ref=command.external_ref,
        tags=command.tags,
        exclude_from_budget=command.exclude_from_budget,
        exclude_from_ei=command.exclude_from_ei,
        status=command.status,
        postings=postings,
        fx_execution=fx_execution,
    )


def _build_transfer_like_spec(
    command: JournalCommand,
    *,
    account_currency_map: dict[str, str],
) -> JournalSpec:
    if not command.source_account_id or not command.destination_account_id:
        raise ValueError("source_account_id and destination_account_id are required")

    source_currency = _account_currency(command.source_account_id, account_currency_map)
    source_money = command.original_money
    if command.entry_kind in {"transfer", "reconciliation"}:
        destination_money = command.settled_money or command.original_money
    else:
        if command.settled_money is None:
            raise ValueError("settled_money is required for fx_exchange")
        destination_money = command.settled_money

    destination_currency = _account_currency(
        command.destination_account_id,
        account_currency_map,
    )
    _assert_currency_matches_account(
        account_currency=source_currency,
        posting_currency=source_money.currency,
    )
    _assert_currency_matches_account(
        account_currency=destination_currency,
        posting_currency=destination_money.currency,
    )

    postings = [
        PostingSpec(
            account_id=command.source_account_id,
            posting_role="source",
            amount_signed=-source_money.amount,
            currency=source_money.currency,
            category_id=None,
        ),
        PostingSpec(
            account_id=command.destination_account_id,
            posting_role="destination",
            amount_signed=destination_money.amount,
            currency=destination_money.currency,
            category_id=None,
        ),
    ]

    if command.fx_fee_money is not None:
        _assert_currency_matches_account(
            account_currency=source_currency,
            posting_currency=command.fx_fee_money.currency,
        )
        postings.append(
            PostingSpec(
                account_id=command.source_account_id,
                posting_role="transfer_fee",
                amount_signed=-command.fx_fee_money.amount,
                currency=command.fx_fee_money.currency,
                category_id=command.fx_fee_category_id,
            )
        )

    fx_execution = _build_fx_execution(command)
    return JournalSpec(
        entry_kind=command.entry_kind,
        occurred_at=command.occurred_at,
        description=command.description,
        notes=command.notes,
        primary_category_id=command.primary_category_id,
        external_ref=command.external_ref,
        tags=command.tags,
        exclude_from_budget=command.exclude_from_budget,
        exclude_from_ei=command.exclude_from_ei,
        status=command.status,
        postings=postings,
        fx_execution=fx_execution,
    )


def _build_fx_execution(command: JournalCommand) -> FxExecutionSpec | None:
    settled_money = command.settled_money or command.original_money
    has_cross_currency = command.original_money.currency != settled_money.currency
    has_explicit_fx = command.executed_fx_rate is not None
    if not has_cross_currency and not has_explicit_fx:
        return None
    if command.executed_fx_rate is None:
        raise ValueError("executed_fx_rate is required for FX settlement events")
    return FxExecutionSpec(
        original_amount=command.original_money.amount,
        original_currency=command.original_money.currency,
        settled_amount=settled_money.amount,
        settled_currency=settled_money.currency,
        executed_rate=command.executed_fx_rate,
        fee_amount=command.fx_fee_money.amount
        if command.fx_fee_money is not None
        else None,
        fee_currency=command.fx_fee_money.currency
        if command.fx_fee_money is not None
        else None,
        source=command.fx_rate_source or "explicit_execution",
        reference_rate=command.reference_fx_rate,
        reference_rate_source=command.reference_fx_rate_source,
        gain_loss_amount=(
            command.fx_gain_loss_money.amount
            if command.fx_gain_loss_money is not None
            else None
        ),
        gain_loss_currency=(
            command.fx_gain_loss_money.currency
            if command.fx_gain_loss_money is not None
            else None
        ),
    )


def _account_currency(account_id: str, account_currency_map: dict[str, str]) -> str:
    currency = account_currency_map.get(account_id)
    if currency is None:
        raise ValueError(f"Missing default currency for account {account_id}")
    return _normalize_currency(currency)


def _assert_currency_matches_account(
    *,
    account_currency: str,
    posting_currency: str,
) -> None:
    normalized_posting = _normalize_currency(posting_currency)
    if account_currency != normalized_posting:
        raise ValueError("Posting currency must match the account default currency")
