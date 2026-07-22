"""Handlers for read-only ledger snapshot tools."""

from __future__ import annotations

from datetime import date
from typing import Any

from vestry.application.services.ledger_reads import LedgerReadService
from vestry.orchestrator.tools.evidence import _attach_evidence
from vestry.presentation.schemas.ledger_reads import (
    LedgerAccountsReadResponse,
    LedgerCardStatementReadResponse,
    LedgerRecentSpendingReadResponse,
    LedgerSubscriptionsReadResponse,
    LedgerUpcomingPaymentsReadResponse,
)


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
    async def ledger_recent_spending_read(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await LedgerReadService().recent_spending(
            limit=int(arguments.get("limit") or 20),
            start_date=_parse_optional_date(arguments.get("start_date")),
            end_date=_parse_optional_date(arguments.get("end_date")),
            account_id=arguments.get("account_id"),
            category_id=arguments.get("category_id"),
            category_names=_parse_optional_string_list(arguments.get("category_names")),
            match_query=arguments.get("match_query"),
            period=str(arguments.get("period") or "this_week"),
        )
        result = LedgerRecentSpendingReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return _attach_evidence("ledger_recent_spending_read", result)

    async def ledger_accounts_read(_arguments: dict[str, Any]) -> dict[str, Any]:
        result = await LedgerReadService().accounts_summary()
        result = LedgerAccountsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return _attach_evidence("ledger_accounts_read", result)

    async def ledger_subscriptions_read(arguments: dict[str, Any]) -> dict[str, Any]:
        result = await LedgerReadService().subscriptions_summary(
            active_only=bool(arguments.get("active_only", True))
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

    async def ledger_upcoming_payments_read(
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        result = await LedgerReadService().upcoming_payments(
            horizon_days=int(arguments.get("horizon_days") or 7),
            include_overdue=bool(arguments.get("include_overdue", True)),
            source_types=_parse_optional_string_list(arguments.get("source_types")),
        )
        result = LedgerUpcomingPaymentsReadResponse.model_validate(result).model_dump(
            mode="json"
        )
        return _attach_evidence("ledger_upcoming_payments_read", result)

    return {
        "ledger_recent_spending_read": ledger_recent_spending_read,
        "ledger_accounts_read": ledger_accounts_read,
        "ledger_subscriptions_read": ledger_subscriptions_read,
        "ledger_card_statement_read": ledger_card_statement_read,
        "ledger_upcoming_payments_read": ledger_upcoming_payments_read,
    }
