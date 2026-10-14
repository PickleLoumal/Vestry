"""Handlers for read-only ledger snapshot tools."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from vestry.application.services.category_tools import read_categories
from vestry.application.services.ledger_read_contract import (
    LedgerAccountsReadResponse,
    LedgerCardStatementHistoryReadResponse,
    LedgerCreditCardPaymentOptionsReadResponse,
    LedgerInstallmentsReadResponse,
    LedgerMerchantSpendingSummaryResponse,
    LedgerSubscriptionsReadResponse,
    LedgerUpcomingPaymentsReadResponse,
)
from vestry.application.services.ledger_reads import LedgerReadService
from vestry.application.services.ledger_transaction_query_contract import (
    validate_ledger_transaction_query_result,
)
from vestry.market.tools import MarketDataProvider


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


def build_ledger_read_handlers(
    market_data_provider: MarketDataProvider,
) -> dict[str, Any]:
    def read_service() -> LedgerReadService:
        return LedgerReadService(market_data_provider=market_data_provider)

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
        result = await read_service().query_transactions(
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
            currencies_exclude=_parse_optional_string_list(
                arguments.get("currencies_exclude")
            ),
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
            limit=(
                int(arguments["limit"]) if arguments.get("limit") is not None else None
            ),
            exclude_from_ei=arguments.get("exclude_from_ei"),
            exclude_from_budget=arguments.get("exclude_from_budget"),
            include_reporting_amount=arguments.get("include_reporting_amount", False),
            include_items=arguments.get("include_items", False),
        )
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
            result = validate_ledger_transaction_query_result(result)
        return result

    async def ledger_accounts_read(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await read_service().accounts_summary()
        result = LedgerAccountsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return result

    async def ledger_merchant_spending_summary(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = await read_service().merchant_spending_summary(
            as_of=date.fromisoformat(str(arguments["as_of"])),
            start_date=date.fromisoformat(str(arguments["start_date"])),
            end_date=_parse_optional_date(arguments.get("end_date")),
            account_ids=_parse_optional_string_list(arguments.get("account_ids")),
            category_ids=_parse_optional_string_list(arguments.get("category_ids")),
            currencies=_parse_optional_string_list(arguments.get("currencies")),
            cursor=arguments.get("cursor"),
            limit=int(arguments.get("limit") or 20),
        )
        result = LedgerMerchantSpendingSummaryResponse.model_validate(
            result
        ).model_dump(mode="json")
        return result

    async def ledger_installments_read(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await read_service().installments_summary(
            active_only=arguments.get("active_only", False),
        )
        return LedgerInstallmentsReadResponse.model_validate(result).model_dump(
            mode="json"
        )

    async def ledger_subscriptions_read(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await read_service().subscriptions_summary(
            active_only=bool(arguments.get("active_only", True)),
            as_of=date.fromisoformat(str(arguments["as_of"])),
        )
        result = LedgerSubscriptionsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return result

    async def ledger_card_statement_read(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await read_service().card_statements(
            account_id=arguments.get("account_id")
        )
        result = LedgerCardStatementHistoryReadResponse.model_validate(
            result
        ).model_dump(mode="json")
        return result

    async def ledger_credit_card_payment_options_read(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required")
        result = await read_service().credit_card_payment_options(
            account_id=arguments.get("account_id"),
            as_of=date.fromisoformat(raw_as_of),
        )
        result = LedgerCreditCardPaymentOptionsReadResponse.model_validate(
            result
        ).model_dump(mode="json")
        return result

    async def ledger_upcoming_payments_read(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        raw_as_of = str(arguments.get("as_of") or "").strip()
        if not raw_as_of:
            raise ValueError("as_of is required")
        result = await read_service().upcoming_payments(
            as_of=date.fromisoformat(raw_as_of),
            horizon_days=int(arguments.get("horizon_days", 7)),
            include_overdue=bool(arguments.get("include_overdue", True)),
            source_types=_parse_optional_string_list(arguments.get("source_types")),
        )
        result = LedgerUpcomingPaymentsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return result

    return {
        "ledger_transactions_query": ledger_transactions_query,
        "ledger_accounts_read": ledger_accounts_read,
        "ledger_categories_read": read_categories,
        "ledger_merchant_spending_summary": ledger_merchant_spending_summary,
        "ledger_subscriptions_read": ledger_subscriptions_read,
        "ledger_installments_read": ledger_installments_read,
        "ledger_card_statement_read": ledger_card_statement_read,
        "ledger_credit_card_payment_options_read": (
            ledger_credit_card_payment_options_read
        ),
        "ledger_upcoming_payments_read": ledger_upcoming_payments_read,
    }
