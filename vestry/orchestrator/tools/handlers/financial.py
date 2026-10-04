"""Canonical result boundary shared by normalized financial tools."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

from pydantic_core import to_jsonable_python

from vestry.application.services.budget_history import (
    validate_budget_history_result,
)
from vestry.application.services.financial_tool_contract import (
    make_financial_query_scope,
)
from vestry.application.services.quant_tool_contract import validate_quant_tool_result
from vestry.ledger.business_date import (
    get_actor_timezone,
    ledger_business_date,
    normalize_timezone_name,
)
from vestry.ledger.repositories.analytics import LedgerAnalyticsRepository
from vestry.ledger.tenancy import get_ledger_owner_user_id
from vestry.market.tools import MarketDataProvider
from vestry.orchestrator.runtime_context import get_runtime_user_id

if TYPE_CHECKING:
    from vestry.agents.quant import QuantAgent


@dataclass(frozen=True, slots=True)
class FinancialToolContext:
    """Actor-owned financial identity resolved before a tool executes."""

    ledger_id: str
    as_of: str
    timezone: str
    reporting_currency: str


_SUMMARY_TEXT: dict[str, str] = {
    "quant_deep_scan": "Full financial health scan completed from ledger data.",
    "quant_get_balance": "Net worth and balance sheet retrieved from the ledger.",
    "quant_get_expenses": "Expense breakdown retrieved from the ledger.",
    "quant_get_income": "Income breakdown retrieved from the ledger.",
    "quant_get_cashflow": "Cash flow history retrieved from the ledger.",
    "budget_history_read": "Complete-month budget history retrieved from the ledger.",
    "quant_account_snapshot": "The selected account snapshot was retrieved.",
}

_BALANCE_CLAIM_CONSTRAINTS = [
    "Balance fields are point-in-time observations.",
    (
        "Do not claim net-worth growth, decline, or income conversion into net "
        "worth unless another dated net-worth observation with the same scope "
        "is available."
    ),
    "Installment commitments cover all outstanding installments, not amounts due in a particular payment window.",
    "Cash assets aggregate asset accounts classified as cash; this is not an inventory of physical notes and coins.",
    "Liquid assets include positive asset accounts classified as cash, marketable, unclassified or unset; restricted and illiquid assets and credit-card credit balances are excluded.",
    "Classification determines ledger inclusion, not actual withdrawal terms, fees or access. Unclassified means those liquidity properties are unknown; account names do not establish them.",
]

_CASH_FLOW_CLAIM_CONSTRAINTS = [
    (
        "Cash flow can establish income, expense, and net-saving changes; it "
        "cannot by itself establish a change in net worth."
    ),
    "Recorded income is not a completeness assessment. Low or zero income does not establish missing records or an income interruption.",
]
_EXPENSE_CLAIM_CONSTRAINTS = [
    (
        "Expense patterns do not establish motives, relationship state, "
        "psychological mechanisms, or future behavior; label any such "
        "interpretation as a hypothesis."
    ),
    "Category totals do not identify fixed commitments, recurring charges, one-off purchases or cancellable spending. A category exclusion is a conditional scenario, not a verified sustainable spending level.",
]
_CLAIM_CONSTRAINTS: dict[str, list[str]] = {
    "quant_get_balance": _BALANCE_CLAIM_CONSTRAINTS,
    "quant_deep_scan": [
        *_BALANCE_CLAIM_CONSTRAINTS,
        *_CASH_FLOW_CLAIM_CONSTRAINTS,
        *_EXPENSE_CLAIM_CONSTRAINTS,
    ],
    "quant_get_cashflow": _CASH_FLOW_CLAIM_CONSTRAINTS,
    "quant_get_expenses": _EXPENSE_CLAIM_CONSTRAINTS,
    "quant_get_income": [
        (
            "Income changes do not establish their cause unless the returned source "
            "breakdown directly identifies that cause."
        ),
    ],
}

_LEDGER_RECORD_TOOL_NAMES = frozenset(
    {
        "quant_deep_scan",
        "quant_get_balance",
        "quant_get_expenses",
        "quant_get_income",
        "quant_get_cashflow",
        "budget_history_read",
        "quant_account_snapshot",
    }
)


def _nested_mapping(payload: dict[str, Any], *path: str) -> dict[str, Any]:
    value: Any = payload
    for key in path:
        if not isinstance(value, dict):
            return {}
        value = value.get(key)
    return value if isinstance(value, dict) else {}


def _category_range(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    breakdown: dict[str, Any],
) -> tuple[dict[str, Any] | None, bool | None]:
    if tool_name not in {"quant_get_expenses", "quant_get_income"}:
        return None, None
    filters = _nested_mapping(breakdown, "filters")

    def labels(name: str) -> list[str]:
        raw = filters.get(name, arguments.get(name))
        if not isinstance(raw, list):
            return []
        normalized: list[str] = []
        seen: set[str] = set()
        for value in raw:
            label = str(value).strip()
            identity = label.casefold()
            if label and identity not in seen:
                normalized.append(label)
                seen.add(identity)
        return normalized

    match = str(
        filters.get("category_match") or arguments.get("category_match") or "exact"
    ).strip()
    view = str(
        filters.get("category_view")
        or arguments.get("category_view")
        or ("root" if match == "root" else "full_path")
    ).strip()
    return (
        {
            "include": labels("categories"),
            "exclude": labels("exclude_categories"),
            "match": match,
            "view": view,
        },
        bool(filters.get("respect_ei_exclusion", True)),
    )


async def resolve_repository_financial_tool_context(
    repository: LedgerAnalyticsRepository,
    *,
    as_of: object | None,
    require_as_of: bool = False,
) -> FinancialToolContext:
    """Resolve immutable ledger identity from one actor-scoped repository."""

    ledger_id = str(await repository.resolved_ledger_id()).strip()
    if not ledger_id:
        raise RuntimeError("normalized financial tools require a ledger identity")
    reporting_currency = str(await repository.get_reporting_currency()).strip().upper()
    if len(reporting_currency) != 3 or not reporting_currency.isalpha():
        raise RuntimeError(
            "normalized financial tools require a three-letter reporting currency"
        )
    if require_as_of and not str(as_of or "").strip():
        raise ValueError("as_of is required for a replayable financial tool scope")
    resolved_as_of = str(as_of or ledger_business_date().isoformat()).strip()
    date.fromisoformat(resolved_as_of)
    return FinancialToolContext(
        ledger_id=ledger_id,
        as_of=resolved_as_of,
        timezone=normalize_timezone_name(get_actor_timezone()),
        reporting_currency=reporting_currency,
    )


async def resolve_financial_tool_context(
    quant_agent: QuantAgent,
    *,
    as_of: object | None,
    require_as_of: bool = False,
) -> FinancialToolContext:
    """Resolve immutable ledger identity for a canonical Quant producer."""

    return await resolve_repository_financial_tool_context(
        quant_agent.sql_repo,
        as_of=as_of,
        require_as_of=require_as_of,
    )


def make_actor_financial_repository(
    *,
    market_data_provider: MarketDataProvider,
) -> LedgerAnalyticsRepository:
    """Construct the actor-scoped canonical financial read repository."""

    return LedgerAnalyticsRepository(
        market_data_provider=market_data_provider,
        owner_user_id=get_runtime_user_id() or get_ledger_owner_user_id(),
    )


async def resolve_actor_financial_tool_context(
    *,
    market_data_provider: MarketDataProvider,
    as_of: object | None,
    require_as_of: bool = False,
) -> FinancialToolContext:
    """Resolve immutable ledger identity without routing through Quant ownership."""

    repository = make_actor_financial_repository(
        market_data_provider=market_data_provider,
    )
    return await resolve_repository_financial_tool_context(
        repository,
        as_of=as_of,
        require_as_of=require_as_of,
    )


def contractualize_financial_tool_result(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    result: Any,
    context: FinancialToolContext,
) -> dict[str, Any]:
    """Validate one normalized financial result before evidence materialization."""

    if not isinstance(result, dict):
        raise TypeError("normalized financial producers must return an object")
    result = to_jsonable_python(
        result,
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )

    analysis_scope = _nested_mapping(result, "report", "meta", "analysis_scope")
    cash_flow_window = result.get("cash_flow_window")
    if not isinstance(cash_flow_window, dict):
        budget_history = _nested_mapping(result, "budget_history")
        if budget_history:
            cash_flow_window = {
                "start_date": budget_history.get("start_date"),
                "end_date": budget_history.get("end_date"),
            }
    if not isinstance(cash_flow_window, dict):
        cash_flow_window = analysis_scope.get("window")
    if not isinstance(cash_flow_window, dict):
        cash_flow_window = {}

    breakdown = _nested_mapping(result, "expense_breakdown") or _nested_mapping(
        result, "income_breakdown"
    )
    start_date = (
        str(
            cash_flow_window.get("start_date") or breakdown.get("start_date") or ""
        ).strip()
        or None
    )
    end_date = (
        str(cash_flow_window.get("end_date") or breakdown.get("end_date") or "").strip()
        or None
    )
    public_arguments = {
        key: value for key, value in arguments.items() if not str(key).startswith("_")
    }
    canonical_arguments = to_jsonable_python(
        public_arguments,
        temporal_mode="iso8601",
        timedelta_mode="iso8601",
    )
    category_range, respect_ei_exclusion = _category_range(
        tool_name=tool_name,
        arguments=canonical_arguments,
        breakdown=breakdown,
    )
    if analysis_scope:
        for key, expected in (
            ("ledger_id", context.ledger_id),
            ("reporting_currency", context.reporting_currency),
            ("timezone", context.timezone),
        ):
            if analysis_scope.get(key) != expected:
                raise ValueError(
                    f"financial analysis scope {key} differs from execution context"
                )
        respect_ei_exclusion = analysis_scope["respect_ei_exclusion"]
        if category_range is None:
            category_range = {
                "include": [],
                "exclude": [],
                "match": "exact",
                "view": analysis_scope["category_view"],
            }
    query_scope = make_financial_query_scope(
        ledger_id=context.ledger_id,
        tool_name=tool_name,
        as_of=context.as_of,
        timezone=context.timezone,
        reporting_currency=context.reporting_currency,
        arguments=canonical_arguments,
        start_date=start_date,
        end_date=end_date,
        category_range=category_range,
        respect_ei_exclusion=respect_ei_exclusion,
    )

    health = result.get("health")
    health_status = (
        str(health.get("status") or "").strip().lower()
        if isinstance(health, dict)
        else ""
    )
    availability = {
        "partial": "partial",
        "empty": "empty",
        "unavailable": "unavailable",
    }.get(health_status, "available")
    summary_text = str(result.get("summary_text") or _SUMMARY_TEXT[tool_name]).strip()
    if availability == "partial":
        summary_text = f"{summary_text} Some required data is missing."
    elif availability == "empty":
        summary_text = (
            "The ledger query succeeded with no recorded activity in the requested "
            "scope. Returned totals describe recorded activity, not proof of the "
            "user's complete real-world income or spending."
            if tool_name
            in {"quant_get_income", "quant_get_expenses", "quant_get_cashflow"}
            else (
                "No ledger records were available for this analysis."
                if tool_name in _LEDGER_RECORD_TOOL_NAMES
                else "No records were available for this analysis."
            )
        )
    elif availability == "unavailable":
        summary_text = "Financial data is currently unavailable for this analysis."

    enriched = {
        **result,
        "availability": availability,
        "query_scope": query_scope,
        "scope_fingerprint": query_scope["scope_fingerprint"],
        "summary_text": summary_text,
        "claim_constraints": _CLAIM_CONSTRAINTS.get(tool_name, []),
    }
    enriched.setdefault("reporting_currency", context.reporting_currency)
    if tool_name in {
        "quant_get_balance",
        "quant_get_expenses",
        "quant_get_income",
        "quant_get_cashflow",
        "budget_history_read",
    }:
        enriched.pop("report", None)
    if tool_name == "budget_history_read":
        return validate_budget_history_result(enriched)
    return validate_quant_tool_result(tool_name, enriched)


__all__ = [
    "FinancialToolContext",
    "contractualize_financial_tool_result",
    "make_actor_financial_repository",
    "resolve_actor_financial_tool_context",
    "resolve_financial_tool_context",
    "resolve_repository_financial_tool_context",
]
