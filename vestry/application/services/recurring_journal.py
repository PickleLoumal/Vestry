"""Journal payload builders for recurring and planning objects."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from vestry.ledger.tag_query import normalize_transaction_tags_for_write


def build_subscription_charge_payload(
    *,
    subscription_id: str,
    occurrence_key: str,
    name: str,
    amount: Decimal,
    billing_currency: str,
    settlement_account_id: str,
    settlement_currency: str,
    category_id: str | None,
    posted_date: date,
    settled_amount: Decimal | None = None,
    executed_fx_rate: Decimal | None = None,
    fx_fee_amount: Decimal | None = None,
    fx_fee_currency: str | None = None,
    fx_rate_source: str | None = None,
    tags: list[str] | None = None,
    exclude_from_budget: bool = False,
    exclude_from_ei: bool = False,
) -> dict[str, object]:
    payload = _base_expense_payload(
        source_type="subscription",
        source_id=subscription_id,
        entry_kind="subscription_charge",
        description=name,
        external_ref=occurrence_key,
        amount=amount,
        original_currency=billing_currency,
        settlement_account_id=settlement_account_id,
        settlement_currency=settlement_currency,
        category_id=category_id,
        posted_date=posted_date,
        settled_amount=settled_amount,
        executed_fx_rate=executed_fx_rate,
        fx_fee_amount=fx_fee_amount,
        fx_fee_currency=fx_fee_currency,
        fx_rate_source=fx_rate_source,
        tags=list(tags or []),
        exclude_from_budget=exclude_from_budget,
        exclude_from_ei=exclude_from_ei,
    )
    return payload


def build_installment_charge_payload(
    *,
    installment_id: str,
    name: str,
    payment_number: int,
    installments_total: int,
    installment_amount: Decimal,
    contract_currency: str,
    settlement_account_id: str,
    settlement_currency: str,
    posted_date: date,
    category_id: str | None,
    settled_amount: Decimal | None = None,
    executed_fx_rate: Decimal | None = None,
    fx_fee_amount: Decimal | None = None,
    fx_fee_currency: str | None = None,
    fx_rate_source: str | None = None,
    tags: list[str] | None = None,
    exclude_from_budget: bool = False,
    exclude_from_ei: bool = False,
) -> dict[str, object]:
    payload = _base_expense_payload(
        source_type="installment",
        source_id=installment_id,
        entry_kind="installment_charge",
        description=f"Installment: {name} ({payment_number}/{installments_total})",
        external_ref=f"installment:{installment_id}:{payment_number}",
        amount=installment_amount,
        original_currency=contract_currency,
        settlement_account_id=settlement_account_id,
        settlement_currency=settlement_currency,
        category_id=category_id,
        posted_date=posted_date,
        settled_amount=settled_amount,
        executed_fx_rate=executed_fx_rate,
        fx_fee_amount=fx_fee_amount,
        fx_fee_currency=fx_fee_currency,
        fx_rate_source=fx_rate_source,
        tags=list(tags or []),
        exclude_from_budget=exclude_from_budget,
        exclude_from_ei=exclude_from_ei,
    )
    return payload


def build_installment_fee_payload(
    *,
    installment_id: str,
    name: str,
    payment_number: int,
    installments_total: int,
    fee_amount: Decimal,
    contract_currency: str,
    settlement_account_id: str,
    settlement_currency: str,
    posted_date: date,
    settled_amount: Decimal | None = None,
    executed_fx_rate: Decimal | None = None,
    fx_rate_source: str | None = None,
) -> dict[str, object]:
    """Build the separately identifiable finance-fee portion of a payment."""

    return _base_expense_payload(
        source_type="installment_fee",
        source_id=installment_id,
        entry_kind="adjustment",
        description=(
            f"Installment fee: {name} ({payment_number}/{installments_total})"
        ),
        external_ref=f"installment_fee:{installment_id}:{payment_number}",
        amount=fee_amount,
        original_currency=contract_currency,
        settlement_account_id=settlement_account_id,
        settlement_currency=settlement_currency,
        category_id=None,
        posted_date=posted_date,
        settled_amount=settled_amount,
        executed_fx_rate=executed_fx_rate,
        fx_fee_amount=None,
        fx_fee_currency=None,
        fx_rate_source=fx_rate_source,
        tags=[],
        exclude_from_budget=False,
        exclude_from_ei=False,
    )


def build_installment_adjustment_payload(
    *,
    installment_id: str,
    name: str,
    total_amount: Decimal,
    currency: str,
    card_account_id: str,
    contra_account_id: str,
    posted_date: date,
) -> dict[str, object]:
    return {
        "type": "transfer",
        "amount": total_amount,
        "currency": currency.upper(),
        "entry_kind": "transfer",
        "description": f"Installment adjustment: {name}",
        "date": posted_date.isoformat(),
        "transaction_date": posted_date.isoformat(),
        "source_account_id": contra_account_id,
        "destination_account_id": card_account_id,
        "source_type": "installment",
        "source_id": installment_id,
        "external_ref": (
            f"installment_adjustment:{installment_id}:{posted_date.isoformat()}"
        ),
        "source_occurrence_id": (
            f"installment_adjustment:{installment_id}:{posted_date.isoformat()}"
        ),
        "exclude_from_budget": True,
        "exclude_from_ei": True,
        "tags": normalize_transaction_tags_for_write([]),
    }


def _base_expense_payload(
    *,
    source_type: str,
    source_id: str,
    entry_kind: str,
    description: str,
    external_ref: str,
    amount: Decimal,
    original_currency: str,
    settlement_account_id: str,
    settlement_currency: str,
    category_id: str | None,
    posted_date: date,
    settled_amount: Decimal | None,
    executed_fx_rate: Decimal | None,
    fx_fee_amount: Decimal | None,
    fx_fee_currency: str | None,
    fx_rate_source: str | None,
    tags: list[str],
    exclude_from_budget: bool,
    exclude_from_ei: bool,
) -> dict[str, object]:
    normalized_original_currency = original_currency.upper()
    normalized_settlement_currency = settlement_currency.upper()
    payload: dict[str, object] = {
        "type": "expense",
        "amount": settled_amount or amount,
        "currency": normalized_settlement_currency,
        "entry_kind": entry_kind,
        "description": description,
        "date": posted_date.isoformat(),
        "transaction_date": posted_date.isoformat(),
        "source_account_id": settlement_account_id,
        "category_id": category_id,
        "tags": normalize_transaction_tags_for_write(list(tags)),
        "source_type": source_type,
        "source_id": source_id,
        "external_ref": external_ref,
        "source_occurrence_id": external_ref,
        "exclude_from_budget": exclude_from_budget,
        "exclude_from_ei": exclude_from_ei,
    }

    if (
        normalized_original_currency != normalized_settlement_currency
        or settled_amount is not None
    ):
        if settled_amount is None or executed_fx_rate is None:
            raise ValueError(
                "Cross-currency recurring charges require settled_amount and "
                "executed_fx_rate"
            )
        payload.update(
            {
                "original_amount": amount,
                "original_currency": normalized_original_currency,
                "settled_amount": settled_amount,
                "settled_currency": normalized_settlement_currency,
                "executed_fx_rate": executed_fx_rate,
                "fx_rate_source": fx_rate_source,
            }
        )

    if fx_fee_amount is not None:
        payload["fx_fee_amount"] = fx_fee_amount
        payload["fx_fee_currency"] = (
            fx_fee_currency or normalized_settlement_currency
        ).upper()

    return payload
