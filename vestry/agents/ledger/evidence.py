"""Structured evidence for ledger read tools."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any

from vestry.attribution.tool_evidence import (
    EvidenceObservation,
)
from vestry.attribution.tool_evidence import (
    materialize_observations as _materialize_observations,
)


def _coerce_decimal(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = (
            value
            if isinstance(value, Decimal)
            else Decimal(str(value).replace(",", ""))
        )
    except (InvalidOperation, TypeError, ValueError):
        return None
    return result if result.is_finite() else None


def _fmt_currency(amount: Decimal, currency: str) -> str:
    return f"{currency} {amount:,.2f}"


def _add_currency_evidence(
    rows: list[dict[str, Any]],
    *,
    label: str,
    value: Any,
    currency: str,
    locator: str,
    api_endpoint: str,
    calculation_method: str,
    group: str,
    source: str = "ledger",
    kind: str = "metric",
    metadata: dict[str, Any] | None = None,
) -> None:
    numeric = _coerce_decimal(value)
    if numeric is None:
        return
    rows.append(
        {
            "source": source,
            "kind": kind,
            "label": label,
            "numeric_value": numeric,
            "display_value": _fmt_currency(numeric, currency),
            "unit": "currency",
            "currency": currency,
            "scope": "user_financial",
            "locator": locator,
            "api_endpoint": api_endpoint,
            "calculation_method": calculation_method,
            "confidence": 1.0,
            "group": group,
            "metadata": metadata,
        }
    )


def _safe_name(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    return text or fallback


def _clean_metadata(raw: dict[str, Any]) -> dict[str, Any] | None:
    cleaned = {key: value for key, value in raw.items() if value not in (None, "")}
    return cleaned or None


def _recent_spending_summary_metadata(
    payload: dict[str, Any],
    *,
    currency: str,
    count: Any,
) -> dict[str, Any] | None:
    period = payload.get("period")
    match = payload.get("match")
    period_meta = period if isinstance(period, dict) else {}
    match_meta = match if isinstance(match, dict) else {}
    return _clean_metadata(
        {
            "metric_type": "recent_spending_total",
            "currency": currency,
            "transaction_count": count,
            "period_mode": str(period_meta.get("mode") or "").strip(),
            "period_start_date": str(period_meta.get("start_date") or "").strip(),
            "period_end_date": str(period_meta.get("end_date") or "").strip(),
            "timezone": str(period_meta.get("timezone") or "").strip(),
            "match_query": str(match_meta.get("query") or "").strip(),
            "matched_count": match_meta.get("matched_count"),
        }
    )


def extract_recent_spending_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for idx, total in enumerate(payload.get("currency_totals") or []):
        if not isinstance(total, dict):
            continue
        currency = str(total.get("currency") or "")
        _add_currency_evidence(
            rows,
            label=f"Recent spending total ({currency})",
            value=total.get("amount"),
            currency=currency,
            locator=f"currency_totals.{idx}.amount",
            api_endpoint="GET /transactions/recent-spending",
            calculation_method=(
                "Sum of read-only expense transactions in the requested period"
            ),
            group="recent_spending_summary",
            metadata=_recent_spending_summary_metadata(
                payload,
                currency=currency,
                count=total.get("count"),
            ),
        )

    for idx, item in enumerate(payload.get("items") or []):
        if not isinstance(item, dict):
            continue
        currency = str(item.get("currency") or "")
        description = _safe_name(item.get("description"), "Expense")
        tx_date = str(item.get("transaction_date") or "").strip()
        account_name = _safe_name(
            item.get("source_account") or item.get("destination_account"),
            "",
        )
        account_id = str(
            item.get("source_account_id") or item.get("destination_account_id") or ""
        ).strip()
        metadata = _clean_metadata(
            {
                "transaction_id": str(
                    item.get("id") or item.get("transaction_id") or ""
                ).strip(),
                "transaction_description": description,
                "transaction_type": "expense",
                "transaction_date": tx_date,
                "account_id": account_id,
                "account_name": account_name,
                "category": str(item.get("category") or "").strip(),
                "category_id": str(item.get("category_id") or "").strip(),
            }
        )
        label = f"{description} expense"
        if tx_date:
            label = f"{label} ({tx_date})"
        _add_currency_evidence(
            rows,
            label=label,
            value=item.get("amount"),
            currency=currency,
            locator=f"items.{idx}.amount",
            api_endpoint="GET /transactions/recent-spending",
            calculation_method="Ledger expense transaction amount",
            group="recent_spending_items",
            metadata=metadata,
        )

    return _materialize_observations(rows)


def extract_accounts_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for idx, account in enumerate(payload.get("accounts") or []):
        if not isinstance(account, dict):
            continue
        name = _safe_name(account.get("name"), "Account")
        currency = str(account.get("currency_code") or "")
        _add_currency_evidence(
            rows,
            label=f"{name} account balance",
            value=account.get("current_balance"),
            currency=currency,
            locator=f"accounts.{idx}.current_balance",
            api_endpoint="GET /accounts/read-summary",
            calculation_method="Ledger account current balance",
            group="accounts",
        )

        repayment = account.get("repayment_summary")
        if isinstance(repayment, dict):
            is_forecast = (
                repayment.get("amount_kind") == "open_cycle_forecast"
                or repayment.get("recommendation_allowed") is False
                or repayment.get("status") == "forecast"
                or repayment.get("source") == "profile_forecast"
            )
            _add_currency_evidence(
                rows,
                label=(
                    f"{name} next statement forecast"
                    if is_forecast
                    else f"{name} card amount due"
                ),
                value=repayment.get("amount_due"),
                currency=str(repayment.get("currency") or currency),
                locator=f"accounts.{idx}.repayment_summary.amount_due",
                api_endpoint="GET /accounts/read-summary",
                calculation_method=(
                    "Open-cycle credit card statement forecast"
                    if is_forecast
                    else "Actionable finalized statement remaining due"
                ),
                group="card_repayment_summary",
                source="calc",
                kind="derived",
            )

    return _materialize_observations(rows)


def extract_subscriptions_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for idx, subscription in enumerate(payload.get("subscriptions") or []):
        if not isinstance(subscription, dict):
            continue
        name = _safe_name(subscription.get("name"), "Subscription")
        currency = str(subscription.get("currency") or "")
        _add_currency_evidence(
            rows,
            label=f"{name} subscription amount",
            value=subscription.get("amount"),
            currency=currency,
            locator=f"subscriptions.{idx}.amount",
            api_endpoint="GET /subscriptions/read-summary",
            calculation_method="Ledger subscription recurring amount",
            group="subscriptions",
        )

    for group_idx, duplicate_group in enumerate(payload.get("duplicate_groups") or []):
        if not isinstance(duplicate_group, dict):
            continue
        for sub_idx, subscription in enumerate(
            duplicate_group.get("subscriptions") or []
        ):
            if not isinstance(subscription, dict):
                continue
            name = _safe_name(subscription.get("name"), "Subscription")
            currency = str(subscription.get("currency") or "")
            _add_currency_evidence(
                rows,
                label=f"Duplicate candidate {name} subscription amount",
                value=subscription.get("amount"),
                currency=currency,
                locator=(
                    f"duplicate_groups.{group_idx}.subscriptions.{sub_idx}.amount"
                ),
                api_endpoint="GET /subscriptions/read-summary",
                calculation_method="Conservative duplicate subscription detection",
                group="subscription_duplicates",
                kind="derived",
            )

    return _materialize_observations(rows)


def extract_card_statement_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []
    cards = payload.get("cards")
    if not isinstance(cards, list):
        return _materialize_observations(rows)

    for idx, card in enumerate(cards):
        if not isinstance(card, dict):
            continue
        account_name = str(card.get("account_name") or "Credit card")
        currency = str(card.get("currency") or "")
        forecast = card.get("forecast")
        if isinstance(forecast, dict):
            _add_currency_evidence(
                rows,
                label=f"{account_name} next statement forecast",
                value=forecast.get("statement_amount"),
                currency=currency,
                locator=f"cards.{idx}.forecast.statement_amount",
                api_endpoint="GET /accounts/credit-cards/statement-preview",
                calculation_method="Open-cycle credit card statement forecast",
                group="card_statement_forecast",
                source="calc",
                kind="derived",
            )
            _add_currency_evidence(
                rows,
                label=f"{account_name} open-cycle new charges",
                value=forecast.get("new_charges"),
                currency=currency,
                locator=f"cards.{idx}.forecast.new_charges",
                api_endpoint="GET /accounts/credit-cards/statement-preview",
                calculation_method="Open-cycle credit card statement forecast",
                group="card_statement_forecast",
                source="calc",
                kind="derived",
            )

        pending = card.get("pending_statement")
        if isinstance(pending, dict):
            _add_currency_evidence(
                rows,
                label=f"{account_name} pending statement remaining due",
                value=pending.get("remaining_due"),
                currency=currency,
                locator=f"cards.{idx}.pending_statement.remaining_due",
                api_endpoint="GET /accounts/credit-cards/statement-preview",
                calculation_method=(
                    "Existing closed credit card statement less recorded payments"
                ),
                group="card_statement_pending",
            )

    return _materialize_observations(rows)


def extract_upcoming_payments_read_evidence(
    payload: dict[str, Any],
) -> list[EvidenceObservation]:
    rows: list[dict[str, Any]] = []

    for idx, obligation in enumerate(payload.get("obligations") or []):
        if not isinstance(obligation, dict):
            continue
        name = _safe_name(obligation.get("name"), "Payment")
        due_date = str(obligation.get("due_date") or "").strip()
        label = f"{name} due"
        if due_date:
            label = f"{label} ({due_date})"
        _add_currency_evidence(
            rows,
            label=label,
            value=obligation.get("amount"),
            currency=str(obligation.get("currency") or ""),
            locator=f"obligations.{idx}.amount",
            api_endpoint="GET /ledgers/upcoming-payments",
            calculation_method="Upcoming payment obligation from ledger records",
            group="upcoming_payments",
        )

    for idx, summary in enumerate(payload.get("summary") or []):
        if not isinstance(summary, dict):
            continue
        currency = str(summary.get("currency") or "")
        source_type = _safe_name(summary.get("source_type"), "payment")
        _add_currency_evidence(
            rows,
            label=f"Upcoming {source_type} total ({currency})",
            value=summary.get("amount"),
            currency=currency,
            locator=f"summary.{idx}.amount",
            api_endpoint="GET /ledgers/upcoming-payments",
            calculation_method=(
                "Sum of upcoming payment obligations by source type and currency"
            ),
            group="upcoming_payments_summary",
            kind="derived",
        )

    return _materialize_observations(rows)


__all__ = [
    "extract_accounts_read_evidence",
    "extract_card_statement_read_evidence",
    "extract_recent_spending_read_evidence",
    "extract_subscriptions_read_evidence",
    "extract_upcoming_payments_read_evidence",
]
