"""Handlers for read-only ledger snapshot tools."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from vestry.application.services.ledger_read_contract import (
    LedgerAccountsReadResponse,
    LedgerCardStatementReadResponse,
    LedgerCreditCardPaymentOptionsReadResponse,
    LedgerMerchantSpendingSummaryResponse,
    LedgerSubscriptionsReadResponse,
    LedgerUpcomingPaymentsReadResponse,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.ledger_transaction_query_contract import (
    validate_ledger_transaction_query_result,
)
from vestry.orchestrator.tools.evidence import _attach_evidence


def _parse_optional_string_list(value: Any) -> list[str] | None:
    if value is None or value == "":
        return None
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else None


def _parse_optional_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def build_ledger_read_handlers() -> dict[str, Any]:
    async def ledger_transactions_query(arguments: dict[str, Any]) -> dict[str, Any]:
        requested_sort_by = str(arguments.get("sort_by") or "transaction_date")
        requested_currencies = _parse_optional_string_list(
            arguments.get("currencies_any")
        )
        cross_currency_amount_sort_fallback = bool(
            requested_sort_by == "amount"
            and len(requested_currencies or []) != 1
            and arguments.get("amount_min") is None
            and arguments.get("amount_max") is None
        )
        effective_sort_by = (
            "transaction_date"
            if cross_currency_amount_sort_fallback
            else requested_sort_by
        )
        result = await LedgerReadService().query_transactions(
            as_of=date.fromisoformat(str(arguments["as_of"])),
            start_date=_parse_optional_date(arguments.get("start_date")),
            end_date=_parse_optional_date(arguments.get("end_date")),
            transaction_types=_parse_optional_string_list(
                arguments.get("transaction_types")
            ),
            text_query=arguments.get("text_query"),
            text_match=str(arguments.get("text_match") or "contains"),
            account_ids_any=_parse_optional_string_list(
                arguments.get("account_ids_any")
            ),
            category_ids_any=_parse_optional_string_list(
                arguments.get("category_ids_any")
            ),
            tags_any=_parse_optional_string_list(arguments.get("tags_any")),
            currencies_any=requested_currencies,
            amount_min=(
                Decimal(str(arguments["amount_min"]))
                if arguments.get("amount_min") is not None
                else None
            ),
            amount_max=(
                Decimal(str(arguments["amount_max"]))
                if arguments.get("amount_max") is not None
                else None
            ),
            sort_by=effective_sort_by,
            sort_direction=str(arguments.get("sort_direction") or "desc"),
            cursor=arguments.get("cursor"),
            limit=int(arguments.get("limit") or 50),
        )
        result = validate_ledger_transaction_query_result(result)
        if cross_currency_amount_sort_fallback:
            result["query_adjustments"] = [
                {
                    "code": "cross_currency_amount_sort_replaced",
                    "requested_sort_by": "amount",
                    "effective_sort_by": "transaction_date",
                    "reason": (
                        "Amounts in different currencies are not directly comparable."
                    ),
                }
            ]
            result["summary_text"] = (
                f"{result['summary_text']} Cross-currency amount sorting was replaced "
                "with transaction-date sorting; amounts remain grouped by their "
                "original currencies."
            )
        return _attach_evidence("ledger_transactions_query", result)

    async def ledger_accounts_read(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await LedgerReadService().accounts_summary()
        result = LedgerAccountsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return _attach_evidence("ledger_accounts_read", result)

    async def ledger_merchant_spending_summary(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_thresholds = arguments.get("small_charge_max_by_currency")
        thresholds = (
            {
                str(currency): Decimal(str(amount))
                for currency, amount in raw_thresholds.items()
            }
            if isinstance(raw_thresholds, Mapping)
            else None
        )
        result = await LedgerReadService().merchant_spending_summary(
            as_of=date.fromisoformat(str(arguments["as_of"])),
            start_date=date.fromisoformat(str(arguments["start_date"])),
            end_date=_parse_optional_date(arguments.get("end_date")),
            account_ids=_parse_optional_string_list(arguments.get("account_ids")),
            category_ids=_parse_optional_string_list(
                arguments.get("category_ids")
            ),
            currencies=_parse_optional_string_list(arguments.get("currencies")),
            small_charge_max_by_currency=thresholds,
            cursor=arguments.get("cursor"),
            limit=int(arguments.get("limit") or 20),
        )
        result = LedgerMerchantSpendingSummaryResponse.model_validate(
            result
        ).model_dump(mode="json")
        return _attach_evidence("ledger_merchant_spending_summary", result)

    async def ledger_subscriptions_read(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await LedgerReadService().subscriptions_summary(
            active_only=bool(arguments.get("active_only", True)),
            as_of=date.fromisoformat(str(arguments["as_of"])),
        )
        result = LedgerSubscriptionsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return _attach_evidence("ledger_subscriptions_read", result)

    async def ledger_card_statement_read(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await LedgerReadService().card_statement_preview(
            account_id=arguments.get("account_id")
        )
        result = LedgerCardStatementReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return _attach_evidence("ledger_card_statement_read", result)

    async def ledger_credit_card_payment_options_read(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required")
        result = await LedgerReadService().credit_card_payment_options(
            account_id=arguments.get("account_id"),
            as_of=date.fromisoformat(raw_as_of),
        )
        result = LedgerCreditCardPaymentOptionsReadResponse.model_validate(
            result
        ).model_dump(mode="json")
        return _attach_evidence(
            "ledger_credit_card_payment_options_read",
            result,
        )

    async def ledger_upcoming_payments_read(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required")
        result = await LedgerReadService().upcoming_payments(
            as_of=date.fromisoformat(raw_as_of),
            horizon_days=int(arguments.get("horizon_days") or 7),
            include_overdue=bool(arguments.get("include_overdue", True)),
            source_types=_parse_optional_string_list(arguments.get("source_types")),
        )
        result = LedgerUpcomingPaymentsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return _attach_evidence("ledger_upcoming_payments_read", result)

    return {
        "ledger_transactions_query": ledger_transactions_query,
        "ledger_accounts_read": ledger_accounts_read,
        "ledger_merchant_spending_summary": ledger_merchant_spending_summary,
        "ledger_subscriptions_read": ledger_subscriptions_read,
        "ledger_card_statement_read": ledger_card_statement_read,
        "ledger_credit_card_payment_options_read": (
            ledger_credit_card_payment_options_read
        ),
        "ledger_upcoming_payments_read": ledger_upcoming_payments_read,
    }
